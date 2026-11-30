package org.zhixu.app.ui

import android.Manifest
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.OpenableColumns
import android.text.InputType
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.core.content.FileProvider
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import java.io.File
import java.io.IOException
import java.time.Instant
import java.time.ZoneId
import org.zhixu.app.persistence.AttachmentInput
import org.zhixu.app.persistence.CaptureInput
import org.zhixu.app.domain.Asset
import org.zhixu.app.domain.Kind
import org.zhixu.app.domain.Record
import org.zhixu.app.inference.Capability
import org.zhixu.app.inference.ModelAvailability
import org.zhixu.app.inference.ModelInstallResult
import org.zhixu.app.inference.ModelManifest
import org.zhixu.app.domain.Contract
import org.zhixu.app.processing.Job
import org.zhixu.app.recording.GapReason
import org.zhixu.app.recording.RecordingState
import org.zhixu.app.recording.ServiceRecordingController
import org.zhixu.app.services

class MainActivity : Activity() {
    private lateinit var draft: EditText
    private lateinit var query: EditText
    private lateinit var list: LinearLayout
    private lateinit var recordingStatus: TextView
    private lateinit var recordingButton: Button
    private val controller by lazy { ServiceRecordingController(this) }
    private val handler = Handler(Looper.getMainLooper())
    private var exportIds = emptyList<String>()
    private var importManifest: ModelManifest? = null
    private var displayedRecordingState: RecordingState? = null
    private val statusRefresh = object : Runnable {
        override fun run() {
            refreshRecording()
            handler.postDelayed(this, 1000)
        }
    }

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        exportIds = state?.getStringArrayList("export_ids").orEmpty()
        importManifest = state?.getString("model_manifest")?.let { Contract.json.decodeFromString(it) }
        val outer = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val scroll = ScrollView(this)
        val content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            val spacing = (16 * resources.displayMetrics.density).toInt()
            setPadding(spacing, spacing, spacing, spacing)
        }
        scroll.addView(content)
        outer.addView(scroll, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        ViewCompat.setOnApplyWindowInsetsListener(outer) { view, window ->
            val bars = window.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.ime())
            view.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            window
        }
        setContentView(outer)
        content.addView(TextView(this).apply { text = "知序"; textSize = 28f })
        draft = EditText(this).apply {
            hint = "写一条记录"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE
            minLines = 2
            setText(services.preferences.getString("draft", ""))
        }
        content.addView(draft)
        content.addView(button("保存文字") {
            val text = draft.text.toString()
            if (text.isBlank()) return@button
            background({ services.repository.save(CaptureInput(Kind.NOTE, text)) }) {
                if (draft.text.toString() == text) draft.text.clear()
                refresh()
            }
        })
        content.addView(button("从文件导入") { openDocument(PICK_ATTACHMENT) })
        recordingButton = button("开始录音") { toggleRecording() }
        content.addView(recordingButton)
        recordingStatus = TextView(this)
        content.addView(recordingStatus)
        content.addView(button("本机模型与处理") { showModels() })
        query = EditText(this).apply { hint = "搜索已保存的资料"; isSingleLine = true }
        content.addView(query)
        content.addView(button("搜索") { refresh() })
        list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        content.addView(list)
        refresh()
        if (state == null) consumeShare(intent)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        outState.putStringArrayList("export_ids", ArrayList(exportIds))
        importManifest?.let { outState.putString("model_manifest", Contract.encode(it)) }
        super.onSaveInstanceState(outState)
    }

    override fun onResume() {
        super.onResume()
        handler.post(statusRefresh)
        refresh()
    }

    override fun onPause() {
        handler.removeCallbacks(statusRefresh)
        services.preferences.edit().putString("draft", draft.text.toString()).apply()
        super.onPause()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        consumeShare(intent)
    }

    @Suppress("DEPRECATION")
    private fun consumeShare(intent: Intent) {
        val body = intent.getCharSequenceExtra(Intent.EXTRA_TEXT)?.toString().orEmpty()
        when (intent.action) {
            Intent.ACTION_SEND -> {
                val uri = intent.getParcelableExtra<Uri>(Intent.EXTRA_STREAM)
                if (uri != null) importFiles(listOf(uri), body)
                else if (body.isNotBlank()) {
                    background({ services.repository.save(CaptureInput(Kind.NOTE, body)) }) { refresh() }
                }
            }
            Intent.ACTION_SEND_MULTIPLE ->
                intent.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM)?.let { importFiles(it, body) }
        }
    }

    private fun importFiles(values: List<Uri>, body: String = "") {
        background({
            values.forEach { uri ->
                val input = attachment(uri)
                val kind = when {
                    input.mime.startsWith("audio/") -> Kind.AUDIO
                    input.mime.startsWith("image/") -> Kind.IMAGE
                    input.mime.startsWith("video/") -> Kind.VIDEO
                    else -> Kind.DOCUMENT
                }
                services.repository.save(CaptureInput(kind, body, listOf(input)))
            }
        }) { refresh() }
    }

    private fun attachment(uri: Uri): AttachmentInput {
        require(uri.scheme == "content")
        val original = contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use {
            if (it.moveToFirst()) it.getString(0) else null
        }
        val name = original?.substringAfterLast('/')?.substringAfterLast('\\')?.take(255)?.ifBlank { null } ?: "attachment"
        return AttachmentInput(name, contentResolver.getType(uri) ?: "application/octet-stream") {
            contentResolver.openInputStream(uri) ?: throw IOException("无法读取文件")
        }
    }

    private fun refresh() {
        if (!::query.isInitialized) return
        val term = query.text.toString()
        background({
            if (term.isBlank()) services.repository.recent().map { it to "" }
            else services.repository.search(term, 40).map {
                services.repository.get(it.evidence.recordId).record to it.evidence.quote
            }
        }) { values ->
            if (term != query.text.toString()) return@background
            list.removeAllViews()
            values.forEach { (record, quote) -> list.addView(button(title(record, quote)) { detail(record.recordId) }) }
            if (values.isEmpty()) list.addView(TextView(this).apply { text = if (term.isBlank()) "还没有保存的资料" else "没有匹配资料" })
        }
    }

    private fun title(record: Record, quote: String = ""): String {
        val localDate = Instant.parse(record.occurredAt).atZone(ZoneId.of(record.sourceTimezone)).toLocalDate()
        val label = quote.ifBlank { record.body }.lineSequence().first().take(68).ifBlank {
            when (record.kind) {
                Kind.NOTE -> "文字"
                Kind.AUDIO -> "录音"
                Kind.DOCUMENT -> "文档"
                Kind.IMAGE -> "图片"
                Kind.VIDEO -> "视频"
                Kind.METRIC -> "指标"
            }
        }
        return "$localDate  $label"
    }

    private fun detail(id: String) {
        background({ services.repository.get(id) to services.queue.forRecord(id) }) { (detail, jobs) ->
            val body = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            body.addView(TextView(this).apply { text = detail.record.body })
            detail.assets.forEach { asset ->
                body.addView(button("打开 ${asset.originalFilename}") { openAsset(asset) })
            }
            detail.derivations.filterNot { it.stale }.forEach { candidate ->
                body.addView(TextView(this).apply {
                    text = buildString {
                        appendLine(candidate.result)
                        candidate.evidence.forEach { evidence ->
                            appendLine(if (evidence.startMs == null) evidence.quote else "${evidence.startMs}–${evidence.endMs} 毫秒  ${evidence.quote}")
                        }
                    }
                })
                body.addView(button("确认这版候选") {
                    val response = EditText(this).apply { hint = "写下你的确认" }
                    AlertDialog.Builder(this).setTitle("确认候选").setView(response)
                        .setPositiveButton("确认") { _, _ ->
                            val value = response.text.toString()
                            background({ services.repository.confirm(id, candidate.derivationId, value) }) {
                                toast("已保存确认快照")
                            }
                        }.setNegativeButton("取消", null).show()
                })
            }
            detail.confirmations.forEach { confirmation ->
                body.addView(TextView(this).apply { text = "已确认  ${confirmation.userText}\n${confirmation.snapshot}" })
            }
            if (detail.record.kind == Kind.NOTE || detail.record.kind == Kind.AUDIO) {
                body.addView(button("排入本机整理") {
                    val task = if (detail.record.kind == Kind.AUDIO && detail.derivations.none { it.taskType == "transcript" && !it.stale }) {
                        "transcript"
                    } else {
                        "summary"
                    }
                    background({ services.queue.enqueue(id, detail.record.localRevision, task, "local-default") }) { toast("已排入本机队列") }
                })
            }
            jobs.forEach { job ->
                body.addView(TextView(this).apply { text = jobLabel(job) })
                if (job.status.wire in setOf("failed", "blocked", "cancelled")) {
                    body.addView(button("重新排队") {
                        background({ services.queue.retry(job.jobId) }) { toast("已重新排队") }
                    })
                }
            }
            if (detail.assets.any { detail.record.kind in setOf(Kind.DOCUMENT, Kind.IMAGE, Kind.VIDEO) }) {
                body.addView(TextView(this).apply { text = "原件已保存，待解析" })
            }
            val scroll = ScrollView(this).apply { addView(body) }
            AlertDialog.Builder(this).setTitle(title(detail.record)).setView(scroll)
                .setPositiveButton("关闭", null)
                .setNeutralButton("导出") { _, _ -> chooseExport(listOf(id)) }
                .show()
        }
    }

    private fun jobLabel(job: Job): String {
        val state = when (job.status.wire) {
            "queued" -> "待处理"
            "running" -> "正在处理"
            "succeeded" -> "已完成"
            "failed" -> "失败"
            "cancelled" -> "已取消"
            else -> "暂不可处理"
        }
        val operation = if (job.taskType == "transcript") "转写" else "整理"
        return "$operation：$state" + (job.error?.let { " · $it" } ?: "")
    }

    private fun openAsset(asset: Asset) {
        background({ services.assets.verify(asset) }) { file ->
            try {
                val uri = FileProvider.getUriForFile(this, "$packageName.originals", file, asset.originalFilename)
                startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(uri, asset.mime).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
            } catch (_: RuntimeException) {
                toast("没有可打开此原件的应用")
            }
        }
    }

    private fun showModels() {
        background({ Capability.entries.associateWith(services.models::availability) }) { models ->
            val message = models.entries.joinToString("\n") { (capability, status) ->
                val label = if (capability == Capability.ASR) "语音转写" else "文字模型"
                when (status) {
                    is ModelAvailability.Ready -> "$label：${status.model.manifest.id} ${status.model.manifest.version}"
                    is ModelAvailability.Unavailable -> "$label：未启用可用模型"
                }
            }
            AlertDialog.Builder(this).setTitle("本机模型与处理")
                .setMessage("$message\n当前预览版尚未接入端侧推理运行时。")
                .setPositiveButton("运行待处理队列") { _, _ -> runProcessing() }
                .setNeutralButton("导入模型清单") { _, _ -> openDocument(PICK_MANIFEST, "application/json") }
                .setNegativeButton("关闭", null).show()
        }
    }

    private fun runProcessing() {
        services.inference.execute {
            var processed = 0
            try {
                while (processed < 100 && services.pipeline.runNext() != null) processed++
                runOnUiThread { toast(if (processed == 0) "当前没有可运行的任务" else "已检查 $processed 个任务") }
            } catch (_: Exception) {
                runOnUiThread { toast("任务队列读取失败") }
            }
        }
    }

    private fun toggleRecording() {
        if (controller.state() is RecordingState.Running || controller.state() == RecordingState.Starting) {
            controller.stop()
        } else if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), MICROPHONE_PERMISSION)
        } else {
            requestNotificationOrStart()
        }
        refreshRecording()
    }

    private fun requestNotificationOrStart() {
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED &&
            !services.preferences.getBoolean("asked_notification", false)) {
            services.preferences.edit().putBoolean("asked_notification", true).apply()
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), NOTIFICATION_PERMISSION)
        } else {
            controller.start()
        }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == MICROPHONE_PERMISSION) {
            if (grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED) requestNotificationOrStart()
            else toast("请授予麦克风权限后开始录音")
        } else if (requestCode == NOTIFICATION_PERMISSION) {
            controller.start()
        }
    }

    private fun refreshRecording() {
        val state = controller.state()
        if ((displayedRecordingState is RecordingState.Running || displayedRecordingState == RecordingState.Stopping) &&
            (state == RecordingState.Idle || state is RecordingState.Interrupted)) refresh()
        displayedRecordingState = state
        recordingButton.isEnabled = state != RecordingState.Stopping
        recordingButton.text = if (state is RecordingState.Running || state == RecordingState.Starting) "停止录音" else "开始录音"
        recordingStatus.text = services.recordingIssue ?: when (state) {
            RecordingState.Idle -> ""
            RecordingState.Starting -> "正在启动麦克风"
            RecordingState.Stopping -> "正在保存录音"
            is RecordingState.Running -> "正在录音"
            RecordingState.PermissionRequired -> "需要麦克风权限"
            RecordingState.LowSpace -> "可用空间不足，录音未启动"
            is RecordingState.Interrupted -> {
                val reason = when (state.gap.reason) {
                    GapReason.PROCESS_INTERRUPTED -> "应用进程中断"
                    GapReason.PERMISSION_REVOKED -> "麦克风权限已撤回"
                    GapReason.MICROPHONE_UNAVAILABLE -> "麦克风无法继续录制"
                    GapReason.LOW_SPACE -> "可用空间不足"
                    GapReason.WRITE_FAILED -> "本地写入失败"
                }
                val until = state.gap.recordedThrough?.atZone(ZoneId.systemDefault())?.toLocalTime()?.withNano(0)
                if (until == null) "录音中断 · $reason" else "音频保留至 $until，随后中断 · $reason"
            }
        }
    }

    @Suppress("DEPRECATION")
    private fun openDocument(code: Int, mime: String = "*/*") {
        startActivityForResult(Intent(Intent.ACTION_OPEN_DOCUMENT).setType(mime).addCategory(Intent.CATEGORY_OPENABLE), code)
    }

    @Suppress("DEPRECATION")
    private fun chooseExport(ids: List<String>) {
        exportIds = ids
        startActivityForResult(Intent(Intent.ACTION_CREATE_DOCUMENT).setType("application/zip")
            .addCategory(Intent.CATEGORY_OPENABLE).putExtra(Intent.EXTRA_TITLE, "zhixu-export.zip"), EXPORT)
    }

    @Deprecated("Activity result callback for the platform document picker")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        val uri = data?.data ?: return
        if (resultCode != RESULT_OK) return
        when (requestCode) {
            PICK_ATTACHMENT -> importFiles(listOf(uri))
            EXPORT -> {
                val ids = exportIds
                background({
                    val local = File.createTempFile("export-", ".zip", cacheDir)
                    try {
                        services.repository.export(ids, local)
                        val output = contentResolver.openOutputStream(uri, "wt") ?: throw IOException("无法写入导出位置")
                        output.use { target -> local.inputStream().use { it.copyTo(target) } }
                    } finally {
                        local.delete()
                    }
                }) { toast("已导出") }
            }
            PICK_MANIFEST -> background({
                val stream = contentResolver.openInputStream(uri) ?: throw IOException("无法读取模型清单")
                val bytes = stream.use { input ->
                    val buffer = ByteArray(16_385)
                    var offset = 0
                    while (offset < buffer.size) {
                        val read = input.read(buffer, offset, buffer.size - offset)
                        if (read < 0) break
                        offset += read
                    }
                    require(offset <= 16_384) { "模型清单过大" }
                    buffer.copyOf(offset)
                }
                Contract.json.decodeFromString<ModelManifest>(bytes.decodeToString())
            }) { manifest ->
                importManifest = manifest
                AlertDialog.Builder(this).setTitle(manifest.id)
                    .setMessage("版本 ${manifest.version}\n大小 ${manifest.bytes} 字节\n许可证 ${manifest.license}")
                    .setPositiveButton("选择模型文件") { _, _ -> openDocument(PICK_MODEL) }
                    .setNegativeButton("取消", null).show()
            }
            PICK_MODEL -> {
                val manifest = importManifest ?: return
                services.inference.execute {
                    val result = services.models.install(manifest) {
                        contentResolver.openInputStream(uri) ?: throw IOException("无法读取模型文件")
                    }
                    runOnUiThread {
                        toast(when (result) {
                            is ModelInstallResult.Installed -> "已校验并保存模型"
                            is ModelInstallResult.Rejected -> "模型导入失败 · ${result.reason}"
                            ModelInstallResult.Cancelled -> "已取消模型导入"
                        })
                    }
                }
            }
        }
    }

    private fun button(label: String, click: () -> Unit) =
        Button(this).apply { text = label; isAllCaps = false; setOnClickListener { click() } }

    private fun <T> background(work: () -> T, success: (T) -> Unit) {
        services.io.execute {
            try {
                val value = work()
                runOnUiThread { if (!isDestroyed) success(value) }
            } catch (error: Exception) {
                runOnUiThread { if (!isDestroyed) toast(error.message ?: "本机处理失败") }
            }
        }
    }

    private fun toast(value: String) = Toast.makeText(this, value, Toast.LENGTH_LONG).show()

    private companion object {
        const val PICK_ATTACHMENT = 1
        const val EXPORT = 2
        const val PICK_MANIFEST = 3
        const val PICK_MODEL = 4
        const val MICROPHONE_PERMISSION = 5
        const val NOTIFICATION_PERMISSION = 6
    }
}
