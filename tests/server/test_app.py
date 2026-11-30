from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient
from zhixu_core.records import Record, RecordKind
from zhixu_server.app import create_app
from zhixu_server.settings import ServerSettings

WORKSPACE_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
RECORD_ID = "11111111-1111-4111-8111-111111111111"


def save_record(app, record_id: str = RECORD_ID) -> Record:
    return app.state.knowledge.records.create(
        Record(
            record_id=record_id,
            workspace_id=app.state.knowledge.workspace_id,
            kind=RecordKind.NOTE,
            source_device_id="server-test",
            occurred_at=datetime(2026, 11, 30, 1, tzinfo=UTC),
            source_timezone="UTC",
            created_at=datetime(2026, 11, 30, 1, tzinfo=UTC),
            body="synthetic job input",
        )
    )


def test_storage_profile_starts_without_model_or_private_endpoint(tmp_path) -> None:
    """A clean storage-only install must expose honest capabilities without downloading models."""

    app = create_app(ServerSettings(data_dir=tmp_path, profile="storage"))
    client = TestClient(app)

    response = client.get("/v1/capabilities")

    assert response.status_code == 200
    assert response.json()["schema_version"] == 1
    assert response.json()["profile"] == "storage"
    assert response.json()["roles"] == ["hub"]
    assert "sync" in response.json()["features"]
    assert response.json()["feature_status"]["asr"] is False
    assert "private" not in response.text.lower()


def test_sync_endpoint_requires_write_scope(tmp_path) -> None:
    """A read-only device must not append changes to a coordinator."""

    app = create_app(ServerSettings(data_dir=tmp_path, profile="storage"))
    workspace_id = app.state.knowledge.workspace_id
    read_token = app.state.tokens.issue(workspace_id, "reader", {"read"})
    write_token = app.state.tokens.issue(workspace_id, "writer", {"write"})
    payload = {
        "hub_epoch": app.state.hub.hub_epoch,
        "changes": [
            {
                "schema_version": 1,
                "op_id": "10000000-0000-4000-8000-000000000001",
                "record_id": "11111111-1111-4111-8111-111111111111",
                "previous_op_id": None,
                "base_revision": 0,
                "operation": "create",
                "payload": {"body": "fixture"},
            }
        ],
    }

    denied = TestClient(app).post(
        "/v1/sync/push", json=payload, headers={"Authorization": f"Bearer {read_token}"}
    )
    accepted = TestClient(app).post(
        "/v1/sync/push", json=payload, headers={"Authorization": f"Bearer {write_token}"}
    )

    assert denied.status_code == 403
    assert accepted.status_code == 200
    assert accepted.json()["receipts"][0]["status"] == "applied"


def test_job_submission_returns_the_public_v1_job_shape(tmp_path) -> None:
    """An SDK must receive enough immutable input identity to poll the correct job."""

    app = create_app(ServerSettings(data_dir=tmp_path, profile="storage"))
    saved = save_record(app)
    token = app.state.tokens.issue(app.state.knowledge.workspace_id, "writer", {"write"})

    response = TestClient(app).post(
        "/v1/jobs",
        json={
            "record_id": saved.record_id,
            "input_revision": 1,
            "task_type": "asr",
            "profile_digest": "cpu-fixture",
        },
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "schema_version": 1,
        "job_id": response.json()["job_id"],
        "record_id": saved.record_id,
        "input_revision": 1,
        "task_type": "asr",
        "profile_digest": "cpu-fixture",
        "status": "queued",
        "attempt": 0,
        "lease_until": None,
        "fence": 0,
        "error": None,
    }


def test_sync_and_job_routes_reject_a_token_for_another_workspace(tmp_path) -> None:
    app = create_app(ServerSettings(data_dir=tmp_path, profile="storage"))
    token = app.state.tokens.issue(WORKSPACE_ID, "other-workspace", {"read", "write"})
    client = TestClient(app)
    authorization = {"Authorization": f"Bearer {token}"}
    change = {
        "hub_epoch": app.state.hub.hub_epoch,
        "changes": [
            {
                "schema_version": 1,
                "op_id": "10000000-0000-4000-8000-000000000002",
                "record_id": "11111111-1111-4111-8111-111111111112",
                "previous_op_id": None,
                "base_revision": 0,
                "operation": "create",
                "payload": {"body": "must remain isolated"},
            }
        ],
    }

    pushed = client.post("/v1/sync/push", json=change, headers=authorization)
    pulled = client.get(
        "/v1/sync/pull",
        params={"hub_epoch": app.state.hub.hub_epoch, "after_seq": 0},
        headers=authorization,
    )
    submitted = client.post(
        "/v1/jobs",
        json={
            "record_id": "11111111-1111-4111-8111-111111111112",
            "input_revision": 1,
            "task_type": "asr",
            "profile_digest": "isolated",
        },
        headers=authorization,
    )

    assert (pushed.status_code, pulled.status_code, submitted.status_code) == (403, 403, 403)
    assert app.state.jobs.count_jobs() == 0


def test_job_submission_rejects_a_missing_input_record(tmp_path) -> None:
    app = create_app(ServerSettings(data_dir=tmp_path, profile="storage"))
    token = app.state.tokens.issue(app.state.knowledge.workspace_id, "writer", {"write"})

    response = TestClient(app).post(
        "/v1/jobs",
        json={
            "record_id": RECORD_ID,
            "input_revision": 1,
            "task_type": "asr",
            "profile_digest": "missing",
        },
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 404
    assert app.state.jobs.count_jobs() == 0


def test_processing_profiles_do_not_claim_uninstalled_providers(tmp_path) -> None:
    for profile in ("cpu", "gpu"):
        app = create_app(ServerSettings(data_dir=tmp_path / profile, profile=profile))
        capabilities = TestClient(app).get("/v1/capabilities").json()
        assert capabilities["roles"] == ["hub"]
        assert "asr" not in capabilities["features"]
        assert "ocr" not in capabilities["features"]
        assert capabilities["feature_status"] == {"asr": False, "ocr": False, "gpu": False}
