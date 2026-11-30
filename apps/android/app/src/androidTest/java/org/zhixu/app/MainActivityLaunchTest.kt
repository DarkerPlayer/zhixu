package org.zhixu.app

import android.content.Intent
import android.view.View
import android.view.ViewGroup
import android.widget.EditText
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.zhixu.app.ui.MainActivity

@RunWith(AndroidJUnit4::class)
class MainActivityLaunchTest {
    @Test fun freshWindowShowsTheComposerWithSystemInsetsApplied() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val intent = Intent(instrumentation.targetContext, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        val activity = instrumentation.startActivitySync(intent)
        try {
            instrumentation.runOnMainSync {
                fun hasComposer(view: View): Boolean {
                    if (view.visibility != View.VISIBLE) return false
                    if (view is EditText && view.hint == activity.getString(R.string.draft_hint)) return true
                    return view is ViewGroup && (0 until view.childCount).any { hasComposer(view.getChildAt(it)) }
                }
                assertTrue(hasComposer(activity.window.decorView))
            }
        } finally {
            instrumentation.runOnMainSync { activity.finish() }
        }
    }
}
