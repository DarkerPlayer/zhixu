package org.zhixu.app.recording

import android.Manifest
import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import java.util.concurrent.atomic.AtomicBoolean
import org.zhixu.app.services
import org.zhixu.app.ui.MainActivity

class ServiceRecordingController(private val context: Context) : RecordingController {
    override fun start() {
        if (state() is RecordingState.Running || state() == RecordingState.Starting ||
            state() == RecordingState.Stopping) return
        if (context.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            context.services.recordingState = RecordingState.PermissionRequired
            return
        }
        context.services.recordingIssue = null
        context.services.recordingState = RecordingState.Starting
        try {
            context.startForegroundService(Intent(context, MicrophoneService::class.java))
        } catch (_: RuntimeException) {
            context.services.recordingState = RecordingState.Idle
            context.services.recordingIssue = "系统拒绝启动录音，请在知序界面重试"
        }
    }

    override fun stop() {
        context.startService(Intent(context, MicrophoneService::class.java).setAction(STOP_ACTION))
    }

    override fun state(): RecordingState = context.services.recordingState
}

private const val STOP_ACTION = "org.zhixu.app.STOP_RECORDING"

class MicrophoneService : Service() {
    private val stopRequested = AtomicBoolean()
    private var worker: Thread? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == STOP_ACTION) {
            stopRequested.set(true)
            if (worker == null) stopSelf()
            return START_NOT_STICKY
        }
        if (worker != null) return START_NOT_STICKY
        try {
            val notification = notification()
            if (Build.VERSION.SDK_INT >= 30) {
                startForeground(1, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
            } else {
                startForeground(1, notification)
            }
        } catch (_: RuntimeException) {
            services.recordingState = RecordingState.PermissionRequired
            services.recordingIssue = "无法启动麦克风前台服务"
            stopSelf()
            return START_NOT_STICKY
        }
        worker = Thread({
            android.os.Process.setThreadPriority(android.os.Process.THREAD_PRIORITY_AUDIO)
            capture()
        }, "zhixu-microphone").also { it.start() }
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        stopRequested.set(true)
        super.onDestroy()
    }

    // The lock is guarded by isHeld and released in the method's outer finally block.
    @SuppressLint("MissingPermission", "Wakelock", "WakelockTimeout")
    private fun capture() {
        var session: RecordingSession? = null
        var audio: AudioRecord? = null
        var reason: GapReason? = null
        val wakeLock = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "zhixu:microphone")
        try {
            services.awaitRecovery()
            if (stopRequested.get()) return
            if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                services.recordingState = RecordingState.PermissionRequired
                return
            }
            if (filesDir.usableSpace < RESERVE_BYTES) {
                services.recordingState = RecordingState.LowSpace
                return
            }
            session = services.journal.begin { segment -> services.io.execute { services.ingest(segment) } }
            val minimum = AudioRecord.getMinBufferSize(SAMPLE_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
            if (minimum <= 0) {
                reason = GapReason.MICROPHONE_UNAVAILABLE
                return
            }
            val recorder = AudioRecord(
                MediaRecorder.AudioSource.MIC,
                SAMPLE_RATE,
                AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT,
                maxOf(minimum * 2, 8192),
            )
            audio = recorder
            if (recorder.state != AudioRecord.STATE_INITIALIZED) {
                reason = GapReason.MICROPHONE_UNAVAILABLE
                return
            }
            wakeLock.acquire()
            recorder.startRecording()
            if (recorder.recordingState != AudioRecord.RECORDSTATE_RECORDING) {
                reason = GapReason.MICROPHONE_UNAVAILABLE
                return
            }
            services.recordingState = RecordingState.Running(session.id, session.startedAt)
            val buffer = ByteArray(4096)
            while (!stopRequested.get()) {
                if (filesDir.usableSpace < RESERVE_BYTES) {
                    reason = GapReason.LOW_SPACE
                    break
                }
                if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                    reason = GapReason.PERMISSION_REVOKED
                    break
                }
                if (Build.VERSION.SDK_INT >= 29 && recorder.activeRecordingConfiguration?.isClientSilenced == true) {
                    reason = GapReason.MICROPHONE_UNAVAILABLE
                    break
                }
                val count = recorder.read(buffer, 0, buffer.size, AudioRecord.READ_BLOCKING)
                if (count <= 0 || count % 2 != 0) {
                    reason = GapReason.MICROPHONE_UNAVAILABLE
                    break
                }
                session.append(buffer, count)
            }
        } catch (_: SecurityException) {
            reason = GapReason.PERMISSION_REVOKED
        } catch (_: java.io.IOException) {
            reason = GapReason.WRITE_FAILED
        } catch (_: Exception) {
            reason = GapReason.MICROPHONE_UNAVAILABLE
        } finally {
            if (wakeLock.isHeld) wakeLock.release()
            val stateBeforeStop = services.recordingState
            services.recordingState = RecordingState.Stopping
            audio?.let {
                runCatching { it.stop() }
                runCatching { it.release() }
            }
            val gap = try {
                session?.stop(reason)
            } catch (_: Exception) {
                services.recordingIssue = "录音封段失败，下次启动时会恢复暂存文件"
                RecordingGap(session?.id.orEmpty(), java.time.Instant.now(), GapReason.WRITE_FAILED)
            }
            val finalState = when {
                gap != null -> RecordingState.Interrupted(gap)
                stateBeforeStop == RecordingState.PermissionRequired -> RecordingState.PermissionRequired
                stateBeforeStop == RecordingState.LowSpace -> RecordingState.LowSpace
                else -> RecordingState.Idle
            }
            Handler(Looper.getMainLooper()).post {
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf()
                services.recordingState = finalState
            }
        }
    }

    private fun notification(): Notification {
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel("recordings", "录音", NotificationManager.IMPORTANCE_LOW))
        val immutable = PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), immutable)
        val stop = PendingIntent.getService(this, 1, Intent(this, MicrophoneService::class.java).setAction(STOP_ACTION), immutable)
        return Notification.Builder(this, "recordings")
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentTitle("知序正在使用麦克风")
            .setContentText("录音保存在本机")
            .setContentIntent(open)
            .setOngoing(true)
            .addAction(Notification.Action.Builder(null, "停止录音", stop).build())
            .build()
    }

    private companion object {
        const val RESERVE_BYTES = 128L * 1024 * 1024
    }
}
