package org.zhixu.app.inference

import java.time.Clock
import java.time.Duration
import java.util.concurrent.CancellationException
import org.zhixu.app.persistence.AssetFiles
import org.zhixu.app.persistence.OfflineRepository
import org.zhixu.app.persistence.sha256
import org.zhixu.app.domain.Derivation
import org.zhixu.app.domain.Evidence
import org.zhixu.app.processing.Job
import org.zhixu.app.processing.JobStatus
import org.zhixu.app.processing.ProcessingQueue
import org.zhixu.app.processing.ResourcePolicy
import org.zhixu.app.processing.ResourceSnapshot

class LocalPipeline(
    private val repository: OfflineRepository,
    private val assets: AssetFiles,
    private val queue: ProcessingQueue,
    private val models: ModelManager,
    private val asr: Map<String, AsrProvider> = emptyMap(),
    private val llm: Map<String, LlmProvider> = emptyMap(),
    private val clock: Clock = Clock.systemUTC(),
    private val policy: ResourcePolicy = ResourcePolicy(),
    private val currentResources: () -> ResourceSnapshot = { ResourceSnapshot() },
) {
    @Synchronized
    fun runNext(resources: ResourceSnapshot = currentResources()): Job? {
        if (policy.block(resources) != null) return null
        val lease = queue.claim(clock.instant(), Duration.ofMinutes(10)) ?: return null
        val cancellation = Cancellation { !queue.owns(lease, clock.instant()) || policy.block(currentResources()) != null }
        try {
            cancellation.check()
            val candidate = when (lease.taskType) {
                "transcript" -> transcribe(lease, cancellation)
                "summary" -> summarize(lease, cancellation)
                else -> throw Unavailable("No local provider for ${lease.taskType}")
            }
            cancellation.check()
            queue.finish(lease, JobStatus.SUCCEEDED, clock.instant()) { repository.addDerivation(candidate) }
        } catch (_: CancellationException) {
            val blocked = policy.block(currentResources())
            if (blocked != null) {
                // Release the lease for a future pass when the device can process jobs again.
                if (queue.finish(lease, JobStatus.BLOCKED, clock.instant(), blocked.name)) queue.retry(lease.jobId)
            } else {
                queue.finish(lease, JobStatus.CANCELLED, clock.instant())
            }
        } catch (unavailable: Unavailable) {
            queue.finish(lease, JobStatus.BLOCKED, clock.instant(), unavailable.message)
        } catch (_: OutOfMemoryError) {
            queue.finish(lease, JobStatus.FAILED, clock.instant(), "Insufficient memory for local inference")
        } catch (_: Exception) {
            queue.finish(lease, JobStatus.FAILED, clock.instant(), "Local inference failed")
        }
        return queue.get(lease.jobId)
    }

    @Synchronized
    fun answer(question: String, cancellation: Cancellation = Cancellation.NONE): Answer {
        require(question.isNotBlank())
        val evidence = context(repository.search(question, 8).map { it.evidence })
        if (evidence.isEmpty()) return Answer.SourcesOnly(emptyList(), "No matching local evidence")
        val token = Cancellation { cancellation.isCancelled() || policy.block(currentResources()) != null }
        try {
            token.check()
            val model = model(Capability.LLM)
            val provider = llm[model.manifest.runtime] ?: throw Unavailable("LLM runtime unavailable")
            val result = provider.answer(model, question.take(512), evidence.prompt(), token)
            token.check()
            if (!model.file.isFile) throw Unavailable("Model disappeared during inference")
            val cited = citations(result, evidence)
            return if (cited == null) {
                Answer.SourcesOnly(evidence.values.toList(), "Model returned an invalid evidence reference")
            } else {
                Answer.Generated(result.text, cited)
            }
        } catch (error: Unavailable) {
            return Answer.SourcesOnly(evidence.values.toList(), error.message ?: "Local inference unavailable")
        } catch (_: CancellationException) {
            return Answer.SourcesOnly(evidence.values.toList(), "Local inference cancelled or deferred")
        } catch (_: OutOfMemoryError) {
            return Answer.SourcesOnly(evidence.values.toList(), "Insufficient memory for local inference")
        } catch (_: Exception) {
            return Answer.SourcesOnly(evidence.values.toList(), "Local inference failed")
        }
    }

    private fun transcribe(job: Job, cancellation: Cancellation): Derivation {
        val model = model(Capability.ASR)
        val provider = asr[model.manifest.runtime] ?: throw Unavailable("ASR runtime unavailable")
        val record = repository.get(job.recordId)
        if (record.record.deleted) throw Unavailable("Original was deleted")
        val asset = record.assets.singleOrNull { it.mime.startsWith("audio/") }
            ?: throw Unavailable("One original audio attachment is required")
        val source = AssetRef(asset, assets.verify(asset))
        val transcript = provider.transcribe(model, source, cancellation)
        if (!model.file.isFile) throw Unavailable("Model disappeared during inference")
        val evidence = transcript.segments.map {
            Evidence(job.recordId, job.inputRevision, startMs = it.startMs, endMs = it.endMs, quote = it.text)
        }
        return result(job, model, asset.sha256, evidence.joinToString("\n") { it.quote }, evidence)
    }

    private fun summarize(job: Job, cancellation: Cancellation): Derivation {
        val model = model(Capability.LLM)
        val provider = llm[model.manifest.runtime] ?: throw Unavailable("LLM runtime unavailable")
        val original = repository.getVersion(job.recordId, job.inputRevision)
        val record = repository.get(job.recordId)
        if (record.record.deleted) throw Unavailable("Original was deleted")
        val originalText = Evidence(job.recordId, job.inputRevision, quote = original.body)
        val transcript = record.derivations.lastOrNull {
            it.taskType == "transcript" && it.inputLocalRevision == job.inputRevision && !it.stale
        }
        val sources = listOf(originalText) + transcript?.evidence.orEmpty()
        val available = context(sources)
        if (available.isEmpty()) throw Unavailable("No local text or transcript for summarization")
        val generated = provider.summarize(model, available.prompt(), cancellation)
        if (!model.file.isFile) throw Unavailable("Model disappeared during inference")
        val cited = citations(generated, available) ?: throw IllegalArgumentException("Invalid evidence reference")
        val digest = sha256(sources.joinToString("\n") { it.quote }.encodeToByteArray())
        return result(job, model, digest, generated.text, cited)
    }

    private fun result(job: Job, model: InstalledModel, hash: String, text: String, evidence: List<Evidence>) =
        Derivation(
            recordId = job.recordId, inputLocalRevision = job.inputRevision, inputSha256 = hash,
            taskType = job.taskType, processorVersion = model.manifest.runtime, modelProfile = model.manifest.sha256,
            result = text, evidence = evidence, createdAt = clock.instant().toString(),
        )

    private fun model(capability: Capability): InstalledModel = when (val status = models.availability(capability)) {
        is ModelAvailability.Ready -> status.model
        is ModelAvailability.Unavailable -> throw Unavailable(status.reason)
    }

    private fun context(sources: List<Evidence>): Map<String, Evidence> =
        sources.asSequence().filter { it.quote.isNotBlank() }.take(8)
            .map { it.copy(quote = it.quote.take(320)) }
            .mapIndexed { index, evidence -> "source-${index + 1}" to evidence }.toMap()

    private fun Map<String, Evidence>.prompt(): List<PromptEvidence> =
        entries.map { (id, evidence) -> PromptEvidence(id, evidence.quote) }

    private fun citations(result: GeneratedText, evidence: Map<String, Evidence>): List<Evidence>? {
        val references = result.citations.distinct()
        if (result.text.isBlank() || references.isEmpty() || references.any { it !in evidence }) return null
        return references.map(evidence::getValue)
    }

    private class Unavailable(reason: String) : IllegalStateException(reason)
}
