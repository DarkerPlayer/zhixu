package org.zhixu.app.insights

import java.time.DayOfWeek
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.temporal.TemporalAdjusters
import java.util.Locale
import org.zhixu.app.domain.Kind
import org.zhixu.app.domain.Record

data class Keyword(val text: String, val count: Int)

data class Passage(val recordId: String, val kind: Kind, val occurredAt: String, val excerpt: String)

data class LocalInsight(
    val weekStart: ZonedDateTime,
    val weekEnd: ZonedDateTime,
    val total: Int,
    val previousTotal: Int,
    val activeDays: Int,
    val streakDays: Int,
    val kinds: Map<Kind, Int>,
    val keywords: List<Keyword>,
    val highlights: List<Passage>,
    val memory: Passage?,
    val prompt: String,
) {
    val delta: Int get() = total - previousTotal
}

private val terms = Regex("[A-Za-z][A-Za-z0-9'-]{2,}|[\\u3400-\\u9fff]{2,6}")
private val stopWords = setOf(
    "and", "are", "for", "from", "into", "review", "that", "the", "this", "with",
    "一个", "今天", "他们", "可以", "已经", "我们", "没有", "自己", "这个", "进行",
)
private val spaces = Regex("[\\s\\p{Z}]+")

internal fun Record.passage(): Passage {
    val text = body.replace(spaces, " ").trim()
    val excerpt = if (text.codePointCount(0, text.length) <= 160) text else {
        text.substring(0, text.offsetByCodePoints(0, 159)).trimEnd() + "…"
    }
    return Passage(recordId, kind, occurredAt, excerpt)
}

/** Shared streaming calculation for an in-memory collection and the Room projections. */
internal class WeeklyAccumulator(val now: Instant, zoneId: ZoneId) {
    // The desktop request carries one client offset for the whole calculation, including DST weeks.
    private val offset = zoneId.rules.getOffset(now)
    private val today = now.atOffset(offset).toLocalDate()
    private val monday = today.with(TemporalAdjusters.previousOrSame(DayOfWeek.MONDAY))
    val start: Instant = monday.atStartOfDay(offset).toInstant()
    val memoryCutoff: Instant = today.minusDays(7).atStartOfDay(offset).toInstant()
    private val previousStart = monday.minusWeeks(1).atStartOfDay(offset).toInstant()
    private val activeDates = mutableSetOf<LocalDate>()
    private val kinds = Kind.entries.associateWith { 0 }.toMutableMap()
    private val counts = mutableMapOf<String, Int>()
    private data class Extract(val instant: Instant, val passage: Passage)
    private val newest = compareByDescending<Extract> { it.instant }.thenByDescending { it.passage.recordId }
    private val highlights = mutableListOf<Extract>()
    private val memories = mutableListOf<Pair<Instant, String>>()
    private var previousTotal = 0

    fun addPastDate(at: Instant) {
        activeDates.add(at.atOffset(offset).toLocalDate())
        if (at >= previousStart) previousTotal++
    }

    fun addMemory(at: Instant, id: String) {
        if (at <= memoryCutoff) memories.add(at to id)
    }

    fun addCurrent(at: Instant, record: Record) {
        if (at > now) return
        activeDates.add(at.atOffset(offset).toLocalDate())
        kinds[record.kind] = kinds.getValue(record.kind) + 1
        for (text in sequenceOf(record.body) + record.tags.asSequence()) {
            for (match in terms.findAll(text)) {
                if (match.range.last - match.range.first >= 32) continue
                val word = match.value.lowercase(Locale.ROOT)
                if (word !in stopWords) counts[word] = (counts[word] ?: 0) + 1
            }
        }
        if (record.body.isNotBlank()) {
            val last = highlights.lastOrNull()
            if (highlights.size < 3 || last == null || at > last.instant ||
                (at == last.instant && record.recordId > last.passage.recordId)) {
                highlights.add(Extract(at, record.passage()))
                highlights.sortWith(newest)
                if (highlights.size > 3) highlights.removeAt(3)
            }
        }
    }

    fun finish(memoryFor: (String) -> Passage): LocalInsight {
        val activeDays = activeDates.count { it >= monday }
        var cursor = if (today in activeDates) today else today.minusDays(1)
        var streak = 0
        while (cursor in activeDates) {
            streak++
            cursor = cursor.minusDays(1)
        }
        val keywords = counts.entries.sortedWith(compareByDescending<Map.Entry<String, Int>> { it.value }.thenBy { it.key })
            .take(8).map { Keyword(it.key, it.value) }
        val memory = if (memories.isEmpty()) null else {
            memories.sortWith(compareBy<Pair<Instant, String>> { it.first }.thenBy { it.second })
            // Python date.toordinal() starts at 0001-01-01. The Unix epoch is day 719163.
            val index = Math.floorMod(today.toEpochDay() + 719163, memories.size.toLong()).toInt()
            memoryFor(memories[index].second)
        }
        val total = kinds.values.sum()
        val prompt = when {
            total == 0 -> "这一周还没有记录。先留下一句话，让回顾从真实的一笔开始。"
            highlights.isEmpty() -> "选一条本周保存的记录，补记一句当时想留下它的原因。"
            kinds[Kind.AUDIO] == 0 -> "试着用一段语音记录此刻，原件会先保存在本机。"
            activeDays < 3 -> "挑一个反复出现的主题，再补一笔当下的判断。"
            keywords.isNotEmpty() -> "从“${keywords.first().text}”开始，回看本周最值得继续的一条线索。"
            else -> "从本周的一段原文开始，写下它为什么仍然重要。"
        }
        return LocalInsight(monday.atStartOfDay(offset), monday.plusWeeks(1).atStartOfDay(offset),
            total, previousTotal, activeDays, streak, kinds.toMap(), keywords, highlights.map { it.passage }, memory, prompt)
    }
}

fun buildLocalInsight(records: List<Record>, now: Instant, zoneId: ZoneId): LocalInsight {
    val summary = WeeklyAccumulator(now, zoneId)
    for (record in records) {
        if (record.deleted) continue
        val at = Instant.parse(record.occurredAt)
        if (at >= summary.start) {
            summary.addCurrent(at, record)
        } else {
            summary.addPastDate(at)
            if (record.body.isNotBlank()) summary.addMemory(at, record.recordId)
        }
    }
    return summary.finish { id -> records.first { it.recordId == id }.passage() }
}
