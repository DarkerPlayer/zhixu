package org.zhixu.app.processing

import java.time.Clock
import java.time.Duration
import java.time.Instant
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import org.zhixu.app.persistence.JobRow
import org.zhixu.app.persistence.LibraryDatabase
import org.zhixu.app.domain.NotFound
import org.zhixu.app.domain.newId

@Serializable
enum class JobStatus(val wire: String) {
    @SerialName("queued") QUEUED("queued"),
    @SerialName("running") RUNNING("running"),
    @SerialName("succeeded") SUCCEEDED("succeeded"),
    @SerialName("failed") FAILED("failed"),
    @SerialName("cancelled") CANCELLED("cancelled"),
    @SerialName("blocked") BLOCKED("blocked"),
}

@Serializable
data class Job(
    @SerialName("job_id") val jobId: String,
    @SerialName("record_id") val recordId: String,
    @SerialName("input_revision") val inputRevision: Long,
    @SerialName("task_type") val taskType: String,
    @SerialName("profile_digest") val profileDigest: String,
    val status: JobStatus,
    val attempt: Int,
    val fence: Long,
    @SerialName("lease_until") val leaseUntil: String?,
    val error: String?,
    @SerialName("schema_version") val schemaVersion: Int = 1,
)

class ProcessingQueue(
    private val database: LibraryDatabase,
    private val clock: Clock = Clock.systemUTC(),
) {
    private val jobs = database.jobs()

    fun enqueue(recordId: String, inputRevision: Long, taskType: String, profileDigest: String): String =
        database.transaction {
            require(inputRevision >= 1 && taskType.isNotBlank() && profileDigest.isNotBlank())
            if (database.records().version(recordId, inputRevision) == null) throw NotFound(recordId)
            val existing = jobs.matching(recordId, inputRevision, taskType, profileDigest)
            if (existing != null) return@transaction existing.id
            val row = JobRow(
                newId(), recordId, inputRevision, taskType, profileDigest,
                JobStatus.QUEUED.wire, 0, 0, clock.millis(), null, null, null,
            )
            jobs.insert(row)
            row.id
        }

    fun get(id: String): Job = row(id).job()

    fun forRecord(id: String): List<Job> = jobs.forRecord(id).map { it.job() }

    fun claim(now: Instant, lease: Duration): Job? = database.transaction {
        require(!lease.isZero && !lease.isNegative)
        val row = jobs.available(now.epochSecond, now.nano) ?: return@transaction null
        val until = now.plus(lease)
        val claimed = row.copy(
            status = JobStatus.RUNNING.wire, attempt = row.attempt + 1, fence = row.fence + 1,
            leaseSeconds = until.epochSecond, leaseNanos = until.nano, error = null,
        )
        jobs.update(claimed)
        claimed.job()
    }

    fun owns(lease: Job, now: Instant): Boolean = row(lease.jobId).owns(lease, now)

    fun finish(
        lease: Job,
        status: JobStatus,
        now: Instant,
        error: String? = null,
        publish: () -> Unit = {},
    ): Boolean = database.transaction {
        require(status in setOf(JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.BLOCKED, JobStatus.CANCELLED))
        val row = row(lease.jobId)
        if (!row.owns(lease, now)) return@transaction false
        if (status == JobStatus.SUCCEEDED) publish()
        jobs.update(row.copy(status = status.wire, leaseSeconds = null, leaseNanos = null, error = error))
        true
    }

    fun cancel(id: String): Boolean = transition(
        id, setOf(JobStatus.QUEUED, JobStatus.RUNNING, JobStatus.BLOCKED), JobStatus.CANCELLED,
    )

    fun retry(id: String): Boolean = transition(
        id, setOf(JobStatus.FAILED, JobStatus.CANCELLED, JobStatus.BLOCKED), JobStatus.QUEUED,
    )

    private fun transition(id: String, from: Set<JobStatus>, to: JobStatus): Boolean = database.transaction {
        val row = row(id)
        if (from.none { it.wire == row.status }) return@transaction false
        jobs.update(row.copy(status = to.wire, leaseSeconds = null, leaseNanos = null, error = null))
        true
    }

    private fun row(id: String): JobRow = jobs.get(id) ?: throw NotFound(id)

    private fun JobRow.owns(lease: Job, now: Instant): Boolean =
        status == JobStatus.RUNNING.wire && fence == lease.fence && leaseEnd()?.isAfter(now) == true

    private fun JobRow.leaseEnd(): Instant? =
        leaseSeconds?.let { Instant.ofEpochSecond(it, requireNotNull(leaseNanos).toLong()) }

    private fun JobRow.job() = Job(
        id, recordId, inputRevision, taskType, profileDigest,
        JobStatus.entries.first { it.wire == status }, attempt, fence, leaseEnd()?.toString(), error,
    )
}
