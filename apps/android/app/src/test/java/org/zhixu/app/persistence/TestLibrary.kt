package org.zhixu.app.persistence

import android.content.Context
import androidx.room.Room
import androidx.test.core.app.ApplicationProvider
import java.io.Closeable
import java.io.File
import java.time.Clock
import java.time.Instant
import java.time.ZoneOffset

class TestLibrary(private val root: File, private val onQuery: ((String, Int) -> Unit)? = null) {
    fun open(): OpenLibrary {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val database = Room.databaseBuilder(context, LibraryDatabase::class.java, File(root, "library.db").absolutePath)
            .allowMainThreadQueries().apply {
                onQuery?.let { observe ->
                    setQueryCallback(androidx.room.RoomDatabase.QueryCallback { sql, args -> observe(sql, args.size) },
                        java.util.concurrent.Executor { it.run() })
                }
            }.build()
        val assets = AssetFiles(File(root, "assets"))
        val clock = Clock.fixed(Instant.parse("2026-11-30T00:00:00Z"), ZoneOffset.UTC)
        val repository = OfflineRepository(database, assets, "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", "synthetic", clock)
        return OpenLibrary(database, assets, repository)
    }
}

class OpenLibrary(
    val database: LibraryDatabase,
    val assets: AssetFiles,
    val repository: OfflineRepository,
) : Closeable {
    override fun close() = database.close()
}
