package org.zhixu.app.domain

import java.time.Instant
import java.time.ZoneId
import java.util.UUID
import kotlinx.serialization.Required
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject

class UnsupportedSchema(val original: String, val version: Int?) :
    IllegalArgumentException("Unsupported schema version: $version")
class Conflict(val actualRevision: Long) : IllegalStateException("Current local revision is $actualRevision")
class NotFound(id: String) : NoSuchElementException("No local value for $id")

object Contract {
    val json = Json { encodeDefaults = true }

    inline fun <reified T> decode(payload: String): T {
        val versionField = json.parseToJsonElement(payload).jsonObject["schema_version"] as? JsonPrimitive
        val version = versionField?.takeUnless { it.isString }?.intOrNull
        if (version != 1) throw UnsupportedSchema(payload, version)
        return json.decodeFromString(payload)
    }

    inline fun <reified T> encode(value: T): String = json.encodeToString(value)
}

private val sha256Pattern = Regex("[0-9a-f]{64}")
internal fun String.isSha256(): Boolean = sha256Pattern.matches(this)
internal fun newId(): String = UUID.randomUUID().toString()
private fun requireId(id: String) = require(UUID.fromString(id).toString().equals(id, ignoreCase = true))
private fun requireUtc(timestamp: String) {
    require(timestamp.endsWith("Z"))
    Instant.parse(timestamp)
}

@Serializable
enum class Kind {
    @SerialName("note") NOTE,
    @SerialName("audio") AUDIO,
    @SerialName("document") DOCUMENT,
    @SerialName("image") IMAGE,
    @SerialName("video") VIDEO,
    @SerialName("metric") METRIC,
}

@Serializable
data class Record(
    @SerialName("record_id") val recordId: String,
    @SerialName("workspace_id") val workspaceId: String,
    val kind: Kind,
    @SerialName("source_device_id") val sourceDeviceId: String,
    @SerialName("occurred_at") val occurredAt: String,
    @SerialName("source_timezone") val sourceTimezone: String,
    @SerialName("created_at") val createdAt: String,
    val body: String,
    val tags: List<String>,
    @SerialName("local_revision") val localRevision: Long,
    val revision: Long,
    val deleted: Boolean,
    @SerialName("external_source_key") val externalSourceKey: String? = null,
    @SerialName("schema_version") val schemaVersion: Int = 1,
) {
    init {
        require(schemaVersion == 1)
        requireId(recordId)
        requireId(workspaceId)
        require(sourceDeviceId.length in 1..128 && (externalSourceKey?.length ?: 0) <= 256)
        requireUtc(occurredAt)
        requireUtc(createdAt)
        require(sourceTimezone.length in 1..64)
        ZoneId.of(sourceTimezone)
        require(localRevision >= 1 && revision >= 0)
        require(tags.all { it.length <= 128 } && tags.toSet().size == tags.size)
    }
}

@Serializable
data class Asset(
    @SerialName("record_id") val recordId: String,
    val sha256: String,
    val mime: String,
    val bytes: Long,
    @SerialName("original_filename") val originalFilename: String,
    @SerialName("schema_version") val schemaVersion: Int = 1,
) {
    init {
        require(schemaVersion == 1)
        requireId(recordId)
        require(sha256.isSha256() && bytes >= 0)
        require(mime.length in 1..255 && originalFilename.length in 1..255)
    }
}

@Serializable
data class Evidence(
    @SerialName("record_id") val recordId: String,
    @SerialName("local_revision") val localRevision: Long,
    @Required val page: Int? = null,
    @Required @SerialName("start_ms") val startMs: Long? = null,
    @Required @SerialName("end_ms") val endMs: Long? = null,
    val quote: String,
) {
    init {
        requireId(recordId)
        require(localRevision > 0 && (page == null || page > 0))
        require(startMs == null || startMs >= 0)
        require(endMs == null || endMs >= 0)
        require(startMs == null || endMs == null || endMs >= startMs)
    }
}

@Serializable
data class Derivation(
    @SerialName("record_id") val recordId: String,
    @SerialName("input_local_revision") val inputLocalRevision: Long,
    @SerialName("input_sha256") val inputSha256: String,
    @SerialName("task_type") val taskType: String,
    @SerialName("processor_version") val processorVersion: String,
    @SerialName("model_profile") val modelProfile: String,
    val result: String,
    val evidence: List<Evidence>,
    @SerialName("created_at") val createdAt: String,
    @Required val stale: Boolean = false,
    @Required @SerialName("derivation_id") val derivationId: String = newId(),
    @SerialName("schema_version") val schemaVersion: Int = 1,
) {
    init {
        require(schemaVersion == 1)
        requireId(derivationId)
        requireId(recordId)
        require(inputLocalRevision > 0 && inputSha256.isSha256())
        require(taskType.length in 1..64 && processorVersion.length in 1..128 && modelProfile.length in 1..128)
        requireUtc(createdAt)
    }
}

@Serializable
data class Confirmation(
    @SerialName("record_id") val recordId: String,
    @SerialName("derivation_id") val derivationId: String,
    @SerialName("user_text") val userText: String,
    val snapshot: String,
    @SerialName("created_at") val createdAt: String,
    @Required @SerialName("confirmation_id") val confirmationId: String = newId(),
    @SerialName("schema_version") val schemaVersion: Int = 1,
) {
    init {
        require(schemaVersion == 1)
        requireId(confirmationId)
        requireId(recordId)
        requireId(derivationId)
        requireUtc(createdAt)
    }
}

@Serializable
data class Change(
    @Required @SerialName("op_id") val opId: String = newId(),
    @SerialName("record_id") val recordId: String,
    @SerialName("base_revision") val baseRevision: Long,
    @SerialName("previous_op_id") val previousOpId: String?,
    val operation: String,
    val payload: JsonObject,
    @SerialName("schema_version") val schemaVersion: Int = 1,
)
