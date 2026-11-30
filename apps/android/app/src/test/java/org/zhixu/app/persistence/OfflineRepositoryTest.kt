package org.zhixu.app.persistence

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import java.time.ZoneOffset
import java.io.ByteArrayInputStream
import java.io.File
import java.nio.file.Files
import java.time.Instant
import java.util.zip.ZipInputStream
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.zhixu.app.domain.*

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class OfflineRepositoryTest {
    @get:Rule val folder = TemporaryFolder()

    @Test fun reviewReadsPastTheRecentListLimit() {
        TestLibrary(folder.root).open().use { library ->
            repeat(51) { library.repository.save(CaptureInput(Kind.NOTE, "合成资料 $it")) }
            assertEquals(50, library.repository.recent().size)
            val prefs = ApplicationProvider.getApplicationContext<Context>().getSharedPreferences("full-week", 0)
            val store = WeeklyReviewStore(library.database, "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", prefs)
            assertEquals(51, store.build(Instant.parse("2026-11-30T10:00:00Z"), ZoneOffset.UTC).total)
        }
    }

    @Test fun warmReviewReadsOnlyThisWeekAndOneSelectedHistoricalBody() {
        val reads = mutableListOf<Int>()
        val local = TestLibrary(folder.root) { sql, args ->
            if ("reviewVersion" in sql) reads.add(args)
        }
        val prefs = ApplicationProvider.getApplicationContext<Context>().getSharedPreferences("review-test", 0)
        val now = Instant.parse("2026-11-30T10:00:00Z")
        lateinit var memoryId: String
        local.open().use { library ->
            repeat(61) {
                library.repository.save(CaptureInput(Kind.NOTE, "旧资料 $it", occurredAt = now.minusSeconds((10L + it) * 86400)))
            }
            library.repository.save(CaptureInput(Kind.NOTE, "本周正文"))
            val store = WeeklyReviewStore(library.database, "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", prefs)
            val insight = store.build(now, ZoneOffset.UTC)
            assertEquals(1, insight.total)
            memoryId = requireNotNull(insight.memory).recordId
            assertTrue(reads.isNotEmpty())
            assertTrue(reads.all { it in 1..16 })
        }
        local.open().use { library ->
            reads.clear()
            val store = WeeklyReviewStore(library.database, "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", prefs)
            assertEquals(memoryId, store.build(now, ZoneOffset.UTC).memory?.recordId)
            assertEquals(2, reads.sum())
            library.repository.update(memoryId, 1, "", emptyList())
            reads.clear()
            assertNotEquals(memoryId, store.build(now, ZoneOffset.UTC).memory?.recordId)
            assertEquals(3, reads.sum())
        }
    }

    @Test fun noteAndHashAddressedAttachmentSurviveReopenAndDuplicateImport() {
        val paths = TestLibrary(folder.root)
        val input = CaptureInput(
            Kind.DOCUMENT, body = "今天记录中文合同", externalSourceKey = "synthetic-1",
            attachments = listOf(AttachmentInput("fixture.txt", "text/plain") { "abc".byteInputStream() })
        )
        val id = paths.open().use { it.repository.save(input) }
        paths.open().use { library ->
            assertEquals(id, library.repository.save(input))
            val detail = library.repository.get(id)
            assertEquals("今天记录中文合同", detail.record.body)
            assertEquals("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", detail.assets.single().sha256)
            assertEquals(id, library.repository.search("中文 合同", 10).single().evidence.recordId)
            assertTrue(library.repository.search("同合", 10).isEmpty())
            assertEquals("abc", library.assets.resolve(detail.assets.single()).readText())
            assertEquals(1, library.database.outbox().pending().size)
            val zip = File(folder.root, "package.zip")
            library.repository.export(listOf(id), zip)
            val entries = ZipInputStream(zip.inputStream()).use { input ->
                generateSequence { input.nextEntry }.associate { entry -> entry.name to input.readBytes() }
            }
            assertEquals("abc", entries.getValue("assets/${detail.assets.single().sha256}").decodeToString())
        }
    }

    @Test fun sameSourceKeyWithDifferentBodyConflictsAndKeepsOriginal() {
        TestLibrary(folder.root).open().use { library ->
            val input = CaptureInput(Kind.NOTE, "合成原文", externalSourceKey = "synthetic-1")
            val id = library.repository.save(input)

            assertThrows(Conflict::class.java) { library.repository.save(input.copy(body = "不同正文")) }

            assertEquals("合成原文", library.repository.get(id).record.body)
            assertEquals(listOf(id), library.repository.recent().map { it.recordId })
            assertEquals(1, library.database.outbox().pending().size)
        }
    }

    @Test fun sameSourceKeyWithDifferentAttachmentConflictsAndKeepsOriginalBytes() {
        TestLibrary(folder.root).open().use { library ->
            fun attachment(text: String) = AttachmentInput("fixture.txt", "text/plain") { text.byteInputStream() }
            val input = CaptureInput(
                Kind.DOCUMENT, "合成原文", listOf(attachment("abc")), externalSourceKey = "synthetic-1",
            )
            val id = library.repository.save(input)

            assertThrows(Conflict::class.java) {
                library.repository.save(input.copy(attachments = listOf(attachment("xyz"))))
            }

            val original = library.repository.get(id).assets.single()
            assertEquals("abc", library.assets.verify(original).readText())
            assertEquals(listOf(original.sha256), library.assets.root.list().orEmpty().toList())
            assertEquals(1, library.database.outbox().pending().size)
        }
    }

    @Test fun replayUsesSourceVersionAndKeepsLocalEdit() {
        TestLibrary(folder.root).open().use { library ->
            val input = CaptureInput(Kind.NOTE, "导入的原文", externalSourceKey = "synthetic-1")
            val id = library.repository.save(input)
            library.repository.update(id, 1, "用户修订", emptyList())

            assertEquals(id, library.repository.save(input))
            assertEquals("用户修订", library.repository.get(id).record.body)
            assertEquals(2, library.database.outbox().pending().size)
        }
    }

    @Test fun contractCreateRejectsChangedContentUnderSameSourceKey() {
        TestLibrary(folder.root).open().use { library ->
            val value = Contract.decode<Record>(requireNotNull(
                javaClass.classLoader?.getResource("record.note.json"),
            ).readText())
            library.repository.create(value)

            assertEquals(value, library.repository.create(value.copy(recordId = "44444444-4444-4444-8444-444444444444")))
            assertThrows(Conflict::class.java) { library.repository.create(value.copy(body = "不同内容")) }
            assertEquals(value, library.repository.get(value.recordId).record)
        }
    }

    @Test fun failedAttachmentDoesNotCommitARecordOrOutbox() {
        TestLibrary(folder.root).open().use { library ->
            assertThrows(AttachmentTooLarge::class.java) {
                library.repository.save(CaptureInput(
                    Kind.DOCUMENT,
                    attachments = listOf(AttachmentInput("fixture.txt", "text/plain", 2) { ByteArrayInputStream(byteArrayOf(1, 2, 3)) })
                ))
            }
            assertTrue(library.repository.recent().isEmpty())
            assertTrue(library.database.outbox().pending().isEmpty())
            assertTrue(Files.list(library.assets.root.toPath()).use { it.count() } == 0L)
        }
    }

    @Test fun laterDerivationAndStaleEditCannotChangeConfirmation() {
        TestLibrary(folder.root).open().use { library ->
            val repository = library.repository
            val id = repository.save(CaptureInput(Kind.NOTE, "我确认过的原文"))
            val first = repository.addDerivation(candidate(id, "第一次候选"))
            val confirmation = repository.confirm(id, first.derivationId, "确认第一版")
            repository.update(id, 1, "新的手工正文", emptyList())
            assertThrows(Conflict::class.java) { repository.update(id, 1, "冲突", emptyList()) }
            val late = repository.addDerivation(candidate(id, "迟到的候选", profile = "later"))
            assertTrue(late.stale)
            assertEquals("第一次候选", repository.get(id).confirmations.single().snapshot)
            assertEquals(confirmation, repository.get(id).confirmations.single())
            assertTrue(repository.search("迟到", 5).isEmpty())
        }
    }

    private fun candidate(id: String, result: String, profile: String = "fake-v1") = Derivation(
        recordId = id, inputLocalRevision = 1, inputSha256 = "a".repeat(64), taskType = "summary",
        processorVersion = "fixture-processor", modelProfile = profile, result = result, evidence = emptyList(),
        createdAt = Instant.parse("2026-11-30T00:00:00Z").toString()
    )
}
