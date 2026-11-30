from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from zhixu_core.records import NotFound, Record, RecordKind, RecordPatch


def test_fts_indexes_existing_records_and_tracks_new_revisions(tmp_path):
    from zhixu_core.ingest import KnowledgeService

    service = KnowledgeService(tmp_path)
    now = datetime.now(UTC)
    record = service.records.create(
        Record(
            record_id=str(uuid4()),
            workspace_id=service.workspace_id,
            kind=RecordKind.NOTE,
            source_device_id="test",
            occurred_at=now,
            source_timezone="UTC",
            created_at=now,
            body="旧版提到合肥会议",
        )
    )

    (original,) = service.search("「合肥」")
    assert original.record_id == record.record_id
    assert original.local_revision == 1
    assert original.citation_id == f"{record.record_id}:1"
    assert original.quote == "旧版提到合肥会议"

    service.records.update(record.record_id, 1, RecordPatch(body="新的苏州简报"))
    assert service.search("合肥") == []
    (updated,) = service.search("苏州")
    assert updated.local_revision == 2
    assert service.read_citation(original) == "旧版提到合肥会议"

    service.records.update(record.record_id, 2, RecordPatch(deleted=True))
    assert service.search("苏州") == []
    assert service.read_citation(updated) == "新的苏州简报"


def test_citations_verify_quoted_text_against_bound_revision(tmp_path):
    from zhixu_core.ingest import ImportRequest, KnowledgeService

    service = KnowledgeService(tmp_path)
    service.ingest(ImportRequest(text="A synthetic observation about redwood."))
    (citation,) = service.search('redwood * "')
    with pytest.raises(NotFound):
        service.read_citation(replace(citation, quote="unrecorded quote"))
    with pytest.raises(NotFound):
        service.read_citation(replace(citation, local_revision=123))


def test_ask_without_model_returns_sources_and_no_generated_answer(tmp_path):
    from zhixu_core.ingest import ImportRequest, KnowledgeService

    service = KnowledgeService(tmp_path)
    service.ingest(ImportRequest(text="Cedar is the keyword for the synthetic sample."))
    answer = service.ask("cedar")

    assert answer.status == "unavailable"
    assert answer.text is None
    (source,) = answer.evidence
    assert service.read_citation(source) == "Cedar is the keyword for the synthetic sample."


def test_ask_with_failed_provider_keeps_source_available(tmp_path):
    from zhixu_core.ingest import ImportRequest, KnowledgeService

    class BrokenProvider:
        def capabilities(self):
            return frozenset({"answer"})

        def answer(self, question, evidence):
            raise RuntimeError("synthetic failure")

    service = KnowledgeService(tmp_path, provider=BrokenProvider())
    service.ingest(ImportRequest(text="Synthetic reference to Cedar."))
    answer = service.ask("cedar")
    assert answer.status == "failed"
    assert answer.text is None
    assert len(answer.evidence) == 1


def test_diacritic_insensitive_hit_quotes_original_matching_text(tmp_path):
    from zhixu_core.ingest import ImportRequest, KnowledgeService

    service = KnowledgeService(tmp_path)
    body = "The cafeteria is a different word. " + "合成测试前缀。" * 80 + "We saw a CAFÉ."
    service.ingest(ImportRequest(text=body))
    (hit,) = service.search("cafe")
    assert "CAFÉ" in hit.quote
    assert len(hit.quote) < len(body)
    assert service.read_citation(hit) == body
