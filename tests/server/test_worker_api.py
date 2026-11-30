from __future__ import annotations

from fastapi.testclient import TestClient
from zhixu_core.ingest import ImportRequest
from zhixu_core.processing import JobRequest
from zhixu_core.records import RecordPatch
from zhixu_server.app import create_app
from zhixu_server.settings import ServerSettings


def save_record(app):
    import_job = app.state.knowledge.ingest(
        ImportRequest(text="synthetic worker input", external_source_key="worker-test")
    )
    record_id = app.state.knowledge.get_job(import_job).record_id
    return app.state.knowledge.records.get(record_id)


def test_worker_scope_claims_and_completes_with_fence(tmp_path) -> None:
    """Workers must finish only the fenced lease they actually claimed."""

    app = create_app(ServerSettings(data_dir=tmp_path, profile="cpu"))
    workspace_id = app.state.knowledge.workspace_id
    worker = app.state.tokens.issue(workspace_id, "worker-a", {"worker"})
    record = save_record(app)
    job = app.state.jobs.submit(
        JobRequest(
            record_id=record.record_id,
            input_revision=1,
            task_type="asr",
            profile_digest="cpu-fixture",
        )
    )
    client = TestClient(app)

    claimed = client.post(
        "/v1/worker/claim",
        json={"capabilities": ["asr"]},
        headers={"Authorization": f"Bearer {worker}"},
    )
    completed = client.post(
        f"/v1/worker/{job.job_id}/complete",
        json={
            "fence": claimed.json()["fence"],
            "current_revision": 1,
            "result": {"text": "synthetic transcript"},
        },
        headers={"Authorization": f"Bearer {worker}"},
    )

    assert claimed.status_code == 200
    assert claimed.json()["job_id"] == job.job_id
    assert completed.status_code == 200
    assert completed.json()["status"] == "succeeded"
    assert completed.json()["stale"] is False


def test_worker_cannot_self_report_an_old_result_as_current(tmp_path) -> None:
    app = create_app(ServerSettings(data_dir=tmp_path, profile="storage"))
    workspace_id = app.state.knowledge.workspace_id
    worker = app.state.tokens.issue(workspace_id, "worker-a", {"worker"})
    record = save_record(app)
    job = app.state.jobs.submit(JobRequest(record.record_id, 1, "summary", "fixture"))
    client = TestClient(app)

    claimed = client.post(
        "/v1/worker/claim",
        json={"capabilities": ["summary"]},
        headers={"Authorization": f"Bearer {worker}"},
    )
    app.state.knowledge.records.update(record.record_id, 1, RecordPatch(body="user edit"))
    completed = client.post(
        f"/v1/worker/{job.job_id}/complete",
        json={
            "fence": claimed.json()["fence"],
            "current_revision": 1,
            "result": {"text": "based on old input"},
        },
        headers={"Authorization": f"Bearer {worker}"},
    )

    assert completed.status_code == 200
    assert completed.json()["stale"] is True
