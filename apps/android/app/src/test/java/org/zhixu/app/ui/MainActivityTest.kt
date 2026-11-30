package org.zhixu.app.ui

import android.os.Looper
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Implementation
import org.robolectric.annotation.Implements
import org.robolectric.annotation.RealObject
import org.robolectric.shadow.api.Shadow
import org.zhixu.app.recording.RecordingJournal
import org.zhixu.app.recording.RecordingRecovery
import org.robolectric.annotation.Config
import org.zhixu.app.recording.RecordingState
import org.zhixu.app.services
import java.io.File
import javax.xml.parsers.DocumentBuilderFactory
import org.w3c.dom.Element
import java.time.Duration
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import org.zhixu.app.domain.Kind
import org.zhixu.app.persistence.CaptureInput

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "w360dp-h640dp")
class MainActivityTest {
    private fun View.visibleTree(): Sequence<View> = sequence {
        if (visibility != View.VISIBLE) return@sequence
        yield(this@visibleTree)
        if (this@visibleTree is ViewGroup) {
            for (index in 0 until childCount) yieldAll(getChildAt(index).visibleTree())
        }
    }
    private fun MainActivity.views() = window.decorView.visibleTree()
    private fun MainActivity.button(label: String) = views().filterIsInstance<Button>()
        .firstOrNull { it.text == label } ?: error("Missing action: $label")
    private fun MainActivity.hasText(value: String) = views().filterIsInstance<TextView>().any { value in it.text }
    private fun MainActivity.finishReads() {
        repeat(3) {
            services.io.submit {}.get()
            services.weeklyReads.submit {}.get()
            shadowOf(Looper.getMainLooper()).idle()
        }
    }

    @Test fun reviewEmptyStateCanReturnToComposer() {
        Robolectric.buildActivity(MainActivity::class.java).setup().use { lifecycle ->
            val app = lifecycle.get()
            app.finishReads()
            app.button("回顾").performClick()
            assertTrue(app.button("回顾").isSelected)
            assertTrue(app.hasText("本周还没有记录"))
            app.button("写一条记录").performClick()
            assertTrue(app.button("今天").isSelected)
            assertTrue(app.views().filterIsInstance<EditText>().single().hasFocus())
        }
    }

    @Test fun savingCreatesOneSearchableLocalNoteAndAccessibleCard() {
        Robolectric.buildActivity(MainActivity::class.java).setup().use { lifecycle ->
            val app = lifecycle.get()
            val editor = app.views().filterIsInstance<EditText>().first()
            editor.setText("合成记录 河岸")
            app.button("保存记录").performClick()
            app.finishReads()
            assertTrue(editor.text.isEmpty())
            assertTrue(app.hasText("已保存到本机"))
            app.button("资料库").performClick()
            app.finishReads()
            val card = app.views().first { it.isClickable && it.contentDescription?.contains("合成记录 河岸") == true }
            card.performClick()
            app.finishReads()
            val dialog = org.robolectric.shadows.ShadowAlertDialog.getLatestAlertDialog()
            assertTrue(dialog.isShowing)
            assertTrue(dialog.window!!.decorView.visibleTree().filterIsInstance<TextView>().any { it.text.toString() == "合成记录 河岸" })
            assertEquals(1, app.services.io.submit<Int> { app.services.repository.search("河岸", 10).size }.get())
        }
    }

    @Test fun attachmentCardNamesTheStoredOriginalWithoutInventingBodyText() {
        Robolectric.buildActivity(MainActivity::class.java).setup().use { lifecycle ->
            val app = lifecycle.get()
            app.services.io.submit {
                app.services.repository.save(CaptureInput(Kind.DOCUMENT, attachments = listOf(
                    org.zhixu.app.persistence.AttachmentInput("合成资料.txt", "text/plain") { "fixture".byteInputStream() }
                )))
            }.get()
            lifecycle.pause().resume()
            app.button("资料库").performClick()
            app.finishReads()
            assertTrue(app.views().any { it.isClickable && it.contentDescription?.contains("合成资料.txt") == true })
            app.button("回顾").performClick()
            assertFalse(app.hasText("本周片段"))
        }
    }

    @Test fun rotatingDuringSaveKeepsNewTypingAndCreatesOnlyOneRecord() {
        Robolectric.buildActivity(MainActivity::class.java).setup().use { lifecycle ->
            val app = lifecycle.get()
            app.finishReads()
            val gate = CountDownLatch(1)
            app.services.io.submit { gate.await(5, TimeUnit.SECONDS) }
            try {
                val editor = app.views().filterIsInstance<EditText>().single()
                editor.setText("旋转中的记录")
                app.button("保存记录").performClick()
                assertFalse(app.hasText("已保存到本机"))
                editor.setText("下一份草稿")
                lifecycle.recreate()
            } finally {
                gate.countDown()
            }
            val restored = lifecycle.get()
            restored.finishReads()
            assertEquals("下一份草稿", restored.views().filterIsInstance<EditText>().single().text.toString())
            assertEquals(listOf("旋转中的记录"), restored.services.io.submit<List<String>> {
                restored.services.repository.recent().map { it.body }
            }.get())
        }
    }

    @Test fun rejectedSaveKeepsTheDraftAndShowsFailure() {
        Robolectric.buildActivity(MainActivity::class.java).setup().use { lifecycle ->
            val app = lifecycle.get()
            app.services.io.submit {
                app.services.repository.save(CaptureInput(Kind.NOTE, "早先的原件", externalSourceKey = "fixture-conflict"))
            }.get()
            app.services.preferences.edit().putString("pending_note", "新的草稿").putString("pending_key", "fixture-conflict").commit()
            val editor = app.views().filterIsInstance<EditText>().single()
            editor.setText("新的草稿")
            app.button("保存记录").performClick()
            app.finishReads()
            assertEquals("新的草稿", editor.text.toString())
            assertTrue(app.hasText("保存失败"))
            assertFalse(app.hasText("已保存到本机"))
        }
    }

    private fun MainActivity.journalKeyOnDisk(text: String): String {
        val file = File(applicationInfo.dataDir, "shared_prefs/workspace.xml")
        val values = DocumentBuilderFactory.newInstance().newDocumentBuilder().parse(file).getElementsByTagName("string")
        val entry = (0 until values.length).map { values.item(it) as Element }
            .singleOrNull { it.textContent == text && it.getAttribute("name").startsWith("submitted_note/") }
        assertNotNull("The submitted text and source key must be recoverable directly from disk", entry)
        return entry!!.getAttribute("name").removePrefix("submitted_note/").also { assertTrue(it.isNotBlank()) }
    }

    @Test fun submittedTextIsOnDiskBeforeNewTypingEvenWhenTheWriterIsBlocked() {
        Robolectric.buildActivity(MainActivity::class.java).setup().use { lifecycle ->
            val app = lifecycle.get()
            app.finishReads()
            val entered = CountDownLatch(1)
            val release = CountDownLatch(1)
            app.services.io.execute { entered.countDown(); release.await(20, TimeUnit.SECONDS) }
            val text = "等待导入时提交 A<&>"
            val next = "正在输入 B"
            val editor = app.views().filterIsInstance<EditText>().single()
            val sourceKey = try {
                assertTrue(entered.await(2, TimeUnit.SECONDS))
                editor.setText(text)
                app.button("保存记录").performClick()
                editor.setText(next)
                assertFalse(app.hasText("已保存到本机"))
                app.journalKeyOnDisk(text)
            } finally { release.countDown() }
            app.finishReads()
            assertEquals(next, editor.text.toString())
            val rows = app.services.io.submit<List<String>> {
                val id = app.services.repository.save(CaptureInput(Kind.NOTE, text, externalSourceKey = sourceKey))
                assertEquals(id, app.services.repository.recent().single().recordId)
                app.services.repository.recent().map { it.body }
            }.get()
            assertEquals(listOf(text), rows)
        }
    }

    @Test fun failedJournalWriteKeepsTheTextAndAllowsAnExplicitRetry() {
        Robolectric.buildActivity(MainActivity::class.java).setup().use { lifecycle ->
            val app = lifecycle.get()
            app.finishReads()
            val editor = app.views().filterIsInstance<EditText>().single()
            val directory = File(app.applicationInfo.dataDir, "shared_prefs")
            val backup = File(app.applicationInfo.dataDir, "round-two-test-prefs")
            assertTrue(directory.renameTo(backup))
            try {
                assertTrue(directory.createNewFile()) // A file at the directory path makes the real commit fail.
                editor.setText("暂存失败的原文")
                app.button("保存记录").performClick()
                assertTrue(app.hasText("草稿暂存失败"))
                assertEquals("暂存失败的原文", editor.text.toString())
                assertTrue(app.button("保存记录").isEnabled)
                app.finishReads()
                assertTrue(app.services.io.submit<Boolean> { app.services.repository.recent().isEmpty() }.get())
            } finally {
                directory.delete()
                assertTrue(backup.renameTo(directory))
            }
            val release = CountDownLatch(1)
            app.services.io.execute { release.await(20, TimeUnit.SECONDS) }
            try {
                app.button("保存记录").performClick()
                app.journalKeyOnDisk("暂存失败的原文")
            } finally { release.countDown() }
            app.finishReads()
            assertTrue(app.hasText("已保存到本机"))
            assertEquals(listOf("暂存失败的原文"), app.services.io.submit<List<String>> {
                app.services.repository.recent().map { it.body }
            }.get())
        }
    }

    @Test fun busyWeeklyReaderCannotDelayCapture() {
        Robolectric.buildActivity(MainActivity::class.java).setup().use { lifecycle ->
            val app = lifecycle.get()
            app.finishReads()
            val gate = CountDownLatch(1)
            val entered = CountDownLatch(1)
            app.services.weeklyReads.execute { entered.countDown(); gate.await(10, TimeUnit.SECONDS) }
            try {
                assertTrue(entered.await(2, TimeUnit.SECONDS))
                lifecycle.pause().resume()
                app.views().filterIsInstance<EditText>().single().setText("独立写入")
                app.button("保存记录").performClick()
                val rows = app.services.io.submit<List<String>> { app.services.repository.recent().map { it.body } }
                assertEquals(listOf("独立写入"), rows.get(2, TimeUnit.SECONDS))
            } finally { gate.countDown() }
        }
    }

    @Test fun failedSubmissionCanBeRetriedAfterRotationAndAnotherSuccessfulSave() {
        Robolectric.buildActivity(MainActivity::class.java).setup().use { lifecycle ->
            var app = lifecycle.get()
            app.finishReads()
            val db = app.openOrCreateDatabase("zhixu.db", 0, null)
            db.execSQL("CREATE TRIGGER fail_capture BEFORE INSERT ON records BEGIN SELECT RAISE(ABORT, 'fixture'); END")
            val editor = app.views().filterIsInstance<EditText>().single()
            val gate = CountDownLatch(1)
            app.services.io.submit { gate.await(5, TimeUnit.SECONDS) }
            try {
                editor.setText("第一份失败草稿")
                app.button("保存记录").performClick()
                editor.setText("第二份继续写")
            } finally { gate.countDown() }
            app.finishReads()
            db.execSQL("DROP TRIGGER fail_capture")
            db.close()
            assertTrue(app.hasText("第一份失败草稿"))
            lifecycle.recreate()
            app = lifecycle.get()
            assertEquals("第二份继续写", app.views().filterIsInstance<EditText>().single().text.toString())
            app.button("保存记录").performClick()
            app.finishReads()
            assertTrue(app.hasText("第一份失败草稿"))
            app.button("重试这份草稿").performClick()
            app.finishReads()
            val stored = app.services.io.submit<List<String>> { app.services.repository.recent().map { it.body } }.get()
            assertEquals(listOf("第一份失败草稿", "第二份继续写").sorted(), stored.sorted())
        }
    }

    @Test fun failedWeeklyRefreshReplacesTheAccessibleSuccessCount() {
        Robolectric.buildActivity(MainActivity::class.java).setup().use { lifecycle ->
            val app = lifecycle.get()
            app.finishReads()
            fun card() = app.views().first { it.contentDescription?.contains("查看本周回顾") == true }
            assertTrue(card().contentDescription.contains("0 条记录"))
            app.openOrCreateDatabase("zhixu.db", 0, null).use { it.execSQL("DROP TABLE records") }
            lifecycle.pause().resume()
            app.finishReads()
            assertTrue(app.hasText("读取本机资料失败"))
            assertTrue(card().contentDescription.contains("读取本机资料失败"))
            assertFalse(card().contentDescription.contains("0 条记录"))
        }
    }

    @Test fun sundayMidnightRefreshesBothTheDateAndWeekWhileResumedOrReturning() {
        val original = java.util.TimeZone.getDefault()
        try {
            java.util.TimeZone.setDefault(java.util.TimeZone.getTimeZone("UTC"))
            Robolectric.buildActivity(ClockedActivity::class.java).setup().use { lifecycle ->
                val app = lifecycle.get()
                app.services.io.submit {
                    app.services.repository.save(CaptureInput(Kind.NOTE, "周日原文", occurredAt = app.instant))
                }.get()
                lifecycle.pause().resume()
                app.finishReads()
                assertTrue(app.hasText("11 月 29 日"))
                assertTrue(app.hasText("1 条记录 · 活跃 1 天"))
                app.instant = java.time.Instant.parse("2026-11-30T00:00:01Z")
                shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(1))
                app.finishReads()
                assertTrue(app.hasText("11 月 30 日"))
                assertTrue(app.hasText("0 条记录 · 活跃 0 天"))
                lifecycle.pause()
                app.instant = java.time.Instant.parse("2026-12-01T02:00:00Z")
                lifecycle.resume()
                app.finishReads()
                assertTrue(app.hasText("12 月 1 日"))
            }
        } finally { java.util.TimeZone.setDefault(original) }
    }

    class ClockedActivity : MainActivity() {
        var instant: java.time.Instant = java.time.Instant.parse("2026-11-29T23:59:58Z")
        override fun currentInstant() = instant
    }

    @Test fun recreationKeepsTheOpenLibrarySearchAndUnsubmittedDraft() {
        Robolectric.buildActivity(MainActivity::class.java).setup().use { lifecycle ->
            var app = lifecycle.get()
            app.views().filterIsInstance<EditText>().first().setText("尚未提交的草稿")
            app.button("资料库").performClick()
            app.views().filterIsInstance<EditText>().single().setText("查询草木")
            lifecycle.recreate()
            app = lifecycle.get()
            app.finishReads()
            assertTrue(app.button("资料库").isSelected)
            assertEquals("查询草木", app.views().filterIsInstance<EditText>().single().text.toString())
            app.button("今天").performClick()
            assertEquals("尚未提交的草稿", app.views().filterIsInstance<EditText>().single().text.toString())
        }
    }

    private fun MainActivity.assertCommittedRecording() {
        finishReads()
        shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(2))
        finishReads()
        assertEquals(listOf(Kind.AUDIO), services.io.submit<List<Kind>> { services.repository.recent().map { it.kind } }.get())
        assertTrue("Recent card shows the stored WAV", views().any { it.isClickable && it.contentDescription?.contains(".wav") == true })
        assertTrue("Weekly count includes the same committed recording", hasText("1 条记录 · 活跃 1 天"))
    }

    @Test fun stoppedMicrophoneSegmentRefreshesWeeklyAfterBusyWriterCommits() {
        Robolectric.buildActivity(MainActivity::class.java).setup().use { lifecycle ->
            val app = lifecycle.get()
            app.finishReads()
            val release = CountDownLatch(1)
            app.services.io.execute { check(release.await(15, TimeUnit.SECONDS)) }
            try {
                val session = app.services.journal.begin { segment -> app.services.io.execute { app.services.ingest(segment) } }
                app.services.recordingState = RecordingState.Running(session.id, session.startedAt)
                shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(1))
                session.append(byteArrayOf(1, 2, 3, 4))
                session.stop()
                app.services.recordingState = RecordingState.Idle
                shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(1))
                app.services.weeklyReads.submit {}.get(3, TimeUnit.SECONDS)
                shadowOf(Looper.getMainLooper()).idle()
                assertTrue(app.hasText("0 条记录 · 活跃 0 天"))
            } finally { release.countDown() }
            app.assertCommittedRecording()
        }
    }

    // Pause startup before the real journal scan to give the independent weekly reader a turn.
    @Implements(RecordingJournal::class, isInAndroidSdk = false)
    class PausedRecovery {
        @RealObject private lateinit var journal: RecordingJournal
        @Implementation fun recover(): RecordingRecovery {
            entered.countDown()
            check(release.await(15, TimeUnit.SECONDS))
            return Shadow.directlyOn(journal, RecordingJournal::class.java, "recover")
        }
        companion object {
            val entered = CountDownLatch(1)
            val release = CountDownLatch(1)
        }
    }

    @Test
    @Config(shadows = [PausedRecovery::class], instrumentedPackages = ["org.zhixu.app.recording"])
    fun coldStartRecoveryRefreshesWeeklyAfterFirstRead() {
        val context = RuntimeEnvironment.getApplication()
        val journal = RecordingJournal(File(context.filesDir, "recordings"))
        val session = journal.begin()
        session.append(byteArrayOf(1, 2, 3, 4))
        session.stop()
        Robolectric.buildActivity(MainActivity::class.java).setup().use { lifecycle ->
            val app = lifecycle.get()
            try {
                assertTrue("Startup recovery is waiting on the write thread", PausedRecovery.entered.await(3, TimeUnit.SECONDS))
                app.services.weeklyReads.submit {}.get(3, TimeUnit.SECONDS)
                shadowOf(Looper.getMainLooper()).idle()
                assertTrue(app.hasText("0 条记录 · 活跃 0 天"))
            } finally { PausedRecovery.release.countDown() }
            app.assertCommittedRecording()
        }
    }

    @Test fun recordingStatusHasTextForIdleAndStopping() {
        Robolectric.buildActivity(MainActivity::class.java).setup().use { lifecycle ->
            val app = lifecycle.get()
            app.finishReads()
            assertTrue(app.hasText("麦克风待命"))
            app.services.recordingState = RecordingState.Stopping
            shadowOf(Looper.getMainLooper()).idleFor(Duration.ofSeconds(1))
            assertTrue(app.hasText("正在保存录音"))
            assertFalse(app.button("正在保存录音").isEnabled)
        }
    }
}
