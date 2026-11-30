from __future__ import annotations

from zhixu_core.sync import Change, HubChanged, SyncHub

RECORD_ID = "11111111-1111-4111-8111-111111111111"


def push(hub: SyncHub, *, op_id: str, base: int, operation: str, body: str = ""):
    return hub.push(
        Change(
            op_id=op_id,
            record_id=RECORD_ID,
            base_revision=base,
            operation=operation,
            payload={"body": body},
        ),
        hub_epoch="epoch-1",
    )


def test_stale_edit_keeps_the_current_revision(tmp_path) -> None:
    """Concurrent offline edits must surface a conflict instead of last-write-wins."""

    hub = SyncHub(tmp_path / "hub.db", hub_epoch="epoch-1")
    push(hub, op_id="10000000-0000-4000-8000-000000000001", base=0, operation="create")
    push(hub, op_id="10000000-0000-4000-8000-000000000002", base=1, operation="update")

    stale = push(
        hub,
        op_id="10000000-0000-4000-8000-000000000003",
        base=1,
        operation="update",
        body="离线旧编辑",
    )

    assert stale.status == "conflict"
    assert stale.revision == 2
    assert hub.current_revision(RECORD_ID) == 2


def test_deleted_record_is_not_resurrected_by_an_old_device(tmp_path) -> None:
    """A stale update arriving after a tombstone must remain a visible conflict."""

    hub = SyncHub(tmp_path / "hub.db", hub_epoch="epoch-1")
    push(hub, op_id="10000000-0000-4000-8000-000000000001", base=0, operation="create")
    deleted = push(
        hub,
        op_id="10000000-0000-4000-8000-000000000002",
        base=1,
        operation="delete",
    )
    late = push(
        hub,
        op_id="10000000-0000-4000-8000-000000000003",
        base=1,
        operation="update",
        body="旧设备内容",
    )

    assert deleted.status == "applied"
    assert late.status == "conflict"
    assert hub.is_deleted(RECORD_ID) is True


def test_old_hub_epoch_is_rejected_even_after_reopen(tmp_path) -> None:
    """A migrated coordinator must never resume accepting writes after restart."""

    path = tmp_path / "hub.db"
    hub = SyncHub(path, hub_epoch="epoch-1")
    hub.rotate_epoch("epoch-2")
    reopened = SyncHub(path)

    try:
        reopened.push(
            Change(
                op_id="10000000-0000-4000-8000-000000000001",
                record_id=RECORD_ID,
                base_revision=0,
                operation="create",
                payload={},
            ),
            hub_epoch="epoch-1",
        )
    except HubChanged as error:
        assert error.current_epoch == "epoch-2"
    else:
        raise AssertionError("old hub epoch accepted a write")
