package org.zhixu.app.persistence

import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.io.InputStream
import java.nio.file.Files
import java.nio.file.StandardCopyOption.ATOMIC_MOVE
import java.nio.file.StandardCopyOption.REPLACE_EXISTING
import java.security.MessageDigest
import org.zhixu.app.domain.Asset

const val DOCUMENT_LIMIT = 25L * 1024 * 1024

data class AttachmentInput(
    val filename: String,
    val mime: String,
    val maximumBytes: Long = DOCUMENT_LIMIT,
    val open: () -> InputStream,
)

class AttachmentTooLarge(maximum: Long) : IOException("Attachment exceeds $maximum bytes")

internal data class StagedAsset(val asset: Asset, val file: File)

class AssetFiles(val root: File) {
    init { Files.createDirectories(root.toPath()) }

    internal fun stage(recordId: String, input: AttachmentInput): StagedAsset {
        require(input.filename.length in 1..255 && input.mime.length in 1..255)
        require(input.maximumBytes in 0..DOCUMENT_LIMIT)
        val staged = File.createTempFile(".attachment-", ".part", root)
        try {
            val copy = input.open().use { stream -> copyAndHash(stream, staged, input.maximumBytes) }
            val asset = Asset(recordId, copy.sha256, input.mime, copy.bytes, input.filename)
            return StagedAsset(asset, staged)
        } catch (failure: Throwable) {
            staged.delete()
            throw failure
        }
    }

    internal fun publish(staged: StagedAsset) {
        val asset = staged.asset
        val destination = File(root, asset.sha256)
        if (!destination.isFile || destination.length() != asset.bytes || sha256(destination) != asset.sha256) {
            atomicMove(staged.file, destination)
        }
    }

    fun resolve(asset: Asset): File {
        val file = File(root, asset.sha256)
        if (!file.isFile || file.length() != asset.bytes) throw IOException("Original is unavailable")
        return file
    }

    fun verify(asset: Asset): File = resolve(asset).also {
        if (sha256(it) != asset.sha256) throw IOException("Original failed SHA-256 verification")
    }
}

internal data class HashedCopy(val bytes: Long, val sha256: String)

internal fun copyAndHash(
    input: InputStream,
    target: File,
    maximum: Long,
    check: () -> Unit = {},
): HashedCopy {
    val digest = MessageDigest.getInstance("SHA-256")
    var copied = 0L
    FileOutputStream(target).use { output ->
        val buffer = ByteArray(DEFAULT_BUFFER_SIZE)
        while (true) {
            check()
            val read = input.read(buffer)
            if (read < 0) break
            if (read > maximum - copied) throw AttachmentTooLarge(maximum)
            output.write(buffer, 0, read)
            digest.update(buffer, 0, read)
            copied += read
        }
        check()
        output.fd.sync()
    }
    return HashedCopy(copied, digest.digest().hex())
}

internal fun atomicMove(source: File, target: File) {
    Files.move(source.toPath(), target.toPath(), ATOMIC_MOVE, REPLACE_EXISTING)
}

internal fun atomicWrite(target: File, write: (File) -> Unit) {
    val staged = File.createTempFile(".pending-", ".part", requireNotNull(target.parentFile))
    try {
        write(staged)
        FileOutputStream(staged, true).use { it.fd.sync() }
        atomicMove(staged, target)
    } finally {
        staged.delete()
    }
}

internal fun sha256(bytes: ByteArray): String = MessageDigest.getInstance("SHA-256").digest(bytes).hex()

internal fun sha256(file: File): String {
    val digest = MessageDigest.getInstance("SHA-256")
    file.inputStream().use { stream ->
        val buffer = ByteArray(DEFAULT_BUFFER_SIZE)
        while (true) {
            val count = stream.read(buffer)
            if (count < 0) break
            digest.update(buffer, 0, count)
        }
    }
    return digest.digest().hex()
}

private fun ByteArray.hex(): String = joinToString("") { "%02x".format(it) }
