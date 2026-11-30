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

private fun Record.passage(): Passage {
    val text = body.replace(spaces, " ").trim()
    val excerpt = if (text.codePointCount(0, text.length) <= 160) text else {
        text.substring(0, text.offsetByCodePoints(0, 159)).trimEnd() + "…"
    }
    return Passage(recordId, kind, occurredAt, excerpt)
}

private data class Entry(val record: Record, val instant: Instant, val date: LocalDate)

fun buildLocalInsight(records: List<Record>, now: Instant, zoneId: ZoneId): LocalInsight {
    val today = now.atZone(zoneId).toLocalDate()
    val start = today.with(TemporalAdjusters.previousOrSame(DayOfWeek.MONDAY))
    val previousStart = start.minusWeeks(1)
    val newestFirst = compareByDescending<Entry> { it.instant }.thenByDescending { it.record.recordId }
    val eligible = records.asSequence().filterNot { it.deleted }.map {
        val instant = Instant.parse(it.occurredAt)
        Entry(it, instant, instant.atZone(zoneId).toLocalDate())
    }.filter { it.instant <= now }.sortedWith(newestFirst).toList()
    val week = eligible.filter { it.date >= start }
    val counts = week.groupingBy { it.record.kind }.eachCount()
    val kinds = Kind.entries.associateWith { counts[it] ?: 0 }
    val activeDays = week.map { it.date }.toSet().size
    val dates = eligible.mapTo(mutableSetOf()) { it.date }
    var cursor = if (today in dates) today else today.minusDays(1)
    var streak = 0
    while (cursor in dates) {
        streak++
        cursor = cursor.minusDays(1)
    }
    val keywords = week.asSequence().flatMap { entry ->
        (sequenceOf(entry.record.body) + entry.record.tags.asSequence()).flatMap { text ->
            terms.findAll(text).filter { it.range.last - it.range.first < 32 }.map { it.value.lowercase(Locale.ROOT) }
        }
    }.filterNot { it in stopWords }.groupingBy { it }.eachCount().entries
        .sortedWith(compareByDescending<Map.Entry<String, Int>> { it.value }.thenBy { it.key })
        .take(8).map { Keyword(it.key, it.value) }
    val cutoff = today.minusDays(7).atStartOfDay(zoneId).toInstant()
    val memories = eligible.asReversed().filter { it.instant <= cutoff && it.record.body.isNotBlank() }
    // Day 1 in the shared calendar is 0001-01-01. The Unix epoch is day 719163.
    val ordinal = today.toEpochDay() + 719163
    val memory = if (memories.isEmpty()) null else {
        val index = Math.floorMod(ordinal, memories.size.toLong()).toInt()
        memories[index].record.passage()
    }
    val highlights = week.asSequence().map { it.record }.filter { it.body.isNotBlank() }
        .take(3).map { it.passage() }.toList()
    val prompt = when {
        week.isEmpty() -> "这一周还没有记录。先留下一句话，让回顾从真实的一笔开始。"
        highlights.isEmpty() -> "选一条本周保存的记录，补记一句当时想留下它的原因。"
        kinds[Kind.AUDIO] == 0 -> "试着用一段语音记录此刻，原件会先保存在本机。"
        activeDays < 3 -> "挑一个反复出现的主题，再补一笔当下的判断。"
        keywords.isNotEmpty() -> "从“${keywords.first().text}”开始，回看本周最值得继续的一条线索。"
        else -> "从本周的一段原文开始，写下它为什么仍然重要。"
    }
    return LocalInsight(
        weekStart = start.atStartOfDay(zoneId),
        weekEnd = start.plusWeeks(1).atStartOfDay(zoneId),
        total = week.size,
        previousTotal = eligible.count { it.date >= previousStart && it.date < start },
        activeDays = activeDays,
        streakDays = streak,
        kinds = kinds,
        keywords = keywords,
        highlights = highlights,
        memory = memory,
        prompt = prompt,
    )
}
