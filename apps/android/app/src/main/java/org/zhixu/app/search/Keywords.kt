package org.zhixu.app.search

import java.text.Normalizer
import java.util.Locale

internal object Keywords {
    private val words = Regex("[\\p{L}\\p{N}]+")
    private val hanRuns = Regex("\\p{IsHan}+")

    fun index(value: String): String =
        words.findAll(normalize(value)).flatMap { match ->
            splitHan(match.value).asSequence().flatMap { word ->
                if (hanRuns.matches(word)) {
                    val characters = codePoints(word)
                    (characters + characters.zipWithNext { first, second -> first + second }).asSequence()
                } else {
                    sequenceOf(word)
                }
            }
        }.joinToString(" ")

    fun query(value: String): KeywordQuery? {
        val terms = words.findAll(normalize(value)).flatMap { splitHan(it.value).asSequence() }
            .distinct().take(16).toList()
        if (terms.isEmpty()) return null
        val tokens = terms.flatMap { term ->
            if (!hanRuns.matches(term)) return@flatMap listOf(term)
            val characters = codePoints(term)
            if (characters.size < 2) characters else characters.zipWithNext { first, second -> first + second }
        }.distinct()
        return KeywordQuery(tokens.joinToString(" ") { "\"$it\"" }, terms)
    }

    private fun splitHan(word: String): List<String> = buildList {
        var offset = 0
        for (match in hanRuns.findAll(word)) {
            if (offset < match.range.first) add(word.substring(offset, match.range.first))
            add(match.value)
            offset = match.range.last + 1
        }
        if (offset < word.length) add(word.substring(offset))
    }

    private fun codePoints(value: String): List<String> =
        value.codePoints().toArray().map { String(Character.toChars(it)) }

    internal fun normalize(value: String): String =
        Normalizer.normalize(value, Normalizer.Form.NFKC).lowercase(Locale.ROOT)
}

internal data class KeywordQuery(val match: String, val terms: List<String>) {
    fun matches(value: String): Boolean {
        val normalized = Keywords.normalize(value)
        return terms.all { it in normalized }
    }
}
