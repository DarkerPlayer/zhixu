package org.zhixu.app.persistence

import androidx.room.Dao
import androidx.room.Database
import androidx.room.Entity
import androidx.room.Fts4
import androidx.room.FtsOptions
import androidx.room.Index
import androidx.room.Insert
import androidx.room.PrimaryKey
import androidx.room.Query
import androidx.room.RoomDatabase
import androidx.room.Update

@Entity(
    tableName = "records",
    indices = [Index(value = ["workspaceId", "deviceId", "externalKey"], unique = true)],
)
data class RecordRow(
    @PrimaryKey val id: String,
    val workspaceId: String,
    val deviceId: String,
    val externalKey: String?,
    val occurredMillis: Long,
    val deleted: Boolean,
    val json: String,
)

@Entity(tableName = "record_versions", primaryKeys = ["recordId", "localRevision"])
data class RecordVersionRow(val recordId: String, val localRevision: Long, val json: String)

@Entity(tableName = "assets", primaryKeys = ["recordId", "sha256", "filename"])
data class AssetRow(val recordId: String, val sha256: String, val filename: String, val json: String)

data class ReviewReference(val id: String, val occurredMillis: Long, val revision: Long, val versionRow: Long)
data class ReviewBody(val reviewVersion: Long, val json: String)

data class PreviewFilename(val recordId: String, val filename: String)

@Entity(
    tableName = "derivations",
    indices = [
        Index(value = ["recordId", "inputRevision", "inputHash", "task", "processor", "profile"], unique = true)
    ],
)
data class DerivationRow(
    @PrimaryKey val id: String,
    val recordId: String,
    val inputRevision: Long,
    val inputHash: String,
    val task: String,
    val processor: String,
    val profile: String,
    val json: String,
)

@Entity(tableName = "confirmations", indices = [Index("recordId")])
data class ConfirmationRow(@PrimaryKey val id: String, val recordId: String, val json: String)

@Entity(tableName = "outbox", indices = [Index("recordId"), Index(value = ["opId"], unique = true)])
data class OutboxRow(
    @PrimaryKey(autoGenerate = true) val position: Long = 0,
    val recordId: String,
    val opId: String,
    val json: String,
)

@Fts4(tokenizer = FtsOptions.TOKENIZER_UNICODE61, notIndexed = ["recordId", "evidenceJson"])
@Entity(tableName = "record_keywords")
data class KeywordRow(val recordId: String, val tokens: String, val evidenceJson: String)

@Entity(
    tableName = "jobs",
    indices = [
        Index(value = ["recordId", "inputRevision", "taskType", "profileDigest"], unique = true),
        Index(value = ["status", "leaseSeconds", "leaseNanos"]),
    ],
)
data class JobRow(
    @PrimaryKey val id: String,
    val recordId: String,
    val inputRevision: Long,
    val taskType: String,
    val profileDigest: String,
    val status: String,
    val attempt: Int,
    val fence: Long,
    val createdMillis: Long,
    val leaseSeconds: Long?,
    val leaseNanos: Int?,
    val error: String?,
)

@Dao
interface RecordDao {
    @Query("SELECT * FROM records WHERE id = :id")
    fun get(id: String): RecordRow?

    @Query("SELECT * FROM record_versions WHERE recordId = :id AND localRevision = :revision")
    fun version(id: String, revision: Long): RecordVersionRow?

    @Query("SELECT * FROM records WHERE workspaceId = :workspace AND deviceId = :device AND externalKey = :key")
    fun bySource(workspace: String, device: String, key: String): RecordRow?

    @Query("SELECT * FROM records WHERE workspaceId = :workspace AND deleted = 0 ORDER BY occurredMillis DESC, id LIMIT :limit")
    fun recent(workspace: String, limit: Int): List<RecordRow>

    // Capture immutable version row IDs in a single statement. Each following page can release its read lock.
    @Query("""
        SELECT r.id, r.occurredMillis, v.localRevision AS revision, v.rowid AS versionRow
        FROM records r JOIN record_versions v ON v.recordId = r.id
        WHERE r.workspaceId = :workspace AND r.deleted = 0 AND r.occurredMillis <= :throughMillis
          AND v.localRevision = (SELECT MAX(localRevision) FROM record_versions WHERE recordId = r.id)
    """)
    fun reviewReferences(workspace: String, throughMillis: Long): List<ReviewReference>

    @Query("SELECT rowid AS reviewVersion, json FROM record_versions WHERE rowid IN (:rows)")
    fun reviewBodies(rows: List<Long>): List<ReviewBody>

    @Insert fun insert(value: RecordRow)
    @Update fun update(value: RecordRow)
    @Insert fun insertVersion(value: RecordVersionRow)

    @Query("SELECT * FROM assets WHERE recordId = :id ORDER BY filename, sha256")
    fun assets(id: String): List<AssetRow>

    @Query("""
        SELECT a.recordId, MIN(a.filename) AS filename
        FROM assets AS a JOIN records AS r ON a.recordId = r.id
        WHERE r.workspaceId = :workspace AND r.deleted = 0 AND a.recordId IN (:ids)
        GROUP BY a.recordId
    """)
    fun previewFilenames(workspace: String, ids: List<String>): List<PreviewFilename>

    @Insert fun insertAssets(values: List<AssetRow>)

    @Query("SELECT * FROM derivations WHERE recordId = :id ORDER BY rowid")
    fun derivations(id: String): List<DerivationRow>

    @Query("SELECT * FROM derivations WHERE recordId = :recordId AND id = :id")
    fun derivation(recordId: String, id: String): DerivationRow?

    @Query("""
        SELECT * FROM derivations WHERE recordId = :recordId AND inputRevision = :inputRevision
          AND inputHash = :inputHash AND task = :task AND processor = :processor AND profile = :profile
    """)
    fun matchingDerivation(
        recordId: String,
        inputRevision: Long,
        inputHash: String,
        task: String,
        processor: String,
        profile: String,
    ): DerivationRow?

    @Insert fun insertDerivation(value: DerivationRow)

    @Query("SELECT * FROM confirmations WHERE recordId = :id ORDER BY rowid")
    fun confirmations(id: String): List<ConfirmationRow>

    @Insert fun insertConfirmation(value: ConfirmationRow)
}

@Dao
interface OutboxDao {
    @Insert fun insert(value: OutboxRow)

    @Query("SELECT opId FROM outbox WHERE recordId = :id ORDER BY position DESC LIMIT 1")
    fun lastOperation(id: String): String?

    @Query("SELECT * FROM outbox ORDER BY position")
    fun pending(): List<OutboxRow>
}

@Dao
interface SearchDao {
    @Insert fun insert(row: KeywordRow)

    @Query("DELETE FROM record_keywords WHERE recordId = :id")
    fun clear(id: String)

    @Query("""
        SELECT record_keywords.recordId, record_keywords.tokens, record_keywords.evidenceJson
          FROM record_keywords
          JOIN records ON records.id = record_keywords.recordId
         WHERE record_keywords MATCH :match AND records.workspaceId = :workspace AND records.deleted = 0
         ORDER BY records.occurredMillis DESC, records.id, record_keywords.rowid
         LIMIT :limit OFFSET :offset
    """)
    fun match(workspace: String, match: String, limit: Int, offset: Int): List<KeywordRow>
}

@Dao
interface JobDao {
    @Insert fun insert(row: JobRow)
    @Update fun update(row: JobRow)

    @Query("SELECT * FROM jobs WHERE recordId = :id ORDER BY createdMillis, rowid")
    fun forRecord(id: String): List<JobRow>

    @Query("SELECT * FROM jobs WHERE id = :id")
    fun get(id: String): JobRow?

    @Query("""
        SELECT * FROM jobs WHERE recordId = :recordId AND inputRevision = :revision
          AND taskType = :task AND profileDigest = :profile
    """)
    fun matching(recordId: String, revision: Long, task: String, profile: String): JobRow?

    @Query("""
        SELECT * FROM jobs
         WHERE status = 'queued' OR (status = 'running' AND
               (leaseSeconds < :seconds OR (leaseSeconds = :seconds AND leaseNanos <= :nanos)))
         ORDER BY createdMillis, rowid LIMIT 1
    """)
    fun available(seconds: Long, nanos: Int): JobRow?
}

@Database(
    entities = [
        RecordRow::class, RecordVersionRow::class, AssetRow::class, DerivationRow::class,
        ConfirmationRow::class, OutboxRow::class, KeywordRow::class, JobRow::class,
    ],
    version = 1,
    exportSchema = true,
)
abstract class LibraryDatabase : RoomDatabase() {
    abstract fun records(): RecordDao
    abstract fun outbox(): OutboxDao
    abstract fun search(): SearchDao
    abstract fun jobs(): JobDao

    internal fun <T> transaction(work: () -> T): T = runInTransaction(java.util.concurrent.Callable(work))
}
