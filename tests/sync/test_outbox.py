from __future__ import annotations

import pytest
from zhixu_core.sync import FrozenChange, Outbox, Receipt

RECORD_ID = "11111111-1111-4111-8111-111111111111"


def test_offline_edits_advance_base_revision_only_after_receipts(tmp_path) -> None:
    """Later offline edits must not guess a coordinator revision before the prior receipt."""

    outbox = Outbox(tmp_path / "local.db")
    create = outbox.queue(RECORD_ID, "create", {"body": "A"}, base_revision=0)
    edit_b = outbox.queue(RECORD_ID, "update", {"body": "B"})
    edit_c = outbox.queue(RECORD_ID, "update", {"body": "C"})

    first = outbox.next_sendable()
    assert first is not None and first.op_id == create.op_id and first.base_revision == 0
    outbox.mark_sent(first.op_id)
    with pytest.raises(FrozenChange):
        outbox.replace_payload(first.op_id, {"body": "changed after send"})
    outbox.acknowledge(Receipt(first.op_id, "applied", revision=1, seq=1))

    second = outbox.next_sendable()
    assert second is not None and second.op_id == edit_b.op_id and second.base_revision == 1
    outbox.mark_sent(second.op_id)
    outbox.acknowledge(Receipt(second.op_id, "applied", revision=2, seq=2))

    third = outbox.next_sendable()
    assert third is not None and third.op_id == edit_c.op_id and third.base_revision == 2


def test_conflict_blocks_later_operations_for_the_same_record(tmp_path) -> None:
    """A successor must not bypass a conflicted edit and overwrite an unresolved branch."""

    outbox = Outbox(tmp_path / "local.db")
    first = outbox.queue(RECORD_ID, "update", {"body": "B"}, base_revision=4)
    outbox.queue(RECORD_ID, "update", {"body": "C"})
    outbox.mark_sent(first.op_id)

    outbox.acknowledge(Receipt(first.op_id, "conflict", revision=5, seq=0, error="conflict"))

    assert outbox.next_sendable() is None
    assert outbox.blocked_records() == [RECORD_ID]
