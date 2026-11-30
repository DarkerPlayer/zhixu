package org.zhixu.app.inference

import java.io.IOException
import java.io.InputStream
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import org.zhixu.app.persistence.sha256

class ModelManagerTest {
    @get:Rule val folder = TemporaryFolder()

    @Test fun interruptedOrInvalidUpdateLeavesOldModelActiveAfterRestart() {
        val manager = ModelManager(folder.root)
        val old = model("1", "first")
        assertIs<ModelInstallResult.Installed>(manager.install(old) { "first".byteInputStream() })
        assertIs<ModelInstallResult.Rejected>(manager.install(model("2", "second")) { "wrong!".byteInputStream() })
        val interrupted = manager.install(model("3", "third")) {
            object : InputStream() {
                override fun read(): Int = throw IOException("interrupted")
            }
        }
        assertIs<ModelInstallResult.Rejected>(interrupted)
        val next = ModelManager(folder.root)
        assertEquals("first", next.active(Capability.ASR)?.file?.readText())
        assertTrue(folder.root.listFiles().orEmpty().none { it.name.startsWith(".staging-") })
    }

    @Test fun missingOrCorruptActiveBytesAreUnavailable() {
        val manager = ModelManager(folder.root)
        manager.install(model("1", "first")) { "first".byteInputStream() }
        val previous = requireNotNull(manager.active(Capability.ASR))
        previous.file.writeText("corrupt")
        assertNull(manager.active(Capability.ASR))
        previous.file.delete()
        assertNull(manager.active(Capability.ASR))
    }

    @Test fun sameLengthCorruptionCannotReuseAnEarlierIntegrityCheck() {
        val manager = ModelManager(folder.root)
        val manifest = model("1", "first")
        manager.install(manifest) { "first".byteInputStream() }
        val previous = requireNotNull(manager.active(Capability.ASR))
        val timestamp = previous.file.lastModified()
        previous.file.writeText("other")
        assertTrue(previous.file.setLastModified(timestamp))
        assertNull(manager.active(Capability.ASR))
    }

    @Test fun cancelledUpdateLeavesPriorModelInstalled() {
        val manager = ModelManager(folder.root)
        manager.install(model("1", "first")) { "first".byteInputStream() }
        var opened = false
        val result = manager.install(model("2", "second"), Cancellation { opened }) {
            opened = true
            "second".byteInputStream()
        }
        assertEquals(ModelInstallResult.Cancelled, result)
        assertEquals("first", ModelManager(folder.root).active(Capability.ASR)?.file?.readText())
    }

    private fun model(version: String, content: String) = ModelManifest(
        "synthetic", version, "fixture:synthetic", "test-only", sha256(content.encodeToByteArray()),
        "fake-runtime", Capability.ASR, content.toByteArray().size.toLong()
    )

    private inline fun <reified T> assertIs(value: Any) = assertTrue(value::class.java.name, value is T)
}
