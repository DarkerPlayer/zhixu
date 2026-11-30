package org.zhixu.app.persistence

import android.content.SharedPreferences
import java.time.Instant
import java.time.ZoneId
import org.zhixu.app.domain.Contract
import org.zhixu.app.domain.Record
import org.zhixu.app.insights.LocalInsight
import org.zhixu.app.insights.WeeklyAccumulator
import org.zhixu.app.insights.passage

/** The versioned index stores only body presence and sub-millisecond time, never historical text. */
internal class WeeklyReviewStore(
    db: LibraryDatabase,
    private val workspace: String,
    private val metadata: SharedPreferences,
) {
    private val records = db.records()

    fun build(now: Instant, zone: ZoneId): LocalInsight {
        val summary = WeeklyAccumulator(now, zone)
        val refs = records.reviewReferences(workspace, now.toEpochMilli())
        val start = summary.start.toEpochMilli()
        val cutoff = summary.memoryCutoff.toEpochMilli()
        val updates = metadata.edit()
        var changed = false
        for (page in refs.asSequence().chunked(16)) {
            if (Thread.currentThread().isInterrupted) throw InterruptedException()
            val required = mutableListOf<ReviewReference>()
            for (ref in page) {
                if (ref.occurredMillis >= start) {
                    required.add(ref)
                    continue
                }
                val at = Instant.ofEpochMilli(ref.occurredMillis)
                summary.addPastDate(at)
                if (ref.occurredMillis > cutoff) continue
                val prefix = "${ref.revision}:"
                val marker = metadata.getString(ref.id, null)
                    ?.takeIf { it.startsWith(prefix) }?.substringAfter(':')?.toIntOrNull()
                if (marker == null || marker !in -1..999999) required.add(ref)
                else if (marker >= 0) summary.addMemory(at.plusNanos(marker.toLong()), ref.id)
            }
            if (required.isEmpty()) continue
            val bodies = records.reviewBodies(required.map { it.versionRow }).associateBy { it.reviewVersion }
            for (ref in required) {
                val record = Contract.decode<Record>(bodies.getValue(ref.versionRow).json)
                val at = Instant.parse(record.occurredAt)
                if (ref.occurredMillis >= start) {
                    summary.addCurrent(at, record)
                } else {
                    val marker = if (record.body.isBlank()) -1 else at.nano % 1_000_000
                    updates.putString(ref.id, "${ref.revision}:$marker")
                    changed = true
                    if (marker >= 0) summary.addMemory(at, ref.id)
                }
            }
        }
        if (changed) updates.apply()
        return summary.finish { id ->
            val ref = refs.first { it.id == id }
            Contract.decode<Record>(records.reviewBodies(listOf(ref.versionRow)).single().json).passage()
        }
    }
}
