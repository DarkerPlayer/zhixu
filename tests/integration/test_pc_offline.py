import json
import runpy
import subprocess
import sys
import time
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import httpx
import pytest
from zhixu_core.ingest import ImportRequest, KnowledgeService
from zhixu_core.records import Derivation, Record, RecordKind, RecordPatch

ROOT = Path(__file__).resolve().parents[2]


def test_workspace_bundle_hashes_original_versions_and_confirmations(tmp_path):
    workspace = KnowledgeService(tmp_path / "workspace")
    original_file = b"test entry cedar"
    job_id = workspace.ingest(ImportRequest(filename="fixture.txt", data=original_file))
    record_id = workspace.get_job(job_id).record_id
    (source,) = workspace.search("cedar")
    candidate = workspace.records.add_derivation(
        Derivation(
            derivation_id=str(uuid4()),
            record_id=record_id,
            input_local_revision=1,
            input_sha256=sha256(original_file).hexdigest(),
            task_type="summary",
            processor_version="synthetic-v1",
            model_profile="test",
            result="Original synthetic summary",
            evidence=(source,),
            created_at=datetime.now(UTC),
        )
    )
    workspace.records.confirm(record_id, candidate.derivation_id, "Checked")
    workspace.records.update(record_id, 1, RecordPatch(body="Synthetic correction"))
    destination = tmp_path / "bundle.zip"
    receipt = workspace.export_workspace(destination)

    assert receipt.path == destination
    assert receipt.sha256 == sha256(destination.read_bytes()).hexdigest()
    with ZipFile(destination) as bundle:
        manifest = json.loads(bundle.read("manifest.json"))
        assert manifest["schema_version"] == 1
        assert manifest["workspace_id"] == workspace.workspace_id
        assert manifest["counts"]["records"] == 1
        assert set(manifest["files"]) == set(bundle.namelist()) - {"manifest.json"}
        for member, info in manifest["files"].items():
            data = bundle.read(member)
            assert info == {"sha256": sha256(data).hexdigest(), "bytes": len(data)}
        assert bundle.read(f"assets/{sha256(original_file).hexdigest()}") == original_file
        versions = json.loads(bundle.read("record_versions.json"))
        assert [(row["local_revision"], row["body"]) for row in versions] == [
            (1, "test entry cedar"),
            (2, "Synthetic correction"),
        ]
        confirmations = json.loads(bundle.read("confirmations.json"))
        assert confirmations[0]["snapshot"] == "Original synthetic summary"


def test_corrupted_original_does_not_replace_existing_bundle(tmp_path):
    workspace = KnowledgeService(tmp_path / "workspace")
    original = b"original data"
    workspace.ingest(ImportRequest(filename="fixture.txt", data=original))
    destination = tmp_path / "bundle.zip"
    workspace.export_workspace(destination)
    previous = destination.read_bytes()
    (workspace.asset_dir / sha256(original).hexdigest()).write_bytes(b"bad")
    with pytest.raises(ValueError, match="SHA-256"):
        workspace.export_workspace(destination)
    assert destination.read_bytes() == previous


def test_export_rejects_case_alias_and_same_file_identity(tmp_path):
    workspace = KnowledgeService(tmp_path / "workspace")
    workspace.ingest(ImportRequest(text="Synthetic fixture"))
    database = workspace.records.path
    alternative = tmp_path / "db-link"
    alternative.hardlink_to(database)

    for unsafe in (workspace.root / "WORKSPACE.SQLITE3", alternative):
        with pytest.raises(ValueError, match="workspace storage"):
            workspace.export_workspace(unsafe)
    assert alternative.samefile(database)
    assert workspace.records.count_records() == 1


def test_export_rejects_asset_parent_alias(tmp_path):
    workspace = KnowledgeService(tmp_path / "workspace")
    job_id = workspace.ingest(ImportRequest(filename="fixture.txt", data=b"original bytes"))
    record_id = workspace.get_job(job_id).record_id
    digest = workspace.get_asset(record_id).sha256
    alias = tmp_path / "originals-link"
    alias.symlink_to(workspace.asset_dir, target_is_directory=True)
    with pytest.raises(ValueError, match="workspace storage"):
        workspace.export_workspace(alias / digest)
    assert workspace.read_asset(record_id) == b"original bytes"


def test_loopback_runtime_offline_from_import_through_citation(tmp_path):
    ready_file = tmp_path / "ready.json"
    with subprocess.Popen(
        [
            sys.executable,
            str(ROOT / "apps/desktop/local_app.py"),
            "--workspace",
            str(tmp_path / "workspace"),
            "--port",
            "0",
            "--ready-file",
            str(ready_file),
            "--watch-stdin",
        ],
        cwd=tmp_path,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    ) as process:
        try:
            deadline = time.monotonic() + 10
            base_url = ""
            with httpx.Client(trust_env=False) as client:
                while not base_url and time.monotonic() < deadline and process.poll() is None:
                    if ready_file.is_file():
                        ready = json.loads(ready_file.read_text())
                        url = f"http://127.0.0.1:{ready['port']}"
                        try:
                            response = client.get(f"{url}/healthz", timeout=0.5)
                            if response.is_success:
                                assert response.json() == {
                                    "status": "ok",
                                    "instance_id": ready["instance_id"],
                                }
                                base_url = url
                        except httpx.TransportError:
                            pass
                    if not base_url:
                        time.sleep(0.05)
                assert base_url, "local service did not become healthy"
                assert client.get(base_url).status_code == 200
                assert client.get(f"{base_url}/api/records").status_code == 401
                assert (
                    client.post(
                        f"{base_url}/api/imports", json={"text": "Unauthenticated test"}
                    ).status_code
                    == 401
                )
                token = ready["session_token"]
                auth = {"Authorization": f"Bearer {token}"}
                session = client.post(f"{base_url}/session", headers=auth)
                assert session.status_code == 204
                assert "set-cookie" not in session.headers
                assert client.get(f"{base_url}/api/jobs").status_code == 401
                assert client.get(f"{base_url}/api/insights/weekly").status_code == 401
                client.headers.update(auth)
                blocked = client.post(
                    f"{base_url}/api/imports",
                    json={"text": "Cross-site synthetic request"},
                    headers={"Origin": "https://example.invalid"},
                )
                assert blocked.status_code == 403
                assert client.get(f"{base_url}/api/records").json() == []

                saved = (
                    client.post(
                        f"{base_url}/api/imports",
                        files={"file": ("test.txt", b"Synthetic cedar observation", "text/plain")},
                    )
                    .raise_for_status()
                    .json()
                )
                assert saved["status"] == "succeeded"
                search = client.get(f"{base_url}/api/search", params={"q": "cedar"}).json()
                (citation,) = search
                assert citation["record_id"] == saved["record_id"]
                result = (
                    client.get(
                        f"{base_url}/api/citations/{saved['record_id']}/{citation['local_revision']}"
                    )
                    .raise_for_status()
                    .json()
                )
                assert result["body"] == "Synthetic cedar observation"
                original = client.get(
                    f"{base_url}/api/records/{saved['record_id']}/original"
                ).raise_for_status()
                assert original.content == b"Synthetic cedar observation"
                assert "attachment" in original.headers["content-disposition"]
                with httpx.Client(trust_env=False) as browser_form:
                    exported = browser_form.post(f"{base_url}/api/export", data={"session": token})
                    assert exported.status_code == 200
                    assert exported.content.startswith(b"PK")
                assert len(client.get(f"{base_url}/api/jobs").json()) == 2
                page = client.get(base_url).text
                assert '<form id="import-note">' in page
                assert '<form id="search">' in page
                assert client.get(f"{base_url}/ui-assets/workbench.js").is_success
            assert process.stdin is not None
            process.stdin.close()
            assert process.wait(timeout=5) == 0
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)


def weekly_app(tmp_path, now):
    application = runpy.run_path(str(ROOT / "apps/desktop/local_app.py"))
    token = "synthetic-session"
    service = KnowledgeService(tmp_path / "workspace")
    app = application["create_app"](service, "test-child", token, clock=lambda: now)
    return app, service, token


@pytest.mark.asyncio
async def test_weekly_insight_api_is_authenticated_and_validates_offset(tmp_path):
    app, _, token = weekly_app(tmp_path, datetime(2024, 2, 4, 17, tzinfo=UTC))
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:5270") as client:
        assert (await client.get("/api/insights/weekly")).status_code == 401
        client.headers["Authorization"] = f"Bearer {token}"
        response = await client.get("/api/insights/weekly", params={"offset_minutes": -480})
        assert response.status_code == 200
        body = response.json()
        assert body == {
            "week_start": "2024-02-05T00:00:00+08:00",
            "week_end": "2024-02-12T00:00:00+08:00",
            "total": 0,
            "previous_total": 0,
            "delta": 0,
            "active_days": 0,
            "streak_days": 0,
            "kinds": {
                "note": 0,
                "audio": 0,
                "document": 0,
                "image": 0,
                "video": 0,
                "metric": 0,
            },
            "keywords": [],
            "highlights": [],
            "memory": None,
            "prompt": "这一周还没有记录。先留下一句话，让回顾从真实的一笔开始。",
        }
        assert (
            await client.get("/api/insights/weekly", params={"offset_minutes": -841})
        ).status_code == 422
        assert (
            await client.get("/api/insights/weekly", params={"offset_minutes": 841})
        ).status_code == 422


def save_weekly_record(
    service, timestamp: str, body: str, kind: RecordKind = RecordKind.NOTE
) -> str:
    instant = datetime.fromisoformat(timestamp)
    saved = service.records.create(
        Record(
            record_id=str(uuid4()),
            workspace_id=service.workspace_id,
            kind=kind,
            source_device_id="synthetic-test",
            occurred_at=instant,
            source_timezone="UTC",
            created_at=instant,
            body=body,
        )
    )
    return saved.record_id


@pytest.mark.asyncio
async def test_weekly_insight_api_skips_stored_extreme_future_record(tmp_path):
    app, service, token = weekly_app(tmp_path, datetime(2026, 12, 7, 12, tzinfo=UTC))
    save_weekly_record(service, "9999-12-31T23:59:59-05:00", "极远未来记录")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://127.0.0.1:5270",
    ) as client:
        response = await client.get(
            "/api/insights/weekly", headers={"Authorization": f"Bearer {token}"}
        )
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == body["previous_total"] == 0
    assert body["memory"] is None


@pytest.mark.asyncio
async def test_weekly_insight_api_counts_stored_records_around_local_monday(tmp_path):
    app, service, token = weekly_app(tmp_path, datetime(2024, 2, 4, 17, tzinfo=UTC))
    memory = save_weekly_record(service, "2024-01-21T16:00:00Z", "旧记录")
    save_weekly_record(service, "2024-02-04T15:59:59Z", "上周末")
    monday = save_weekly_record(service, "2024-02-04T16:00:00Z", "周一零点")
    latest = save_weekly_record(service, "2024-02-04T17:00:00Z", "合成指标", RecordKind.METRIC)
    save_weekly_record(service, "2024-02-04T17:00:01Z", "未来记录")

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:5270"
    ) as client:
        response = await client.get(
            "/api/insights/weekly",
            headers={"Authorization": f"Bearer {token}"},
            params={"offset_minutes": -480},
        )

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    body = response.json()
    assert body["week_start"] == "2024-02-05T00:00:00+08:00"
    assert body["week_end"] == "2024-02-12T00:00:00+08:00"
    assert (body["total"], body["previous_total"], body["delta"]) == (2, 1, 1)
    assert (body["active_days"], body["streak_days"]) == (1, 2)
    assert body["kinds"] == {
        "note": 1,
        "metric": 1,
        "audio": 0,
        "document": 0,
        "image": 0,
        "video": 0,
    }
    assert [item["record_id"] for item in body["highlights"]] == [latest, monday]
    assert body["memory"]["record_id"] == memory


@pytest.mark.parametrize("content_type", ["application/json", "multipart/form-data"])
@pytest.mark.asyncio
async def test_import_rejects_oversize_chunked_request(tmp_path, content_type):
    root = tmp_path / "workspace"
    application = runpy.run_path(str(ROOT / "apps/desktop/local_app.py"))
    token = "synthetic-session"
    service = KnowledgeService(root)
    app = application["create_app"](service, "test-child", token)
    boundary = "fixture-boundary"

    async def content():
        if content_type == "application/json":
            yield b'{"text":"'
        else:
            yield (
                f"--{boundary}\r\n"
                'Content-Disposition: form-data; name="file"; filename="fixture.txt"\r\n\r\n'
            ).encode()
        for _ in range(34):
            yield b"x" * (1024 * 1024)
        yield b'"}' if content_type == "application/json" else f"\r\n--{boundary}--\r\n".encode()

    header = (
        content_type
        if content_type == "application/json"
        else (f"{content_type}; boundary={boundary}")
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:5270"
    ) as client:
        response = await client.post(
            "/api/imports",
            content=content(),
            headers={
                "Content-Type": header,
                "Authorization": f"Bearer {token}",
            },
        )
    assert response.status_code == 413
    assert service.list_records() == []
