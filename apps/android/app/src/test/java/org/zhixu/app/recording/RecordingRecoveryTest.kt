package org.zhixu.app.recording

import java.io.RandomAccessFile
import java.time.Clock
import java.time.Instant
import java.time.ZoneOffset
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class RecordingRecoveryTest {
    @get:Rule val folder = TemporaryFolder()
    private val clock = Clock.fixed(Instant.parse("2026-11-30T00:00:00Z"), ZoneOffset.UTC)

    @Test fun interruptedStreamRepairsOnlyCompleteFramesAndReportsGap() {
        val journal = RecordingJournal(folder.root, clock)
        val abandoned = journal.begin()
        abandoned.append(byteArrayOf(1, 2, 3, 4))
        abandoned.checkpoint()
        RandomAccessFile(abandoned.partial, "rw").use {
            it.seek(it.length())
            it.write(byteArrayOf(5, 6, 7))
        }
        val recovered = RecordingJournal(folder.root, clock).recover()
        assertEquals(1, recovered.gaps.size)
        val wave = recovered.segments.single().file.readBytes()
        assertEquals("RIFF", wave.copyOfRange(0, 4).decodeToString())
        assertArrayEquals(byteArrayOf(1, 2, 3, 4, 5, 6), wave.copyOfRange(44, wave.size))
        assertEquals(6, wave[40].toInt())
        assertArrayEquals(wave, RecordingJournal(folder.root, clock).recover().segments.single().file.readBytes())
    }

    @Test fun brokenPartialDoesNotPreventRecoveryOfOtherPlayableSessions() {
        val journal = RecordingJournal(folder.root, clock)
        val good = journal.begin()
        good.append(byteArrayOf(1, 2))
        good.stop()
        val bad = journal.begin()
        bad.append(byteArrayOf(1, 2))
        bad.partial.writeBytes(byteArrayOf(1, 2, 3))

        val recovered = RecordingJournal(folder.root, clock).recover()
        assertEquals(good.id, recovered.segments.single().sessionId)
        assertEquals(bad.id, recovered.gaps.single().sessionId)
        assertArrayEquals(byteArrayOf(1, 2, 3), bad.partial.readBytes())
    }

    @Test fun rotatesAtFiveMinutesWithoutLosingTheNextFrame() {
        val sealed = mutableListOf<RecordingSegment>()
        val session = RecordingJournal(folder.root, clock).begin(sealed::add)
        session.append(ByteArray(9_600_000) { 42 })
        session.append(byteArrayOf(1, 2))
        session.stop()

        assertEquals(listOf(0, 1), sealed.map { it.index })
        assertEquals(listOf(9_600_044L, 46L), sealed.map { it.file.length() })
        assertArrayEquals(byteArrayOf(1, 2), sealed.last().file.readBytes().drop(44).toByteArray())
    }

    @Test fun cleanStopDoesNotInventInterruption() {
        val journal = RecordingJournal(folder.root, clock)
        val session = journal.begin()
        session.append(byteArrayOf(1, 2))
        session.stop()
        val recovered = journal.recover()
        assertTrue(recovered.gaps.isEmpty())
        assertEquals(1, recovered.segments.size)
    }
}
