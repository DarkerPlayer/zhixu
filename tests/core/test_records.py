from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest
from zhixu_core.records import (
    Conflict,
    Derivation,
    Evidence,
    NotFound,
    Record,
    RecordKind,
    RecordPatch,
)
from zhixu_core.storage import RecordStore

WORKSPACE_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
RECORD_ID = "11111111-1111-4111-8111-111111111111"


def make_record(*, body: str = "原始合成正文") -> Record:
    return Record(
        record_id=RECORD_ID,
        workspace_id=WORKSPACE_ID,
        kind=RecordKind.NOTE,
        source_device_id="test-device",
        external_source_key="source-1",
        occurred_at=datetime(2026, 11, 30, 1, 30, tzinfo=UTC),
        source_timezone="Asia/Shanghai",
        created_at=datetime(2026, 11, 30, 1, 31, tzinfo=UTC),
        body=body,
        tags=("fixture",),
    )


def make_derivation(*, derivation_id: str, result: str, input_revision: int = 1) -> Derivation:
    return Derivation(
        derivation_id=derivation_id,
        record_id=RECORD_ID,
        input_local_revision=input_revision,
        input_sha256="8b64fba8b286c863a8caaf644651c17ef525f6c810a7f94e6b5c1f3e5d0daef3",
        task_type="summary",
        processor_version="test@1",
        model_profile="fake",
        result=result,
        evidence=(
            Evidence(
                record_id=RECORD_ID,
                local_revision=input_revision,
                quote="原始合成正文",
            ),
        ),
        created_at=datetime(2026, 11, 30, 1, 32, tzinfo=UTC),
    )


def test_creating_the_same_record_twice_is_idempotent(tmp_path) -> None:
    """A retry after a lost response must not duplicate or revise a record."""

    store = RecordStore(tmp_path / "zhixu.db")
    first = store.create(make_record())
    repeated = store.create(make_record())

    assert repeated.record_id == first.record_id
    assert repeated.local_revision == 1
    assert store.count_records() == 1


def test_same_record_id_with_different_content_is_a_conflict(tmp_path) -> None:
    """Reusing a record UUID for different content must never overwrite the original."""

    store = RecordStore(tmp_path / "zhixu.db")
    store.create(make_record())

    with pytest.raises(Conflict):
        store.create(make_record(body="冲突正文"))

    assert store.get(RECORD_ID).body == "原始合成正文"


def test_same_external_source_with_changed_content_is_a_conflict(tmp_path) -> None:
    store = RecordStore(tmp_path / "zhixu.db")
    original = store.create(make_record())
    replay_id = "22222222-2222-4222-8222-222222222222"

    replay = store.create(replace(make_record(), record_id=replay_id))
    assert replay.record_id == original.record_id

    with pytest.raises(Conflict):
        store.create(replace(make_record(body="changed source payload"), record_id=replay_id))
    assert store.get(RECORD_ID).body == "原始合成正文"


@pytest.mark.parametrize(
    "changes",
    [
        {"source_device_id": ""},
        {"source_device_id": "x" * 129},
        {"external_source_key": "界" * 86},
        {"external_source_key": "bad\nkey"},
        {"source_timezone": ""},
        {"source_timezone": "x" * 65},
        {"body": 42},
        {"tags": ("fixture", 42)},
        {"tags": ("duplicate", "duplicate")},
        {"tags": ("x" * 129,)},
        {"deleted": 1},
    ],
)
def test_record_contract_rejects_invalid_runtime_values(tmp_path, changes) -> None:
    store = RecordStore(tmp_path / "zhixu.db")

    with pytest.raises(ValueError):
        store.create(replace(make_record(), **changes))


def test_stale_edit_is_rejected_and_current_record_is_preserved(tmp_path) -> None:
    """An offline stale edit must not replace a newer local revision."""

    store = RecordStore(tmp_path / "zhixu.db")
    store.create(make_record())
    current = store.update(RECORD_ID, 1, RecordPatch(body="第二版正文"))

    with pytest.raises(Conflict) as failure:
        store.update(RECORD_ID, 1, RecordPatch(body="过期编辑"))

    assert failure.value.current_revision == 2
    assert current.local_revision == 2
    assert store.get(RECORD_ID).body == "第二版正文"


def test_confirmation_freezes_the_candidate_snapshot(tmp_path) -> None:
    """Adding a later machine result must never mutate what the user confirmed."""

    store = RecordStore(tmp_path / "zhixu.db")
    store.create(make_record())
    first = make_derivation(
        derivation_id="22222222-2222-4222-8222-222222222222",
        result="第一份机器候选",
    )
    store.add_derivation(first)
    confirmation = store.confirm(RECORD_ID, first.derivation_id, "对的")
    store.add_derivation(
        make_derivation(
            derivation_id="44444444-4444-4444-8444-444444444444",
            result="后来的机器候选",
        )
    )

    persisted = store.get_confirmation(confirmation.confirmation_id)
    assert persisted.snapshot == "第一份机器候选"
    assert persisted.user_text == "对的"


def test_derivation_for_old_input_is_kept_but_marked_stale(tmp_path) -> None:
    """A late model result may remain as history but cannot be current after user edits."""

    store = RecordStore(tmp_path / "zhixu.db")
    store.create(make_record())
    store.update(RECORD_ID, 1, RecordPatch(body="用户已修改"))

    derivation = store.add_derivation(
        make_derivation(
            derivation_id="22222222-2222-4222-8222-222222222222",
            result="基于旧正文的迟到结果",
            input_revision=1,
        )
    )

    assert derivation.stale is True
    assert store.get(RECORD_ID).body == "用户已修改"


def test_missing_record_raises_not_found(tmp_path) -> None:
    """Returning an empty record would hide broken citations and sync gaps."""

    store = RecordStore(tmp_path / "zhixu.db")

    with pytest.raises(NotFound):
        store.get("99999999-9999-4999-8999-999999999999")
