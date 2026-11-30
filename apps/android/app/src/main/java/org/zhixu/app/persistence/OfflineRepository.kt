package org.zhixu.app.persistence

import java.io.File
import java.time.Clock
import java.time.Instant
import java.time.ZoneId
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.jsonObject
import org.zhixu.app.domain.Asset
import org.zhixu.app.domain.Change
import org.zhixu.app.domain.Confirmation
import org.zhixu.app.domain.Conflict
import org.zhixu.app.domain.Contract
import org.zhixu.app.domain.Derivation
import org.zhixu.app.domain.Evidence
import org.zhixu.app.domain.Kind
import org.zhixu.app.domain.NotFound
import org.zhixu.app.domain.Record
import org.zhixu.app.domain.newId
import org.zhixu.app.processing.ProcessingQueue
import org.zhixu.app.search.Keywords

data class ProcessingRequest(val taskType: String, val profileDigest: String = "local-default")

data class CaptureInput(
    val kind: Kind,
    val body: String = "",
    val attachments: List<AttachmentInput> = emptyList(),
    val tags: List<String> = emptyList(),
    val externalSourceKey: String? = null,
    val occurredAt: Instant? = null,
    val sourceTimezone: ZoneId = ZoneId.systemDefault(),
    val processing: List<ProcessingRequest> = emptyList(),
)

@Serializable
data class RecordDetail(
    val record: Record,
    val assets: List<Asset>,
    val derivations: List<Derivation>,
    val confirmations: List<Confirmation>,
)

data class EvidenceHit(val evidence: Evidence, val derivationId: String? = null)

interface CaptureRepository {
    fun save(input: CaptureInput): String
    fun get(id: String): RecordDetail
    fun search(query: String, limit: Int): List<EvidenceHit>
    fun export(ids: List<String>, file: File)
}

interface RecordStore {
    fun create(record: Record): Record
    fun update(recordId: String, expectedRevision: Long, body: String, tags: List<String>): Record
    fun confirm(recordId: String, derivationId: String, userText: String): Confirmation
    fun addDerivation(value: Derivation): Derivation
}

class OfflineRepository(
    private val database: LibraryDatabase,
    private val assetFiles: AssetFiles,
    private val workspaceId: String,
    private val deviceId: String,
    private val clock: Clock = Clock.systemUTC(),
) : CaptureRepository, RecordStore {
    private val records = database.records()

    override fun save(input: CaptureInput): String {
        val timestamp = clock.instant()
        val record = Record(
            recordId = newId(), workspaceId = workspaceId, kind = input.kind,
            sourceDeviceId = deviceId, externalSourceKey = input.externalSourceKey,
            occurredAt = (input.occurredAt ?: timestamp).toString(),
            sourceTimezone = input.sourceTimezone.id, createdAt = timestamp.toString(),
            body = input.body, tags = input.tags, localRevision = 1, revision = 0, deleted = false,
        )
        val staged = mutableListOf<StagedAsset>()
        try {
            input.attachments.forEach { staged.add(assetFiles.stage(record.recordId, it)) }
            val assets = staged.map { it.asset }.distinctBy { it.sha256 to it.originalFilename }
            return database.transaction {
                val existing = bySource(record)
                if (existing != null) requireMatchingSource(existing, record, assets)
                staged.distinctBy { it.asset.sha256 }.forEach(assetFiles::publish)
                if (existing != null) return@transaction existing.recordId
                insert(record, assets)
                val queue = ProcessingQueue(database, clock)
                input.processing.forEach { queue.enqueue(record.recordId, 1, it.taskType, it.profileDigest) }
                record.recordId
            }
        } finally {
            staged.forEach { it.file.delete() }
        }
    }

    override fun create(record: Record): Record = database.transaction {
        require(record.workspaceId == workspaceId && record.localRevision == 1L && record.revision == 0L)
        bySource(record)?.let { existing ->
            requireMatchingSource(existing, record, emptyList())
            return@transaction existing
        }
        val existing = records.get(record.recordId)?.let(::decode)
        if (existing != null) {
            if (existing != record) throw Conflict(existing.localRevision)
            return@transaction existing
        }
        insert(record, emptyList())
        record
    }

    override fun update(recordId: String, expectedRevision: Long, body: String, tags: List<String>): Record =
        database.transaction {
            val current = current(recordId)
            if (current.localRevision != expectedRevision || current.deleted) throw Conflict(current.localRevision)
            val updated = current.copy(body = body, tags = tags, localRevision = current.localRevision + 1)
            records.update(updated.row())
            records.insertVersion(updated.versionRow())
            database.search().clear(recordId)
            indexOriginal(updated)
            outbox(updated, "update", Contract.encode(updated))
            updated
        }

    fun getVersion(id: String, revision: Long): Record {
        current(id)
        val row = records.version(id, revision) ?: throw NotFound(id)
        return Contract.decode(row.json)
    }

    override fun get(id: String): RecordDetail = database.transaction {
        val record = current(id)
        RecordDetail(
            record, records.assets(id).map { Contract.decode(it.json) },
            records.derivations(id).map { derivationFor(it, record) },
            records.confirmations(id).map { Contract.decode(it.json) },
        )
    }

    fun recent(limit: Int = 50): List<Record> {
        require(limit in 1..500)
        return records.recent(workspaceId, limit).map(::decode)
    }

    internal fun previewFilenamesFor(rows: List<Record>): Map<String, String> {
        val ids = rows.filter { it.body.isBlank() }.map { it.recordId }
        if (ids.isEmpty()) return emptyMap()
        return records.previewFilenames(workspaceId, ids).associate { it.recordId to it.filename }
    }

    /** The current workspace's non-deleted records, without the recent-list display limit. */
    fun recordsForReview(): List<Record> = records.recent(workspaceId, Int.MAX_VALUE).map(::decode)

    override fun confirm(recordId: String, derivationId: String, userText: String): Confirmation =
        database.transaction {
            val record = current(recordId)
            if (record.deleted) throw NotFound(recordId)
            val derivation = records.derivation(recordId, derivationId) ?: throw NotFound(derivationId)
            val value = Confirmation(recordId, derivationId, userText, derivationFor(derivation, record).result, clock.instant().toString())
            val json = Contract.encode(value)
            records.insertConfirmation(ConfirmationRow(value.confirmationId, recordId, json))
            outbox(record, "confirm", json)
            value
        }

    override fun addDerivation(value: Derivation): Derivation = database.transaction {
        val record = current(value.recordId)
        getVersion(value.recordId, value.inputLocalRevision)
        val existing = records.matchingDerivation(
            value.recordId, value.inputLocalRevision, value.inputSha256,
            value.taskType, value.processorVersion, value.modelProfile,
        )
        if (existing != null) return@transaction derivationFor(existing, record)
        val candidate = value.copy(stale = value.stale || record.deleted || record.localRevision != value.inputLocalRevision)
        val json = Contract.encode(candidate)
        records.insertDerivation(DerivationRow(
            candidate.derivationId, candidate.recordId, candidate.inputLocalRevision, candidate.inputSha256,
            candidate.taskType, candidate.processorVersion, candidate.modelProfile, json,
        ))
        if (!candidate.stale) indexDerivation(candidate)
        outbox(record, "derive", json)
        candidate
    }

    override fun search(query: String, limit: Int): List<EvidenceHit> {
        require(limit in 1..100)
        val keywords = Keywords.query(query.take(256)) ?: return emptyList()
        return database.transaction {
            val hits = mutableListOf<EvidenceHit>()
            val evidenceKeys = mutableSetOf<Pair<Evidence, String?>>()
            var offset = 0
            while (hits.size < limit) {
                val rows = database.search().match(workspaceId, keywords.match, 64, offset)
                for (row in rows) {
                    val indexed = Contract.json.decodeFromString<IndexedEvidence>(row.evidenceJson)
                    if (keywords.matches(indexed.matchText) && evidenceKeys.add(indexed.evidence to indexed.derivationId)) {
                        hits.add(EvidenceHit(indexed.evidence, indexed.derivationId))
                        if (hits.size == limit) break
                    }
                }
                if (rows.size < 64) break
                offset += rows.size
            }
            hits
        }
    }

    override fun export(ids: List<String>, file: File) {
        val details = database.transaction { ids.distinct().map(::get) }
        atomicWrite(file.absoluteFile) { staged ->
            ZipOutputStream(staged.outputStream().buffered()).use { zip ->
                zip.putNextEntry(ZipEntry("manifest.json"))
                zip.write(Contract.encode(LibraryExport(records = details)).encodeToByteArray())
                zip.closeEntry()
                details.flatMap { it.assets }.distinctBy { it.sha256 }.forEach { asset ->
                    zip.putNextEntry(ZipEntry("assets/${asset.sha256}"))
                    assetFiles.verify(asset).inputStream().use { it.copyTo(zip) }
                    zip.closeEntry()
                }
            }
        }
    }

    private fun bySource(record: Record): Record? = record.externalSourceKey?.let {
        records.bySource(workspaceId, record.sourceDeviceId, it)?.let(::decode)
    }

    private fun requireMatchingSource(existing: Record, incoming: Record, incomingAssets: List<Asset>) {
        val original = Contract.decode<Record>(checkNotNull(records.version(existing.recordId, 1)).json)
        if (original.kind != incoming.kind || original.body != incoming.body ||
            original.tags != incoming.tags || original.deleted != incoming.deleted) {
            throw Conflict(existing.localRevision)
        }
        val originalAssets = records.assets(existing.recordId).map { Contract.decode<Asset>(it.json) }.toSet()
        val suppliedAssets = incomingAssets.map { it.copy(recordId = existing.recordId) }.toSet()
        if (originalAssets != suppliedAssets) throw Conflict(existing.localRevision)
    }

    private fun current(id: String): Record =
        records.get(id)?.takeIf { it.workspaceId == workspaceId }?.let(::decode) ?: throw NotFound(id)

    private fun decode(row: RecordRow): Record = Contract.decode(row.json)

    private fun insert(record: Record, assets: List<Asset>) {
        records.insert(record.row())
        records.insertVersion(record.versionRow())
        records.insertAssets(assets.map { AssetRow(it.recordId, it.sha256, it.originalFilename, Contract.encode(it)) })
        indexOriginal(record)
        val payload = Contract.json.encodeToString(CreatePayload(record, assets))
        outbox(record, "create", payload)
    }

    private fun indexOriginal(record: Record) {
        if (record.deleted) return
        val text = (listOf(record.body) + record.tags).joinToString(" ")
        index(text, Evidence(record.recordId, record.localRevision, quote = record.body))
    }

    private fun indexDerivation(candidate: Derivation) {
        if (candidate.taskType == "transcript") {
            candidate.evidence.forEach { index(it.quote, it, candidate.derivationId) }
        } else {
            index(candidate.result, Evidence(
                candidate.recordId, candidate.inputLocalRevision, quote = candidate.result,
            ), candidate.derivationId)
        }
    }

    private fun index(text: String, evidence: Evidence, derivationId: String? = null) {
        val tokens = Keywords.index(text)
        if (tokens.isNotBlank()) {
            val json = Contract.json.encodeToString(IndexedEvidence(text, evidence, derivationId))
            database.search().insert(KeywordRow(evidence.recordId, tokens, json))
        }
    }

    private fun outbox(record: Record, operation: String, payload: String) {
        val change = Change(
            recordId = record.recordId, baseRevision = record.revision,
            previousOpId = database.outbox().lastOperation(record.recordId),
            operation = operation, payload = Contract.json.parseToJsonElement(payload).jsonObject,
        )
        database.outbox().insert(OutboxRow(recordId = record.recordId, opId = change.opId, json = Contract.encode(change)))
    }

    private fun Record.row() =
        RecordRow(recordId, workspaceId, sourceDeviceId, externalSourceKey, Instant.parse(occurredAt).toEpochMilli(), deleted, Contract.encode(this))

    private fun Record.versionRow() = RecordVersionRow(recordId, localRevision, Contract.encode(this))

    private fun derivationFor(row: DerivationRow, record: Record): Derivation =
        Contract.decode<Derivation>(row.json).let {
            it.copy(stale = it.stale || record.deleted || record.localRevision != it.inputLocalRevision)
        }
}

@Serializable
private data class IndexedEvidence(val matchText: String, val evidence: Evidence, val derivationId: String?)

@Serializable
private data class CreatePayload(val record: Record, val assets: List<Asset>)

@Serializable
private data class LibraryExport(val schema_version: Int = 1, val records: List<RecordDetail>)
