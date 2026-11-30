package org.zhixu.app.inference

import java.io.File
import org.zhixu.app.domain.Asset

data class AssetRef(val asset: Asset, val file: File)
data class TranscriptSegment(val startMs: Long, val endMs: Long, val text: String) {
    init { require(startMs >= 0 && endMs > startMs && text.isNotBlank()) }
}
data class Transcript(val segments: List<TranscriptSegment>)

fun interface AsrProvider {
    fun transcribe(model: InstalledModel, asset: AssetRef, cancellation: Cancellation): Transcript
}
