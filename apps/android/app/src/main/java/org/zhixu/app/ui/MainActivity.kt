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
import android.content.res.Configuration
import android.content.res.ColorStateList
import android.view.Gravity
import android.view.View
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.widget.FrameLayout
import android.widget.ImageView
import androidx.core.view.WindowCompat
import androidx.core.widget.doAfterTextChanged
import java.time.format.DateTimeFormatter
import java.util.Locale
import java.util.UUID
import org.zhixu.app.R
import org.zhixu.app.insights.Passage
import java.util.concurrent.ExecutorService
import java.util.concurrent.Future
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

open class MainActivity : Activity() {
    protected open fun currentInstant(): Instant = Instant.now()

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
    private var displayedRecordingIssue: String? = null
    private val statusRefresh = object : Runnable {
        override fun run() {
            refreshRecording()
            val local = currentInstant().atZone(ZoneId.systemDefault())
            if (local.toLocalDate() != displayedDate || local.offset != displayedOffset) refresh()
            handler.postDelayed(this, 1000)
        }
    }

    private val ui by lazy { DesignSystem(this) }
    private enum class Page(val label: Int, val icon: Int) {
        TODAY(R.string.today, R.drawable.ic_today),
        LIBRARY(R.string.library, R.drawable.ic_library),
        REVIEW(R.string.review, R.drawable.ic_review),
    }

    private lateinit var homeRecords: LinearLayout
    private lateinit var review: LinearLayout
    private lateinit var glance: TextView
    private lateinit var saveButton: Button
    private lateinit var saveStatus: TextView
    private lateinit var libraryHeading: TextView
    private val pages = mutableMapOf<Page, ScrollView>()
    private val navButtons = mutableMapOf<Page, Button>()
    private var currentPage = Page.TODAY
    private data class Submission(val key: String, val text: String)
    private var submission: Submission? = null
    private val saving: Boolean get() = submission != null
    private lateinit var pendingPanel: LinearLayout
    private lateinit var dateLabel: TextView
    private var displayedDate: java.time.LocalDate? = null
    private var displayedOffset: java.time.ZoneOffset? = null
    private var readVersion = 0
    private var reviewJob: Future<*>? = null
    private var searchVersion = 0
    private val runSearch = Runnable { searchLibrary() }

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        exportIds = state?.getStringArrayList("export_ids").orEmpty()
        importManifest = state?.getString("model_manifest")?.let { Contract.json.decodeFromString(it) }
        WindowCompat.setDecorFitsSystemWindows(window, false)
        val outer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            isFocusableInTouchMode = true
            setBackgroundColor(ui.color(R.color.paper))
        }
        ViewCompat.setOnApplyWindowInsetsListener(outer) { view, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.ime() or
                WindowInsetsCompat.Type.displayCutout())
            view.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            insets
        }
        val frame = FrameLayout(this)
        outer.addView(frame, LinearLayout.LayoutParams(-1, 0, 1f))
        for (page in Page.entries) {
            val content = ui.column(R.dimen.space_l).apply { ui.pad(this, R.dimen.page_padding) }
            val scroll = ScrollView(this).apply {
                isFillViewport = true
                isVerticalScrollBarEnabled = false
                addView(content)
            }
            pages[page] = scroll
            frame.addView(scroll)
            content.addView(header(page))
            when (page) {
                Page.TODAY -> buildToday(content)
                Page.LIBRARY -> buildLibrary(content, state?.getString("query").orEmpty())
                Page.REVIEW -> {
                    review = ui.column()
                    review.addView(ui.label(getString(R.string.loading)))
                    content.addView(review)
                }
            }
        }
        val bar = ui.row().apply {
            setBackgroundColor(ui.color(R.color.surface))
            ui.pad(this, R.dimen.space_m, R.dimen.space_s)
        }
        for (page in Page.entries) {
            val button = ui.button(getString(page.label)) { selectPage(page) }
            button.setCompoundDrawablesRelativeWithIntrinsicBounds(0, page.icon, 0, 0)
            button.compoundDrawablePadding = ui.px(R.dimen.space_xs)
            bar.addFlexible(button)
            navButtons[page] = button
        }
        outer.addView(bar)
        setContentView(outer)
        val light = resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK != Configuration.UI_MODE_NIGHT_YES
        WindowCompat.getInsetsController(window, outer).apply {
            isAppearanceLightStatusBars = light
            isAppearanceLightNavigationBars = light
        }
        selectPage(Page.entries.firstOrNull { it.name == state?.getString("page") } ?: Page.TODAY)
        val pending = pendingNotes()
        renderPending()
        if (state?.getBoolean("saving") == true) {
            val key = state.getString("saving_key") ?: pending.keys.singleOrNull()
            key?.let { pending[it]?.let { text -> saveNote(text, key) } }
        }
        if (state == null) consumeShare(intent)
    }

    private fun header(page: Page) = ui.column(R.dimen.space_m).apply {
        addView(ui.row().apply {
            val mark = ImageView(this@MainActivity).apply {
                setImageResource(R.drawable.ic_mark)
                background = ui.shape(R.color.sage, R.dimen.control_radius)
                importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
            }
            val size = ui.px(R.dimen.mark_size)
            addView(mark, size, size)
            addFlexible(ui.label(getString(R.string.app_name), R.dimen.type_section))
            addView(ui.label(getString(R.string.local_status), R.dimen.type_small, R.color.muted))
        })
        addView(ui.row().apply {
            addFlexible(ui.heading(getString(page.label), display = true))
            if (page == Page.TODAY) {
                dateLabel = ui.label("", R.dimen.type_small, R.color.muted)
                addView(dateLabel)
            }
        })
    }

    private fun selectPage(page: Page, focus: EditText? = null) {
        if (currentPage != page) {
            getSystemService(InputMethodManager::class.java).hideSoftInputFromWindow(window.decorView.windowToken, 0)
            currentFocus?.clearFocus()
        }
        currentPage = page
        for ((candidate, view) in pages) view.visibility = if (candidate == page) View.VISIBLE else View.GONE
        for ((candidate, button) in navButtons) {
            val selected = candidate == page
            button.isSelected = selected
            ui.buttonAppearance(button, false, if (selected) R.color.sage else R.color.surface)
            button.compoundDrawableTintList = ColorStateList.valueOf(ui.color(if (selected) R.color.forest else R.color.muted))
            button.typeface = if (selected) android.graphics.Typeface.DEFAULT_BOLD else android.graphics.Typeface.DEFAULT
        }
        focus?.let {
            it.requestFocus()
            it.post { getSystemService(InputMethodManager::class.java).showSoftInput(it, InputMethodManager.SHOW_IMPLICIT) }
        }
    }

    private fun buildToday(content: LinearLayout) {
        val composer = ui.card()
        composer.addView(ui.heading(getString(R.string.compose)))
        draft = ui.field(R.string.draft_hint, true).apply {
            setText(services.preferences.getString("draft", ""))
            setSelection(length())
        }
        composer.addView(draft)
        saveButton = ui.button(getString(R.string.save_note), true) { saveNote(draft.text.toString()) }
        val count = ui.label("", R.dimen.type_small, R.color.muted)
        fun update() {
            val text = draft.text
            count.text = getString(R.string.count_chars, Character.codePointCount(text, 0, text.length))
            saveButton.isEnabled = !saving && text.isNotBlank()
            saveButton.alpha = if (saveButton.isEnabled) 1f else 0.65f
        }
        val actions = ui.row().apply { addFlexible(count); addView(saveButton) }
        composer.addView(actions)
        saveStatus = ui.label("", R.dimen.type_small, R.color.forest).apply {
            accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
            visibility = View.GONE
        }
        composer.addView(saveStatus)
        pendingPanel = ui.column()
        composer.addView(pendingPanel)
        draft.doAfterTextChanged {
            update()
            if (!saving) saveStatus.visibility = View.GONE
        }
        update()
        content.addView(composer)
        content.addView(ui.column(R.dimen.space_s).apply {
            recordingButton = ui.button(getString(R.string.record_audio)) { toggleRecording() }
            addView(ui.row().apply {
                addFlexible(recordingButton)
                addFlexible(ui.button(getString(R.string.import_file)) { openDocument(PICK_ATTACHMENT) })
            })
            recordingStatus = ui.label("", R.dimen.type_small, R.color.muted).apply {
                accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
            }
            addView(recordingStatus)
        })
        val glanceCard = ui.card(R.color.parchment)
        glanceCard.addView(ui.row().apply {
            addFlexible(ui.heading(getString(R.string.week_glance)))
            addView(ImageView(this@MainActivity).apply {
                setImageResource(R.drawable.ic_forward)
                importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
            })
        })
        glance = ui.label(getString(R.string.loading), R.dimen.type_body, R.color.ochre)
        glanceCard.addView(glance)
        ui.action(glanceCard, getString(R.string.open_review)) { selectPage(Page.REVIEW) }
        content.addView(glanceCard)
        content.addView(ui.button(getString(R.string.search_library)) { selectPage(Page.LIBRARY, query) })
        content.addView(ui.heading(getString(R.string.recent)))
        homeRecords = ui.column()
        content.addView(homeRecords)
    }

    private fun buildLibrary(content: LinearLayout, initialQuery: String) {
        val form = ui.card()
        query = ui.field(R.string.search_hint, false).apply {
            setText(initialQuery)
            setSelection(length())
            imeOptions = EditorInfo.IME_ACTION_SEARCH
            setOnEditorActionListener { _, action, _ ->
                if (action == EditorInfo.IME_ACTION_SEARCH) { searchLibrary(); true } else false
            }
        }
        form.addView(query)
        form.addView(ui.row().apply {
            addFlexible(ui.button(getString(R.string.search), true) { searchLibrary() })
            addFlexible(ui.button(getString(R.string.clear_search)) { query.text.clear() })
        })
        query.doAfterTextChanged {
            handler.removeCallbacks(runSearch)
            handler.postDelayed(runSearch, 180)
        }
        content.addView(form)
        libraryHeading = ui.heading(getString(R.string.recent))
        content.addView(libraryHeading)
        list = ui.column()
        content.addView(list)
        content.addView(ui.button(getString(R.string.local_tools)) { showModels() })
    }

    private fun pendingNotes(): Map<String, String> {
        val prefs = services.preferences
        val legacyKey = prefs.getString("pending_key", null)
        val legacyText = prefs.getString("pending_note", null)
        if (legacyKey != null && legacyText != null) {
            prefs.edit().putString(PENDING_PREFIX + legacyKey, legacyText).remove("pending_key").remove("pending_note").apply()
        }
        return prefs.all.entries.filter { it.key.startsWith(PENDING_PREFIX) && it.value is String }
            .associate { it.key.removePrefix(PENDING_PREFIX) to it.value as String }
    }

    private fun renderPending() {
        pendingPanel.removeAllViews()
        val pending = pendingNotes().filterKeys { it != submission?.key }
        pendingPanel.visibility = if (pending.isEmpty()) View.GONE else View.VISIBLE
        if (pending.isEmpty()) return
        pendingPanel.addView(ui.heading(getString(R.string.pending_drafts)))
        for ((key, text) in pending) {
            pendingPanel.addView(ui.card(R.color.parchment).apply {
                addView(ui.label(text).apply { maxLines = 3; ellipsize = android.text.TextUtils.TruncateAt.END })
                addView(ui.row().apply {
                    addFlexible(ui.button(getString(R.string.read_draft)) {
                        val body = ui.label(text).apply { setTextIsSelectable(true); ui.pad(this, R.dimen.space_l) }
                        AlertDialog.Builder(this@MainActivity).setTitle(R.string.pending_drafts)
                            .setView(ScrollView(this@MainActivity).apply { addView(body) })
                            .setPositiveButton(R.string.close, null).show()
                    })
                    addFlexible(ui.button(getString(R.string.retry_draft)) { saveNote(text, key) }.apply { isEnabled = !saving })
                })
            })
        }
    }

    private fun saveNote(text: String, retryKey: String? = null) {
        if (saving || text.isBlank()) return
        val prefs = services.preferences
        val key = retryKey ?: pendingNotes().entries.firstOrNull { it.value == text }?.key ?: "draft-" + UUID.randomUUID()
        // Confirm the recovery copy before this click returns and the editor accepts another change.
        @android.annotation.SuppressLint("ApplySharedPref")
        val staged = try {
            prefs.edit().putString(PENDING_PREFIX + key, text).commit()
        } catch (_: RuntimeException) {
            false
        }
        if (!staged) {
            saveStatus.text = getString(R.string.draft_stage_failed)
            saveStatus.setTextColor(ui.color(R.color.error_ink))
            saveStatus.visibility = View.VISIBLE
            renderPending()
            return
        }
        submission = Submission(key, text)
        renderPending()
        saveButton.isEnabled = false
        saveButton.setText(R.string.saving)
        saveStatus.visibility = View.GONE
        fun finished() {
            submission = null
            renderPending()
            saveButton.setText(R.string.save_note)
            saveButton.isEnabled = draft.text.isNotBlank()
            saveButton.alpha = if (saveButton.isEnabled) 1f else 0.65f
            saveStatus.visibility = View.VISIBLE
        }
        background({
            services.repository.save(CaptureInput(Kind.NOTE, text, externalSourceKey = key))
        }, { error ->
            finished()
            saveStatus.setTextColor(ui.color(R.color.error_ink))
            saveStatus.text = getString(R.string.save_error, error.localizedMessage.orEmpty())
        }) {
            if (draft.text.toString() == text) draft.text.clear()
            prefs.edit().putString("draft", draft.text.toString()).remove(PENDING_PREFIX + key).apply()
            finished()
            saveStatus.setTextColor(ui.color(R.color.forest))
            saveStatus.setText(R.string.saved)
            refresh()
        }
    }

    private fun persistEditor() {
        val edit = services.preferences.edit().putString("draft", draft.text.toString())
        submission?.let { edit.putString(PENDING_PREFIX + it.key, it.text) }
        edit.apply()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        persistEditor()
        outState.putString("page", currentPage.name)
        outState.putString("query", query.text.toString().take(256))
        outState.putBoolean("saving", saving)
        outState.putString("saving_key", submission?.key)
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
        handler.removeCallbacks(runSearch)
        persistEditor()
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
        }) { toast(getString(R.string.imported)); refresh() }
    }

    private fun attachment(uri: Uri): AttachmentInput {
        require(uri.scheme == "content")
        val original = contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use {
            if (it.moveToFirst()) it.getString(0) else null
        }
        val name = original?.substringAfterLast('/')?.substringAfterLast('\\')?.take(255)?.ifBlank { null } ?: "attachment"
        return AttachmentInput(name, contentResolver.getType(uri) ?: "application/octet-stream") {
            contentResolver.openInputStream(uri) ?: throw IOException(getString(R.string.read_file_failure))
        }
    }

    private fun refresh() {
        val version = ++readVersion
        val now = currentInstant()
        val zone = ZoneId.systemDefault()
        displayedOffset = zone.rules.getOffset(now)
        displayedDate = now.atZone(zone).toLocalDate()
        dateLabel.text = displayedDate?.format(DateTimeFormatter.ofPattern(getString(R.string.header_date), Locale.CHINA))
        background({ previews(services.repository.recent(4)) }) { records ->
            if (version == readVersion) showRows(homeRecords, records, "")
        }
        reviewJob?.cancel(true)
        reviewJob = background({ services.weeklyReview.build(now, zone) }, { error ->
            if (version == readVersion) {
                updateGlance(getString(R.string.read_failed, error.localizedMessage.orEmpty()))
                review.removeAllViews()
                review.addView(ui.label(glance.text))
                review.addView(ui.button(getString(R.string.retry)) { refresh() })
            }
        }, executor = services.weeklyReads) { insight ->
            if (version != readVersion) return@background
            updateGlance(getString(R.string.week_glance_value, insight.total, insight.activeDays))
            ReviewPanel(this, ui).render(review, insight, { selectPage(Page.TODAY, draft) }) { passage ->
                recordCard(passage)
            }
        }
        searchLibrary()
    }

    private fun updateGlance(value: String) {
        glance.text = value
        (glance.parent as View).contentDescription = "${getString(R.string.open_review)}，$value"
    }

    private fun searchLibrary() {
        handler.removeCallbacks(runSearch)
        val term = query.text.toString()
        val version = ++searchVersion
        background({
            if (term.isBlank()) previews(services.repository.recent())
            else services.repository.search(term, 40).distinctBy { it.evidence.recordId }.map {
                services.repository.get(it.evidence.recordId).record to it.evidence.quote
            }
        }) { values ->
            if (version == searchVersion && term == query.text.toString()) {
                libraryHeading.setText(if (term.isBlank()) R.string.recent else R.string.matches)
                showRows(list, values, term)
            }
        }
    }

    private fun previews(rows: List<Record>): List<Pair<Record, String>> {
        val names = services.repository.previewFilenamesFor(rows)
        return rows.map { it to names[it.recordId].orEmpty() }
    }

    private fun showRows(target: LinearLayout, rows: List<Pair<Record, String>>, term: String) {
        target.removeAllViews()
        rows.forEach { (record, quote) ->
            target.addView(recordCard(Passage(record.recordId, record.kind, record.occurredAt, quote.ifBlank { record.body })))
        }
        if (rows.isEmpty()) target.addView(ui.card().apply {
            addView(ui.label(getString(if (term.isBlank()) R.string.no_records else R.string.no_match)))
            if (term.isBlank()) addView(ui.button(getString(R.string.write_note)) { selectPage(Page.TODAY, draft) })
        })
    }

    private fun localTime(instant: String): String =
        Instant.parse(instant).atZone(ZoneId.systemDefault()).format(DateTimeFormatter.ofPattern("yyyy.MM.dd  HH:mm"))

    private fun recordCard(passage: Passage): LinearLayout {
        val kind = getString(passage.kind.displayName)
        val whenSaved = localTime(passage.occurredAt)
        val raw = passage.excerpt
        val excerpt = raw.substring(0, raw.offsetByCodePoints(0, minOf(160, raw.codePointCount(0, raw.length)))).trim()
        return ui.card().apply {
            addView(ui.label(getString(R.string.record_meta, kind, whenSaved), R.dimen.type_small, R.color.muted))
            if (excerpt.isNotBlank()) addView(ui.label(excerpt).apply {
                maxLines = 3
                ellipsize = android.text.TextUtils.TruncateAt.END
            })
            ui.action(this, getString(R.string.open_record, kind, whenSaved, excerpt)) { detail(passage.recordId) }
        }
    }

    private fun title(record: Record) = getString(R.string.record_meta, getString(record.kind.displayName), localTime(record.occurredAt))

    private fun detail(id: String) {
        background({ services.repository.get(id) to services.queue.forRecord(id) }) { (detail, jobs) ->
            val body = ui.column().apply { ui.pad(this, R.dimen.page_padding) }
            body.addView(ui.label(getString(R.string.detail_revision, detail.record.localRevision), R.dimen.type_small, R.color.muted))
            if (detail.record.body.isNotBlank()) body.addView(ui.label(detail.record.body).apply { setTextIsSelectable(true) })
            detail.assets.forEach { asset ->
                body.addView(button(getString(R.string.open_asset, asset.originalFilename)) { openAsset(asset) })
            }
            detail.derivations.filterNot { it.stale }.forEach { candidate ->
                body.addView(TextView(this).apply {
                    text = buildString {
                        appendLine(candidate.result)
                        candidate.evidence.forEach { evidence ->
                            appendLine(if (evidence.startMs == null) evidence.quote else getString(R.string.evidence_range, evidence.startMs, evidence.endMs ?: "…", evidence.quote))
                        }
                    }
                })
                body.addView(button(getString(R.string.confirm_draft)) {
                    val response = ui.field(R.string.confirm_hint, true)
                    val form = ui.column().apply { ui.pad(this, R.dimen.space_l); addView(response) }
                    AlertDialog.Builder(this).setTitle(getString(R.string.confirm_title)).setView(form)
                        .setPositiveButton(getString(R.string.confirm)) { _, _ ->
                            val value = response.text.toString()
                            background({ services.repository.confirm(id, candidate.derivationId, value) }) {
                                toast(getString(R.string.confirmed))
                            }
                        }.setNegativeButton(getString(R.string.cancel), null).show()
                })
            }
            detail.confirmations.forEach { confirmation ->
                body.addView(ui.label(getString(R.string.confirmation, confirmation.userText, confirmation.snapshot)))
            }
            if (detail.record.kind == Kind.NOTE || detail.record.kind == Kind.AUDIO) {
                body.addView(button(getString(R.string.enqueue)) {
                    val task = if (detail.record.kind == Kind.AUDIO && detail.derivations.none { it.taskType == "transcript" && !it.stale }) {
                        "transcript"
                    } else {
                        "summary"
                    }
                    background({ services.queue.enqueue(id, detail.record.localRevision, task, "local-default") }) { toast(getString(R.string.queued)) }
                })
            }
            jobs.forEach { job ->
                body.addView(ui.label(jobLabel(job)))
                if (job.status.wire in setOf("failed", "blocked", "cancelled")) {
                    body.addView(button(getString(R.string.requeue)) {
                        background({ services.queue.retry(job.jobId) }) { toast(getString(R.string.requeued)) }
                    })
                }
            }
            if (detail.assets.any { detail.record.kind in setOf(Kind.DOCUMENT, Kind.IMAGE, Kind.VIDEO) }) {
                body.addView(ui.label(getString(R.string.pending_parse), R.dimen.type_small, R.color.muted))
            }
            val scroll = ScrollView(this).apply { addView(body) }
            AlertDialog.Builder(this).setTitle(title(detail.record)).setView(scroll)
                .setPositiveButton(getString(R.string.close), null)
                .setNeutralButton(getString(R.string.export_record)) { _, _ -> chooseExport(listOf(id)) }
                .show()
        }
    }

    private fun jobLabel(job: Job): String {
        val state = when (job.status.wire) {
            "queued" -> getString(R.string.task_queued)
            "running" -> getString(R.string.task_running)
            "succeeded" -> getString(R.string.task_succeeded)
            "failed" -> getString(R.string.task_failed)
            "cancelled" -> getString(R.string.task_cancelled)
            else -> getString(R.string.task_blocked)
        }
        val operation = if (job.taskType == "transcript") getString(R.string.transcribe) else getString(R.string.summarize)
        return "$operation：$state" + (job.error?.let { " · $it" } ?: "")
    }

    private fun openAsset(asset: Asset) {
        background({ services.assets.verify(asset) }) { file ->
            try {
                val uri = FileProvider.getUriForFile(this, "$packageName.originals", file, asset.originalFilename)
                startActivity(Intent(Intent.ACTION_VIEW).setDataAndType(uri, asset.mime).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
            } catch (_: RuntimeException) {
                toast(getString(R.string.no_viewer))
            }
        }
    }

    private fun showModels() {
        background({ Capability.entries.associateWith(services.models::availability) }) { models ->
            val message = models.entries.joinToString("\n") { (capability, status) ->
                val label = if (capability == Capability.ASR) getString(R.string.asr) else getString(R.string.llm)
                when (status) {
                    is ModelAvailability.Ready -> getString(R.string.model_ready, label, status.model.manifest.id, status.model.manifest.version)
                    is ModelAvailability.Unavailable -> getString(R.string.model_unavailable, label)
                }
            }
            AlertDialog.Builder(this).setTitle(getString(R.string.local_tools))
                .setMessage(getString(R.string.model_status, message))
                .setPositiveButton(getString(R.string.process_queue)) { _, _ -> runProcessing() }
                .setNeutralButton(getString(R.string.import_manifest)) { _, _ -> openDocument(PICK_MANIFEST, "application/json") }
                .setNegativeButton(getString(R.string.close), null).show()
        }
    }

    private fun runProcessing() {
        services.inference.execute {
            var processed = 0
            try {
                while (processed < 100 && services.pipeline.runNext() != null) processed++
                runOnUiThread { toast(if (processed == 0) getString(R.string.no_jobs) else getString(R.string.queue_run, processed)) }
            } catch (_: Exception) {
                runOnUiThread { toast(getString(R.string.queue_read_failed)) }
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
            else toast(getString(R.string.grant_mic))
        } else if (requestCode == NOTIFICATION_PERMISSION) {
            controller.start()
        }
    }

    private fun refreshRecording() {
        val state = controller.state()
        val issue = services.recordingIssue
        if (state == displayedRecordingState && issue == displayedRecordingIssue) return
        displayedRecordingIssue = issue
        if ((displayedRecordingState is RecordingState.Running || displayedRecordingState == RecordingState.Stopping) &&
            (state == RecordingState.Idle || state is RecordingState.Interrupted)) refresh()
        displayedRecordingState = state
        recordingButton.isEnabled = state != RecordingState.Stopping
        val active = state is RecordingState.Running || state == RecordingState.Starting
        recordingButton.setText(when {
            active -> R.string.stop_recording
            state == RecordingState.Stopping -> R.string.mic_saving
            else -> R.string.record_audio
        })
        ui.buttonAppearance(recordingButton, active)
        val label = when (state) {
            RecordingState.Idle -> getString(R.string.mic_idle)
            RecordingState.Starting -> getString(R.string.mic_start)
            RecordingState.Stopping -> getString(R.string.mic_saving)
            is RecordingState.Running -> getString(R.string.mic_on)
            RecordingState.PermissionRequired -> getString(R.string.mic_permission)
            RecordingState.LowSpace -> getString(R.string.mic_low_space)
            is RecordingState.Interrupted -> {
                val reason = when (state.gap.reason) {
                    GapReason.PROCESS_INTERRUPTED -> getString(R.string.process_interrupted)
                    GapReason.PERMISSION_REVOKED -> getString(R.string.permission_revoked)
                    GapReason.MICROPHONE_UNAVAILABLE -> getString(R.string.mic_unavailable)
                    GapReason.LOW_SPACE -> getString(R.string.low_space)
                    GapReason.WRITE_FAILED -> getString(R.string.write_failed)
                }
                val until = state.gap.recordedThrough?.atZone(ZoneId.systemDefault())?.toLocalTime()?.withNano(0)
                if (until == null) getString(R.string.gap, reason) else getString(R.string.gap_until, until, reason)
            }
        }
        val message = listOfNotNull(label, issue).joinToString(" · ")
        if (recordingStatus.text != message) recordingStatus.text = message
        recordingStatus.setTextColor(ui.color(if (active) R.color.forest else R.color.muted))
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
                        val output = contentResolver.openOutputStream(uri, "wt") ?: throw IOException(getString(R.string.export_write_failed))
                        output.use { target -> local.inputStream().use { it.copyTo(target) } }
                    } finally {
                        local.delete()
                    }
                }) { toast(getString(R.string.exported)) }
            }
            PICK_MANIFEST -> background({
                val stream = contentResolver.openInputStream(uri) ?: throw IOException(getString(R.string.invalid_manifest))
                val bytes = stream.use { input ->
                    val buffer = ByteArray(16_385)
                    var offset = 0
                    while (offset < buffer.size) {
                        val read = input.read(buffer, offset, buffer.size - offset)
                        if (read < 0) break
                        offset += read
                    }
                    require(offset <= 16_384) { getString(R.string.oversized_manifest) }
                    buffer.copyOf(offset)
                }
                Contract.json.decodeFromString<ModelManifest>(bytes.decodeToString())
            }) { manifest ->
                importManifest = manifest
                AlertDialog.Builder(this).setTitle(manifest.id)
                    .setMessage(getString(R.string.model_details, manifest.version, manifest.bytes, manifest.license))
                    .setPositiveButton(getString(R.string.choose_model)) { _, _ -> openDocument(PICK_MODEL) }
                    .setNegativeButton(getString(R.string.cancel), null).show()
            }
            PICK_MODEL -> {
                val manifest = importManifest ?: return
                services.inference.execute {
                    val result = services.models.install(manifest) {
                        contentResolver.openInputStream(uri) ?: throw IOException(getString(R.string.read_model_failure))
                    }
                    runOnUiThread {
                        toast(when (result) {
                            is ModelInstallResult.Installed -> getString(R.string.installed)
                            is ModelInstallResult.Rejected -> getString(R.string.install_rejected, result.reason)
                            ModelInstallResult.Cancelled -> getString(R.string.cancelled_install)
                        })
                    }
                }
            }
        }
    }

    private fun button(label: String, click: () -> Unit) =
        ui.button(label, action = click)

    private fun <T> background(
        work: () -> T,
        failure: (Exception) -> Unit = { toast(it.localizedMessage ?: getString(R.string.local_processing_failed)) },
        executor: ExecutorService = services.io,
        success: (T) -> Unit,
    ): Future<*> =
        executor.submit {
            try {
                val value = work()
                runOnUiThread { if (!isDestroyed) success(value) }
            } catch (error: Exception) {
                runOnUiThread { if (!isDestroyed) failure(error) }
            }
        }

    override fun onDestroy() {
        reviewJob?.cancel(true)
        super.onDestroy()
    }

    private fun toast(value: String) = Toast.makeText(this, value, Toast.LENGTH_LONG).show()

    private companion object {
        const val PENDING_PREFIX = "submitted_note/"
        const val PICK_ATTACHMENT = 1
        const val EXPORT = 2
        const val PICK_MANIFEST = 3
        const val PICK_MODEL = 4
        const val MICROPHONE_PERMISSION = 5
        const val NOTIFICATION_PERMISSION = 6
    }
}
