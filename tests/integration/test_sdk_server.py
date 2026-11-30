from __future__ import annotations

from datetime import UTC, datetime
from hashlib import sha256

import httpx
from fastapi.testclient import TestClient
from zhixu_client import BundleAsset, ZhixuClient
from zhixu_core.records import RecordPatch
from zhixu_server.app import create_app
from zhixu_server.settings import ServerSettings


class AppTransport(httpx.BaseTransport):
    """Exercise the real FastAPI app through the synchronous SDK transport contract."""

    def __init__(self, app) -> None:
        self.client = TestClient(app)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = self.client.request(
            request.method,
            str(request.url),
            headers=dict(request.headers),
            content=request.read(),
        )
        return httpx.Response(
            response.status_code,
            headers=response.headers,
            content=response.content,
            request=request,
        )

    def close(self) -> None:
        self.client.close()


def record(workspace_id: str) -> dict:
    return {
        "schema_version": 1,
        "record_id": "11111111-1111-4111-8111-111111111111",
        "workspace_id": workspace_id,
        "kind": "note",
        "source_device_id": "sdk-test",
        "external_source_key": "sdk-note-1",
        "occurred_at": datetime(2026, 11, 30, 1, tzinfo=UTC).isoformat(),
        "source_timezone": "UTC",
        "created_at": datetime(2026, 11, 30, 1, 1, tzinfo=UTC).isoformat(),
        "body": "可检索的合成 SDK 正文",
        "tags": ["fixture"],
        "local_revision": 1,
        "revision": 0,
        "deleted": False,
    }


def test_sdk_runs_against_real_server_routes_and_stable_receipt(tmp_path) -> None:
    """Mock-only SDK tests must not hide missing or incompatible application routes."""

    app = create_app(ServerSettings(data_dir=tmp_path, profile="storage"))
    workspace_id = app.state.knowledge.workspace_id
    token = app.state.tokens.issue(workspace_id, "sdk-test", {"read", "write"})
    content = b"synthetic SDK attachment"
    asset = BundleAsset(
        record_id=record(workspace_id)["record_id"],
        mime="text/plain",
        original_filename="fixture.txt",
        data=content,
    )

    with ZhixuClient("http://testserver", token, transport=AppTransport(app)) as client:
        capabilities = client.capabilities()
        captured = client.capture(record(workspace_id), [asset], "capture-1")
        hits = client.search("合成 SDK")
        evidence = client.read_evidence(hits[0]["citation_id"])
        job = client.submit_job(
            {
                "record_id": captured["record_id"],
                "input_revision": 1,
                "task_type": "summary",
                "profile_digest": "fixture",
            }
        )
        app.state.knowledge.records.update(
            captured["record_id"], 1, RecordPatch(body="用户稍后修改的正文")
        )
        repeated = client.capture(record(workspace_id), [asset], "capture-1")

    assert capabilities["features"] == ["storage", "sync", "jobs", "backup"]
    assert captured["body"] == "可检索的合成 SDK 正文"
    assert evidence["body"] == "可检索的合成 SDK 正文"
    assert job["schema_version"] == 1
    assert repeated == captured
    assert (tmp_path / "assets" / sha256(content).hexdigest()).read_bytes() == content
