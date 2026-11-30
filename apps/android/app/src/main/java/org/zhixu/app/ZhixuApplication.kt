package org.zhixu.app

import android.app.ActivityManager
import android.app.Application
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.BatteryManager
import android.os.Build
import android.os.PowerManager
import androidx.room.Room
import java.io.File
import java.util.UUID
import java.util.concurrent.Executors
import org.zhixu.app.persistence.AssetFiles
import org.zhixu.app.persistence.AttachmentInput
import org.zhixu.app.persistence.CaptureInput
import org.zhixu.app.persistence.LibraryDatabase
import org.zhixu.app.persistence.WeeklyReviewStore
import org.zhixu.app.persistence.OfflineRepository
import org.zhixu.app.persistence.ProcessingRequest
import org.zhixu.app.domain.Kind
import org.zhixu.app.inference.LocalPipeline
import org.zhixu.app.inference.ModelManager
import org.zhixu.app.processing.ProcessingQueue
import org.zhixu.app.processing.ResourceSnapshot
import org.zhixu.app.recording.RecordingJournal
import org.zhixu.app.recording.RecordingSegment
import org.zhixu.app.recording.RecordingState

class ZhixuApplication : Application() {
    val services by lazy { AppServices(this) }
}

internal val Context.services: AppServices
    get() = (applicationContext as ZhixuApplication).services

class AppServices(private val context: Context) {
    val io = Executors.newSingleThreadExecutor()
    internal val weeklyReads = Executors.newSingleThreadExecutor()
    val inference = Executors.newSingleThreadExecutor()
    val preferences = context.getSharedPreferences("workspace", Context.MODE_PRIVATE)
    private val database = Room.databaseBuilder(context, LibraryDatabase::class.java, "zhixu.db").build()
    val assets = AssetFiles(File(context.filesDir, "originals"))
    private val workspaceId = identifier("workspace")
    val repository = OfflineRepository(database, assets, workspaceId, identifier("device"))
    internal val weeklyReview = WeeklyReviewStore(database, workspaceId,
        context.getSharedPreferences("review-metadata-$workspaceId", Context.MODE_PRIVATE))
    val queue = ProcessingQueue(database)
    val models = ModelManager(File(context.noBackupFilesDir, "model-artifacts"))
    val journal = RecordingJournal(File(context.filesDir, "recordings"))
    val pipeline = LocalPipeline(repository, assets, queue, models, currentResources = ::resources)

    @Volatile var recordingState: RecordingState = RecordingState.Idle
    @Volatile var recordingIssue: String? = null
    // Only the workspace's serial writer advances this after a successful Room commit.
    @Volatile internal var recordingCommitCount = 0L
        private set
    private val recovery = io.submit {
        try {
            val value = journal.recover()
            val gap = value.gaps.lastOrNull()
            if (gap != null && recordingState == RecordingState.Idle) recordingState = RecordingState.Interrupted(gap)
            value.segments.forEach(::ingest)
        } catch (_: Exception) {
            recordingIssue = "录音恢复遇到错误，原文件已保留"
        }
    }

    internal fun awaitRecovery() { recovery.get() }

    internal fun ingest(segment: RecordingSegment) {
        try {
            val id = repository.save(CaptureInput(
                Kind.AUDIO,
                externalSourceKey = segment.sourceKey,
                occurredAt = segment.startedAt,
                attachments = listOf(AttachmentInput(segment.file.name, "audio/wav") { segment.file.inputStream() }),
                processing = listOf(ProcessingRequest("transcript")),
            ))
            recordingCommitCount++
            val asset = repository.get(id).assets.single()
            assets.verify(asset)
            segment.file.delete()
        } catch (_: Exception) {
            recordingIssue = "录音暂存在本机，入库失败。重新打开应用后会重试。"
        }
    }

    fun resources(): ResourceSnapshot {
        val memory = ActivityManager.MemoryInfo()
        context.getSystemService(ActivityManager::class.java).getMemoryInfo(memory)
        val power = context.getSystemService(PowerManager::class.java)
        val battery = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val level = battery?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
        val scale = battery?.getIntExtra(BatteryManager.EXTRA_SCALE, -1) ?: -1
        return ResourceSnapshot(
            recording = recordingState is RecordingState.Running || recordingState == RecordingState.Starting ||
                recordingState == RecordingState.Stopping,
            thermalStatus = if (Build.VERSION.SDK_INT >= 29) power.currentThermalStatus else 0,
            lowMemory = memory.lowMemory,
            batteryPercent = if (level >= 0 && scale > 0) (level * 100) / scale else null,
            charging = (battery?.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) ?: 0) != 0,
            availableBytes = context.filesDir.usableSpace,
        )
    }

    private fun identifier(key: String): String {
        preferences.getString(key, null)?.let { return it }
        return UUID.randomUUID().toString().also {
            check(preferences.edit().putString(key, it).commit())
        }
    }
}
