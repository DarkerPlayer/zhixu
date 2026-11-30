package org.zhixu.app.inference

import java.io.File
import java.io.InputStream
import java.nio.file.Files
import java.util.concurrent.CancellationException
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import org.zhixu.app.persistence.atomicMove
import org.zhixu.app.persistence.atomicWrite
import org.zhixu.app.persistence.copyAndHash
import org.zhixu.app.persistence.sha256
import org.zhixu.app.domain.Contract
import org.zhixu.app.domain.isSha256

@Serializable
enum class Capability(val wire: String) {
    @SerialName("asr") ASR("asr"),
    @SerialName("llm") LLM("llm"),
}

@Serializable
data class ModelManifest(
    val id: String,
    val version: String,
    val source: String,
    val license: String,
    val sha256: String,
    val runtime: String,
    val capability: Capability,
    val bytes: Long,
) {
    init {
        require(id.isNotBlank() && version.isNotBlank() && source.isNotBlank() && license.isNotBlank())
        require(runtime.length in 1..128 && bytes > 0 && sha256.isSha256())
    }
}

data class InstalledModel(val manifest: ModelManifest, val file: File)

sealed interface ModelInstallResult {
    data class Installed(val model: InstalledModel) : ModelInstallResult
    data class Rejected(val reason: String) : ModelInstallResult
    data object Cancelled : ModelInstallResult
}

sealed interface ModelAvailability {
    data class Ready(val model: InstalledModel) : ModelAvailability
    data class Unavailable(val reason: String) : ModelAvailability
}

fun interface Cancellation {
    fun isCancelled(): Boolean

    fun check() {
        if (isCancelled()) throw CancellationException("Cancelled")
    }

    companion object {
        val NONE = Cancellation { false }
    }
}

class ModelManager(private val root: File) {
    private val blobs = File(root, "artifacts")

    init { Files.createDirectories(blobs.toPath()) }

    @Synchronized
    fun install(
        manifest: ModelManifest,
        cancellation: Cancellation = Cancellation.NONE,
        open: () -> InputStream,
    ): ModelInstallResult {
        var staged: File? = null
        return try {
            cancellation.check()
            staged = File.createTempFile(".staging-", ".part", root)
            val copy = open().use { copyAndHash(it, staged, manifest.bytes, cancellation::check) }
            if (copy.bytes != manifest.bytes || copy.sha256 != manifest.sha256) {
                return ModelInstallResult.Rejected("Model length or SHA-256 does not match the manifest")
            }
            cancellation.check()
            val artifact = File(blobs, manifest.sha256)
            if (!valid(artifact, manifest)) atomicMove(staged, artifact)
            val installed = InstalledModel(manifest, artifact)
            atomicWrite(pointer(manifest.capability)) {
                it.writeText(Contract.json.encodeToString(manifest))
                cancellation.check()
            }
            ModelInstallResult.Installed(installed)
        } catch (_: CancellationException) {
            ModelInstallResult.Cancelled
        } catch (error: Exception) {
            ModelInstallResult.Rejected(error.message ?: "Model installation failed")
        } finally {
            staged?.delete()
        }
    }

    fun active(capability: Capability): InstalledModel? =
        (availability(capability) as? ModelAvailability.Ready)?.model

    @Synchronized
    fun availability(capability: Capability): ModelAvailability {
        val pointer = pointer(capability)
        if (!pointer.isFile) return ModelAvailability.Unavailable("No ${capability.wire} model is installed")
        return try {
            val manifest = Contract.json.decodeFromString<ModelManifest>(pointer.readText())
            if (manifest.capability != capability) return ModelAvailability.Unavailable("Model capability does not match")
            val artifact = File(blobs, manifest.sha256)
            if (!valid(artifact, manifest)) return ModelAvailability.Unavailable("Model is missing or failed SHA-256 verification")
            ModelAvailability.Ready(InstalledModel(manifest, artifact))
        } catch (_: Exception) {
            ModelAvailability.Unavailable("Model files or manifest are unreadable")
        }
    }

    private fun pointer(capability: Capability): File = File(root, "${capability.wire}.json")

    private fun valid(artifact: File, manifest: ModelManifest): Boolean =
        artifact.isFile && artifact.length() == manifest.bytes &&
            sha256(artifact) == manifest.sha256
}
