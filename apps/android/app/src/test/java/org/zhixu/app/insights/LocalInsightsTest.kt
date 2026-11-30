package org.zhixu.app.insights

import java.time.Instant
import java.time.ZoneId
import java.util.UUID
import org.junit.Assert.*
import org.junit.Test
import org.zhixu.app.domain.Kind
import org.zhixu.app.domain.Record

class LocalInsightsTest {
    private val now = Instant.parse("2026-11-30T10:00:00Z") // Monday, 18:00 in Shanghai
    private val zone = ZoneId.of("Asia/Shanghai")

    private fun record(id: Int, at: String, text: String = "", kind: Kind = Kind.NOTE, deleted: Boolean = false) =
        Record(UUID(0, id.toLong()).toString(), UUID(0, 1).toString(), kind, "fixture", at, "UTC",
            at, text, emptyList(), 1, 0, deleted)

    @Test fun emptyWeekHasSixCountsAndAnActionablePrompt() {
        val result = buildLocalInsight(emptyList(), now, zone)
        assertEquals(0, result.total)
        assertEquals(0, result.activeDays)
        assertEquals(0, result.streakDays)
        assertEquals(Kind.entries.associateWith { 0 }, result.kinds)
        assertTrue(result.prompt.isNotBlank())
        assertTrue(result.highlights.isEmpty())
        assertNull(result.memory)
    }

    @Test fun localMondaySeparatesWeeksAndFutureOrDeletedRecordsNeverCount() {
        val rows = listOf(
            record(1, "2026-11-28T05:00:00Z"), record(2, "2026-11-29T15:59:59Z"),
            record(3, "2026-11-29T16:00:00Z", kind = Kind.AUDIO),
            record(4, "2026-11-30T09:59:00Z", "河边"), record(5, "2026-11-30T10:00:01Z"),
            record(6, "2026-11-30T04:00:00Z", deleted = true)
        )
        val result = buildLocalInsight(rows, now, zone)
        assertEquals(2, result.total)
        assertEquals(2, result.previousTotal)
        assertEquals(0, result.delta)
        assertEquals(1, result.activeDays)
        assertEquals(3, result.streakDays)
        assertEquals(1, result.kinds[Kind.AUDIO])
        assertEquals(1, result.kinds[Kind.NOTE])
        assertEquals(0, result.kinds[Kind.METRIC])
        assertEquals(listOf(rows[3].recordId), result.highlights.map { it.recordId })
        assertNull(result.memory)
    }

    @Test fun newYorkFallBackUsesTheCurrentOffsetForTheEntireWeek() {
        val old = record(1, "2026-10-25T04:30:00Z", "上周原文")
        val sunday = record(2, "2026-10-26T04:30:00Z", "周日")
        val insight = buildLocalInsight(listOf(old, sunday), Instant.parse("2026-11-01T12:00:00Z"), ZoneId.of("America/New_York"))
        assertEquals(Instant.parse("2026-10-26T05:00:00Z"), insight.weekStart.toInstant())
        assertEquals(0, insight.total)
        assertEquals(2, insight.previousTotal)
        assertEquals(old.recordId, insight.memory?.recordId)
    }

    @Test fun mondayContinuesSundayStreak() {
        val rows = listOf(record(1, "2026-11-29T05:00:00Z"), record(2, "2026-11-30T05:00:00Z"))
        val result = buildLocalInsight(rows, now, zone)
        assertEquals(2, result.streakDays)
        assertEquals(1, result.activeDays)
    }

    @Test fun weeklyKeywordsCountRealTextAndExcerptsKeepUnicodeIntact() {
        val text = "晨读 River river 晨读 " + "🌱".repeat(170)
        val result = buildLocalInsight(listOf(record(1, "2026-11-30T08:00:00Z", text)), now, zone)
        val counts = result.keywords.associate { it.text to it.count }
        assertEquals(2, counts["晨读"])
        assertEquals(2, counts["river"])
        val excerpt = result.highlights.single().excerpt
        assertEquals(160, excerpt.codePointCount(0, excerpt.length))
        assertTrue(excerpt.endsWith("…"))
        assertTrue(text.startsWith(excerpt.dropLast(1)))
    }

    @Test fun termsAndTagCountsAgreeWithTheDesktopRules() {
        val row = record(1, "2026-11-30T08:00:00Z", "今天 Review Offline-first v2x " + "x".repeat(40)).copy(tags = listOf("offline-first"))
        val words = buildLocalInsight(listOf(row), now, zone).keywords
        assertEquals(listOf(Keyword("offline-first", 2), Keyword("v2x", 1)), words)
    }

    @Test fun aRecordReachingSevenDaysThisAfternoonWaitsUntilTomorrow() {
        val row = record(1, "2026-11-23T07:00:00Z", "七日前的下午")
        assertNull(buildLocalInsight(listOf(row), now, zone).memory)
        assertEquals(row.recordId, buildLocalInsight(listOf(row), now.plusSeconds(86400), zone).memory?.recordId)
    }

    @Test fun attachmentWeekNeverRefersToNonexistentPassages() {
        val rows = listOf("2026-11-30", "2026-12-01", "2026-12-02").mapIndexed { i, date ->
            record(i, date + "T07:00:00Z", kind = Kind.AUDIO)
        }
        val result = buildLocalInsight(rows, Instant.parse("2026-12-02T11:00:00Z"), zone)
        assertTrue(result.highlights.isEmpty())
        assertTrue(result.prompt.contains("原件") || result.prompt.contains("补记"))
    }

    @Test fun oldMemoryUsesLocalDateAndIsIndependentOfInputOrder() {
        val old = listOf(record(1, "2026-11-21T02:00:00Z", "旧页"), record(2, "2026-11-12T05:00:00Z", "灯"))
        val rows = old + record(3, "2026-11-28T05:00:00Z", "本周之前")
        val morning = buildLocalInsight(rows, now, zone)
        val evening = buildLocalInsight(rows.reversed(), now.plusSeconds(3600), zone)
        assertEquals(morning.memory, evening.memory)
        assertTrue(old.any { it.recordId == morning.memory?.recordId })
        assertEquals(0, morning.total)
    }
}
