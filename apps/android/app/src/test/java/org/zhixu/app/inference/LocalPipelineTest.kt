package org.zhixu.app.inference

import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.zhixu.app.persistence.*
import org.zhixu.app.domain.Kind
import org.zhixu.app.processing.*
import java.io.File

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class LocalPipelineTest {
    @get:Rule val folder = TemporaryFolder()

    @Test fun missingProviderAndMemoryFailureNeverCreateTranscript() {
        TestLibrary(folder.root).open().use { library ->
            val id = library.repository.save(CaptureInput(Kind.AUDIO, attachments = listOf(
                AttachmentInput("synthetic.wav", "audio/wav") { "abc".byteInputStream() }
            )))
            val queue = ProcessingQueue(library.database)
            val models = ModelManager(File(folder.root, "models"))
            val provider = AsrProvider { _, _, _ -> throw OutOfMemoryError("fixture") }
            val pipeline = LocalPipeline(library.repository, library.assets, queue, models, asr = mapOf("fake" to provider))
            val job = queue.enqueue(id, 1, "transcript", "local-default")
            assertEquals(JobStatus.BLOCKED, pipeline.runNext(ResourceSnapshot())?.status)
            assertTrue(library.repository.get(id).derivations.isEmpty())
            models.install(manifest(Capability.ASR)) { "weights".byteInputStream() }
            queue.retry(job)
            assertEquals(JobStatus.FAILED, pipeline.runNext(ResourceSnapshot())?.status)
            assertTrue(library.repository.get(id).derivations.isEmpty())
            assertEquals("abc", library.assets.resolve(library.repository.get(id).assets.single()).readText())
        }
    }

    @Test fun supportedProviderPersistsOnlyActualEvidenceAndCancellationDoesNotPublish() {
        TestLibrary(folder.root).open().use { library ->
            val id = library.repository.save(CaptureInput(Kind.AUDIO, attachments = listOf(
                AttachmentInput("synthetic.wav", "audio/wav") { "abc".byteInputStream() }
            )))
            val queue = ProcessingQueue(library.database)
            val models = ModelManager(File(folder.root, "models"))
            models.install(manifest(Capability.ASR)) { "weights".byteInputStream() }
            val fake = AsrProvider { _, _, token ->
                token.check()
                Transcript(listOf(TranscriptSegment(20, 120, "合成转写")))
            }
            val pipeline = LocalPipeline(library.repository, library.assets, queue, models, asr = mapOf("fake" to fake))
            val idJob = queue.enqueue(id, 1, "transcript", "local-default")
            assertEquals(JobStatus.SUCCEEDED, pipeline.runNext(ResourceSnapshot())?.status)
            assertEquals(120L, library.repository.search("转写", 5).single().evidence.endMs)
            assertEquals("合成转写", library.repository.get(id).derivations.single().result)

            val cancelId = queue.enqueue(id, 1, "transcript", "another-profile")
            val cancellingProvider = AsrProvider { _, _, token ->
                queue.cancel(cancelId)
                token.check()
                fail("cancelled provider returned")
                Transcript(emptyList())
            }
            val cancelling = LocalPipeline(library.repository, library.assets, queue, models, asr = mapOf("fake" to cancellingProvider))
            cancelling.runNext(ResourceSnapshot())
            assertEquals(JobStatus.CANCELLED, queue.get(cancelId).status)
            assertEquals(JobStatus.SUCCEEDED, queue.get(idJob).status)
            assertEquals(1, library.repository.get(id).derivations.size)
        }
    }

    @Test fun nonexistentModelCitationReturnsAvailableSourceOnly() {
        TestLibrary(folder.root).open().use { library ->
            val id = library.repository.save(CaptureInput(Kind.NOTE, "合成会议记录"))
            val queue = ProcessingQueue(library.database)
            val models = ModelManager(File(folder.root, "models"))
            models.install(manifest(Capability.LLM)) { "weights".byteInputStream() }
            val fake = object : LlmProvider {
                override fun summarize(model: InstalledModel, evidence: List<PromptEvidence>, cancellation: Cancellation) =
                    GeneratedText("无证据的主张", listOf("external"))
                override fun answer(model: InstalledModel, question: String, evidence: List<PromptEvidence>, cancellation: Cancellation) =
                    GeneratedText("无证据的主张", listOf("external"))
            }
            val pipeline = LocalPipeline(library.repository, library.assets, queue, models, llm = mapOf("fake" to fake))
            val result = pipeline.answer("会议")
            assertTrue(result is Answer.SourcesOnly)
            assertEquals(id, (result as Answer.SourcesOnly).evidence.single().recordId)
        }
    }

    private fun manifest(capability: Capability) = ModelManifest(
        "fixture", "1", "fixture:synthetic", "test-only", sha256("weights".encodeToByteArray()),
        "fake", capability, 7
    )
}
