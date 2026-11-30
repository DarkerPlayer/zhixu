from __future__ import annotations

import pytest
from zhixu_core.sync import Change, ResyncRequired, SyncHub


def test_expired_cursor_requires_full_resync(tmp_path) -> None:
    """Pulling behind the retained floor must not silently skip tombstones or updates."""

    hub = SyncHub(tmp_path / "hub.db", hub_epoch="epoch-1")
    receipt = hub.push(
        Change(
            op_id="10000000-0000-4000-8000-000000000001",
            record_id="11111111-1111-4111-8111-111111111111",
            base_revision=0,
            operation="create",
            payload={"body": "fixture"},
        ),
        hub_epoch="epoch-1",
    )
    hub.expire_through(receipt.seq)

    with pytest.raises(ResyncRequired):
        hub.pull(after_seq=0, limit=100, hub_epoch="epoch-1")


def test_expiring_to_an_older_cursor_preserves_persisted_floor(tmp_path) -> None:
    path = tmp_path / "hub.db"
    hub = SyncHub(path, hub_epoch="epoch-1")
    receipts = [
        hub.push(
            Change(
                op_id=f"10000000-0000-4000-8000-{index:012d}",
                record_id=f"11111111-1111-4111-8111-{index:012d}",
                base_revision=0,
                operation="create",
                payload={"body": f"fixture {index}"},
            ),
            hub_epoch="epoch-1",
        )
        for index in range(1, 4)
    ]
    hub.expire_through(receipts[1].seq)
    hub.expire_through(receipts[0].seq)

    reopened = SyncHub(path)
    with pytest.raises(ResyncRequired):
        reopened.pull(after_seq=receipts[0].seq, limit=100, hub_epoch="epoch-1")
    retained = reopened.pull(after_seq=receipts[1].seq, limit=100, hub_epoch="epoch-1")
    assert [change.seq for change in retained] == [receipts[2].seq]
