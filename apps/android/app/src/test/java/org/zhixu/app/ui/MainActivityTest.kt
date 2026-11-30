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
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.zhixu.app.recording.RecordingState
import org.zhixu.app.services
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
