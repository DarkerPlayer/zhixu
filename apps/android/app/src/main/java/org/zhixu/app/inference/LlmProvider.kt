package org.zhixu.app.inference

import org.zhixu.app.domain.Evidence

data class PromptEvidence(val id: String, val text: String)
data class GeneratedText(val text: String, val citations: List<String>)

sealed interface Answer {
    data class Generated(val text: String, val evidence: List<Evidence>) : Answer
    data class SourcesOnly(val evidence: List<Evidence>, val reason: String) : Answer
}

interface LlmProvider {
    fun summarize(model: InstalledModel, evidence: List<PromptEvidence>, cancellation: Cancellation): GeneratedText
    fun answer(model: InstalledModel, question: String, evidence: List<PromptEvidence>, cancellation: Cancellation): GeneratedText
}
