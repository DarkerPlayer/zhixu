from __future__ import annotations

import re
from contextlib import closing
from dataclasses import dataclass
from uuid import uuid4

from .records import Evidence, NotFound
from .storage import RecordStore

_WORDS = re.compile(r"[^\W_]+")
_HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af]")


@dataclass(frozen=True, slots=True)
class RetrievedEvidence(Evidence):
    @property
    def citation_id(self) -> str:
        return f"{self.record_id}:{self.local_revision}"


def _tokens(text: str) -> str:
    return _HAN.sub(lambda match: f" {match.group()} ", text)


def _excerpt(body: str, highlighted: str, opening: str, closing: str) -> str:
    before, found, after = highlighted.partition(opening)
    match, ended, _ = after.partition(closing)
    if not found or not ended:
        return body
    first, last = len(before), len(before) + len(match) - 1
    offset = 0
    start = None
    for index, character in enumerate(body):
        offset += 3 if _HAN.fullmatch(character) else 1
        if start is None and offset > first:
            start = index
        if start is not None and offset > last:
            return body[max(0, start - 80) : max(index + 1, start + 160)]
    return body


class Retrieval:
    def __init__(self, store: RecordStore, workspace_id: str) -> None:
        self.store = store
        self.workspace_id = workspace_id
        with closing(store._connect()) as connection:
            connection.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS local_search USING fts5(
                    record_id UNINDEXED, local_revision UNINDEXED, content
                )
            """)

    def search(self, query: str, limit: int) -> list[RetrievedEvidence]:
        if not 1 <= limit <= 200:
            raise ValueError("search limit must be between 1 and 200")
        if len(query) > 512:
            raise ValueError("search query must be at most 512 characters")
        words = _WORDS.findall(query)
        if not words:
            return []
        terms = " AND ".join(f'"{" ".join(_tokens(word).split())}"' for word in words)
        marker = uuid4().hex
        opening, closing_marker = f"<{marker}>", f"</{marker}>"

        with closing(self.store._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("""
                DELETE FROM local_search WHERE NOT EXISTS (
                    SELECT 1 FROM records WHERE records.rowid = local_search.rowid
                    AND records.record_id = local_search.record_id AND records.deleted = 0
                    AND records.local_revision = local_search.local_revision
                )
            """)
            missing = connection.execute(
                """
                SELECT records.rowid, records.record_id, records.local_revision, records.body
                FROM records LEFT JOIN local_search ON records.rowid = local_search.rowid
                WHERE records.workspace_id = ? AND records.deleted = 0
                AND local_search.rowid IS NULL
            """,
                (self.workspace_id,),
            ).fetchall()
            connection.executemany(
                """
                INSERT INTO local_search(rowid, record_id, local_revision, content)
                VALUES (?, ?, ?, ?)
                """,
                (
                    (row["rowid"], row["record_id"], row["local_revision"], _tokens(row["body"]))
                    for row in missing
                ),
            )
            rows = connection.execute(
                """
                SELECT records.record_id, records.local_revision, records.body,
                    highlight(local_search, 2, ?, ?) AS matching_text
                FROM local_search JOIN records ON records.rowid = local_search.rowid
                WHERE local_search MATCH ? AND records.workspace_id = ?
                ORDER BY rank, records.created_at DESC, records.record_id LIMIT ?
            """,
                (opening, closing_marker, terms, self.workspace_id, limit),
            ).fetchall()
        return [
            RetrievedEvidence(
                row["record_id"],
                row["local_revision"],
                _excerpt(row["body"], row["matching_text"], opening, closing_marker),
            )
            for row in rows
        ]

    def read_version(self, record_id: str, local_revision: int) -> str:
        with closing(self.store._connect()) as connection:
            row = connection.execute(
                """
                SELECT versions.body FROM record_versions AS versions
                JOIN records ON records.record_id = versions.record_id
                WHERE records.workspace_id = ? AND versions.record_id = ?
                AND versions.local_revision = ?
            """,
                (self.workspace_id, record_id, local_revision),
            ).fetchone()
        if row is None:
            raise NotFound("the cited record version was not found")
        return row["body"]

    def read_citation(self, evidence: Evidence) -> str:
        body = self.read_version(evidence.record_id, evidence.local_revision)
        if not evidence.quote or evidence.quote not in body:
            raise NotFound("the citation does not match the saved record version")
        if any(value is not None for value in (evidence.page, evidence.start_ms, evidence.end_ms)):
            raise NotFound("the cited page or time range is unavailable")
        return body
