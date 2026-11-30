package org.zhixu.app.recording

import java.io.File
import java.io.IOException
import java.io.RandomAccessFile
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.file.Files
import java.time.Clock
import java.time.Instant
import org.zhixu.app.persistence.atomicMove
import org.zhixu.app.persistence.atomicWrite
import org.zhixu.app.domain.newId

const val SAMPLE_RATE = 16_000
private const val FRAME_BYTES = 2
private const val BYTES_PER_SECOND = SAMPLE_RATE * FRAME_BYTES
private const val HEADER_BYTES = 44L
private const val SEGMENT_BYTES = BYTES_PER_SECOND * 300
private const val CHECKPOINT_BYTES = BYTES_PER_SECOND * 5

enum class GapReason { PROCESS_INTERRUPTED, PERMISSION_REVOKED, MICROPHONE_UNAVAILABLE, LOW_SPACE, WRITE_FAILED }

data class RecordingGap(
    val sessionId: String,
    val visibleAt: Instant,
    val reason: GapReason,
    val recordedThrough: Instant? = null,
)
data class RecordingSegment(val sessionId: String, val index: Int, val startedAt: Instant, val file: File) {
    val sourceKey: String get() = "recording:$sessionId:$index"

    val recordedThrough: Instant
        get() = startedAt.plusNanos((file.length() - HEADER_BYTES) * 1_000_000_000L / BYTES_PER_SECOND)
}
data class RecordingRecovery(val segments: List<RecordingSegment>, val gaps: List<RecordingGap>)

sealed interface RecordingState {
    data object Idle : RecordingState
    data object Starting : RecordingState
    data object Stopping : RecordingState
    data class Running(val sessionId: String, val startedAt: Instant) : RecordingState
    data class Interrupted(val gap: RecordingGap) : RecordingState
    data object PermissionRequired : RecordingState
    data object LowSpace : RecordingState
}

interface RecordingController {
    fun start()
    fun stop()
    fun state(): RecordingState
}

class RecordingJournal(private val root: File, private val clock: Clock = Clock.systemUTC()) {
    init { Files.createDirectories(root.toPath()) }

    fun begin(onSeal: (RecordingSegment) -> Unit = {}): RecordingSession {
        val directory = Files.createDirectory(File(root, newId()).toPath()).toFile()
        val started = clock.instant()
        // Publish the start marker before the microphone is allowed to write samples.
        atomicWrite(File(directory, "open")) { it.writeText(started.toString()) }
        return RecordingSession(directory, started, clock, onSeal)
    }

    fun recover(): RecordingRecovery {
        val segments = mutableListOf<RecordingSegment>()
        val gaps = mutableListOf<RecordingGap>()
        for (directory in root.listFiles().orEmpty().filter { it.isDirectory }) {
            val opened = File(directory, "open")
            if (!opened.isFile) continue
            val closed = File(directory, "closed")
            if (!closed.isFile) {
                var damaged = false
                directory.listFiles().orEmpty().filter { it.extension == "partial" }.forEach { partial ->
                    try {
                        salvage(partial)
                    } catch (_: IOException) {
                        damaged = true
                    }
                }
                writeGap(directory, RecordingGap(
                    directory.name, clock.instant(),
                    if (damaged) GapReason.WRITE_FAILED else GapReason.PROCESS_INTERRUPTED,
                    recordedThrough(directory),
                ))
                if (!damaged) atomicWrite(closed) { it.writeText(clock.instant().toString()) }
            }
            File(directory, "gap").takeIf { it.isFile }?.readLines()?.let {
                gaps.add(RecordingGap(
                    directory.name, Instant.parse(it[0]), GapReason.valueOf(it[1]),
                    it.getOrNull(2)?.ifBlank { null }?.let(Instant::parse),
                ))
            }
            segments += directory.listFiles().orEmpty().filter { it.extension == "wav" }.map(::segment)
        }
        return RecordingRecovery(segments.sortedWith(compareBy(RecordingSegment::startedAt, RecordingSegment::index)),
            gaps.sortedBy(RecordingGap::visibleAt))
    }
}

class RecordingSession internal constructor(
    private val directory: File,
    val startedAt: Instant,
    private val clock: Clock,
    private val onSeal: (RecordingSegment) -> Unit,
) {
    val id: String get() = directory.name
    private var index = 0
    private var current = newPartial(startedAt)
    private var bytes = 0
    private var sinceCheckpoint = 0
    private var stopped = false
    val partial: File get() = current

    fun append(pcm: ByteArray, count: Int = pcm.size) {
        check(!stopped)
        require(count in 0..pcm.size && count % FRAME_BYTES == 0)
        var offset = 0
        while (offset < count) {
            val write = minOf(count - offset, SEGMENT_BYTES - bytes, CHECKPOINT_BYTES - sinceCheckpoint)
            if (!current.exists()) atomicWrite(current) { it.writeBytes(waveHeader(0)) }
            RandomAccessFile(current, "rw").use {
                it.seek(HEADER_BYTES + bytes)
                it.write(pcm, offset, write)
            }
            bytes += write
            sinceCheckpoint += write
            offset += write
            if (sinceCheckpoint == CHECKPOINT_BYTES) checkpoint()
            if (bytes == SEGMENT_BYTES) {
                seal()
                index++
                current = newPartial(startedAt.plusSeconds(index * 300L))
            }
        }
    }

    fun checkpoint() {
        check(!stopped)
        if (current.exists()) repair(current)
        sinceCheckpoint = 0
    }

    fun stop(reason: GapReason? = null): RecordingGap? {
        check(!stopped)
        val completed = salvage(current)
        val gap = reason?.let { RecordingGap(id, clock.instant(), it, recordedThrough(directory)) }
        if (gap != null) writeGap(directory, gap)
        atomicWrite(File(directory, "closed")) { it.writeText(clock.instant().toString()) }
        stopped = true
        if (completed != null) onSeal(completed)
        return gap
    }

    private fun seal() {
        val completed = salvage(current)
        bytes = 0
        sinceCheckpoint = 0
        if (completed != null) {
            atomicWrite(File(directory, "progress")) { it.writeText(completed.recordedThrough.toString()) }
            onSeal(completed)
        }
    }

    private fun newPartial(at: Instant): File = File(directory, "$index-${at.toEpochMilli()}.partial")
}

private fun segment(file: File): RecordingSegment {
    val fields = file.nameWithoutExtension.split('-', limit = 2)
    return RecordingSegment(file.parentFile!!.name, fields[0].toInt(), Instant.ofEpochMilli(fields[1].toLong()), file)
}

private fun recordedThrough(directory: File): Instant? {
    val previous = File(directory, "progress").takeIf { it.isFile }?.readText()?.let(Instant::parse)
    val pending = directory.listFiles().orEmpty().filter { it.extension == "wav" }
        .maxOfOrNull { segment(it).recordedThrough }
    return listOfNotNull(previous, pending).maxOrNull()
}

private fun writeGap(directory: File, gap: RecordingGap) {
    val file = File(directory, "gap")
    if (!file.exists()) atomicWrite(file) {
        it.writeText("${gap.visibleAt}\n${gap.reason.name}\n${gap.recordedThrough ?: ""}\n")
    }
}

private fun salvage(partial: File): RecordingSegment? {
    if (!partial.isFile) return null
    if (repair(partial) == 0L) {
        if (!partial.delete()) throw IOException("Could not remove empty checkpoint")
        return null
    }
    val destination = File(partial.parentFile, "${partial.nameWithoutExtension}.wav")
    if (destination.exists()) throw IOException("A sealed segment already exists")
    atomicMove(partial, destination)
    return segment(destination)
}

private fun repair(partial: File): Long = RandomAccessFile(partial, "rw").use { file ->
    val available = file.length() - HEADER_BYTES
    if (available < 0 || available > SEGMENT_BYTES) throw IOException("Invalid PCM segment length")
    val complete = available - available % FRAME_BYTES
    file.setLength(HEADER_BYTES + complete)
    file.seek(0)
    file.write(waveHeader(complete.toInt()))
    file.fd.sync()
    complete
}

private fun waveHeader(samples: Int): ByteArray = ByteBuffer.allocate(HEADER_BYTES.toInt())
    .order(ByteOrder.LITTLE_ENDIAN)
    .put("RIFF".encodeToByteArray()).putInt(36 + samples)
    .put("WAVEfmt ".encodeToByteArray()).putInt(16).putShort(1).putShort(1)
    .putInt(SAMPLE_RATE).putInt(BYTES_PER_SECOND).putShort(FRAME_BYTES.toShort()).putShort(16)
    .put("data".encodeToByteArray()).putInt(samples).array()
