from dataclasses import dataclass
from typing import Protocol

from .records import Evidence


@dataclass(frozen=True, slots=True)
class Answer:
    status: str
    text: str | None
    evidence: tuple[Evidence, ...]


class ModelProvider(Protocol):
    def capabilities(self) -> frozenset[str]: ...

    def answer(self, question: str, evidence: tuple[Evidence, ...]) -> str: ...


def answer_question(
    provider: ModelProvider | None, question: str, evidence: tuple[Evidence, ...]
) -> Answer:
    try:
        if provider is None or "answer" not in provider.capabilities():
            return Answer("unavailable", None, evidence)
        if not evidence:
            return Answer("no_evidence", None, evidence)
        text = provider.answer(question, evidence).strip()
    except Exception:
        return Answer("failed", None, evidence)
    if not text:
        return Answer("failed", None, evidence)
    return Answer("generated", text, evidence)
