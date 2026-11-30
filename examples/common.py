"""Shared synthetic example inputs for the public v1 contract."""

from datetime import UTC, datetime
from uuid import UUID, uuid5

from zhixu_client import validate_external_id

WORKSPACE_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
DEMO_TIME = "2026-11-30T01:30:00+00:00"


def record(
    workspace_id: str,
    connector_id: str,
    external_id: str,
    body: str,
    *,
    kind: str = "note",
    occurred_at: str = DEMO_TIME,
) -> dict:
    validate_external_id(external_id)
    workspace = UUID(workspace_id)
    return {
        "schema_version": 1,
        "record_id": str(uuid5(workspace, f"{connector_id}\0{external_id}")),
        "workspace_id": str(workspace),
        "kind": kind,
        "source_device_id": connector_id,
        "external_source_key": external_id,
        "occurred_at": datetime.fromisoformat(occurred_at).astimezone(UTC).isoformat(),
        "source_timezone": "UTC",
        "created_at": DEMO_TIME,
        "body": body,
        "tags": ["synthetic"],
        "local_revision": 1,
        "revision": 0,
        "deleted": False,
    }
