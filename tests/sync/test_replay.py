from __future__ import annotations

from zhixu_core.sync import Change, SyncHub


def change(*, op_id: str, body: str = "第一版", base_revision: int = 0) -> Change:
    return Change(
        op_id=op_id,
        record_id="11111111-1111-4111-8111-111111111111",
        base_revision=base_revision,
        operation="create" if base_revision == 0 else "update",
        payload={"body": body},
    )


def test_lost_response_retry_returns_the_original_receipt(tmp_path) -> None:
    """Retrying the same operation after a lost response must not append a second change."""

    hub = SyncHub(tmp_path / "hub.db", hub_epoch="epoch-1")
    operation = change(op_id="22222222-2222-4222-8222-222222222222")

    first = hub.push(operation, hub_epoch="epoch-1")
    repeated = hub.push(operation, hub_epoch="epoch-1")

    assert repeated == first
    assert first.status == "applied"
    assert hub.change_count() == 1


def test_reusing_an_operation_id_with_other_payload_is_rejected(tmp_path) -> None:
    """An idempotency key collision must not accept different content."""

    hub = SyncHub(tmp_path / "hub.db", hub_epoch="epoch-1")
    op_id = "22222222-2222-4222-8222-222222222222"
    hub.push(change(op_id=op_id), hub_epoch="epoch-1")

    conflict = hub.push(change(op_id=op_id, body="不同内容"), hub_epoch="epoch-1")

    assert conflict.status == "conflict"
    assert conflict.error == "op_id_reused"
    assert hub.change_count() == 1
