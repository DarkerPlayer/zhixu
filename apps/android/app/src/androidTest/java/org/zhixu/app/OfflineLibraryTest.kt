package org.zhixu.app

import androidx.room.Room
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.util.UUID
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.zhixu.app.domain.Kind
import org.zhixu.app.persistence.AssetFiles
import org.zhixu.app.persistence.AttachmentInput
import org.zhixu.app.persistence.CaptureInput
import org.zhixu.app.persistence.LibraryDatabase
import org.zhixu.app.persistence.OfflineRepository
import org.zhixu.app.persistence.ProcessingRequest
import org.zhixu.app.processing.JobStatus
import org.zhixu.app.processing.ProcessingQueue

@RunWith(AndroidJUnit4::class)
class OfflineLibraryTest {
    @Test fun nativeRoomPersistsOriginalSearchIndexAndJobAcrossRestart() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val directory = File(context.cacheDir, "synthetic-${UUID.randomUUID()}").apply { mkdirs() }
        val workspace = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        val assets = AssetFiles(File(directory, "originals"))
        fun <T> withDatabase(work: (LibraryDatabase) -> T): T {
            val db = Room.databaseBuilder(context, LibraryDatabase::class.java, File(directory, "library.db").absolutePath).build()
            return try {
                work(db)
            } finally {
                db.close()
            }
        }

        try {
            val id = withDatabase { db ->
                OfflineRepository(db, assets, workspace, "instrumentation").save(CaptureInput(
                    Kind.AUDIO, "中文合成录音",
                    attachments = listOf(AttachmentInput("synthetic.wav", "audio/wav") { "abc".byteInputStream() }),
                    processing = listOf(ProcessingRequest("transcript")),
                ))
            }
            withDatabase { db ->
                val library = OfflineRepository(db, assets, workspace, "instrumentation")
                assertEquals(id, library.search("中文 录音", 5).single().evidence.recordId)
                assertEquals("abc", assets.verify(library.get(id).assets.single()).readText())
                assertEquals(JobStatus.QUEUED, ProcessingQueue(db).forRecord(id).single().status)
            }
        } finally {
            directory.deleteRecursively()
        }
    }
}
