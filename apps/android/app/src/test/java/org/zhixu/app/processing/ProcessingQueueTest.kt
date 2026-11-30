package org.zhixu.app.processing

import java.time.Duration
import java.time.Instant
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.zhixu.app.persistence.CaptureInput
import org.zhixu.app.persistence.TestLibrary
import org.zhixu.app.domain.Kind

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class ProcessingQueueTest {
    @get:Rule val folder = TemporaryFolder()

    @Test fun expiredLeasePersistsAndOldWorkerCannotPublish() {
        val paths = TestLibrary(folder.root)
        val instant = Instant.parse("2026-11-30T00:00:00Z")
        val first = paths.open().use { library ->
            val record = library.repository.save(CaptureInput(Kind.NOTE, "合成稿"))
            val queue = ProcessingQueue(library.database)
            val id = queue.enqueue(record, 1, "summary", "local-test")
            assertEquals(id, queue.enqueue(record, 1, "summary", "local-test"))
            requireNotNull(queue.claim(instant, Duration.ofSeconds(10)))
        }
        paths.open().use { library ->
            val queue = ProcessingQueue(library.database)
            assertNull(queue.claim(instant.plusSeconds(9), Duration.ofSeconds(10)))
            val retry = requireNotNull(queue.claim(instant.plusSeconds(11), Duration.ofSeconds(10)))
            assertEquals(2, retry.attempt)
            assertFalse(queue.finish(first, JobStatus.SUCCEEDED, instant.plusSeconds(12)) { fail("expired worker published") })
            assertTrue(queue.finish(retry, JobStatus.SUCCEEDED, instant.plusSeconds(12)))
            assertEquals(JobStatus.SUCCEEDED, queue.get(first.jobId).status)
        }
    }

    @Test fun recordingAndThermalPressureDeferOnlyInference() {
        val policy = ResourcePolicy()
        assertEquals(ResourceBlock.RECORDING, policy.block(ResourceSnapshot(recording = true)))
        assertEquals(ResourceBlock.THERMAL, policy.block(ResourceSnapshot(thermalStatus = 4)))
        assertNull(policy.block(ResourceSnapshot()))
    }
}
