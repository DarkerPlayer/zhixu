import json
from pathlib import Path

import httpx
import pytest
from jsonschema import Draft202012Validator, FormatChecker
from zhixu_client import ProtocolVersionError, ZhixuClient, validate_external_id, write_bundle

ROOT = Path(__file__).resolve().parents[2]
CONTRACTS = ROOT / "packages" / "contracts"


def fixture_record():
    return json.loads((CONTRACTS / "fixtures/record.note.json").read_text())


def validate(kind, value):
    schema = json.loads((CONTRACTS / f"schemas/{kind}.schema.json").read_text())
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(value)


@pytest.mark.parametrize("invalid", ["", "a" * 257, "汉" * 86, "a\n", "a\x85", "\ud800"])
def test_validate_external_id_rejects_invalid_utf8_lengths_and_controls(invalid):
    with pytest.raises(ValueError, match="external_id"):
        validate_external_id(invalid)


def test_validate_external_id_uses_bytes_without_changing_identity():
    value = "汉" * 85 + "a"
    assert validate_external_id(value) == value


def test_http_client_preserves_capture_key_and_maps_commands():
    source = fixture_record()
    captured = {}
    calls = []
    request_job = {
        "record_id": source["record_id"],
        "input_revision": 1,
        "task_type": "extract",
        "profile_digest": "text-v1",
    }

    def handle(request):
        calls.append(request.url.path)
        assert request.headers["Authorization"] == "Bearer synthetic"
        if request.url.path == "/v1/capabilities":
            return httpx.Response(
                200,
                json={"schema_version": 1, "node_id": "demo", "roles": ["local"], "features": []},
            )
        if request.url.path == "/v1/records/capture":
            body = json.loads(request.content)
            validate("record", body["record"])
            key = body["idempotency_key"]
            assert key == "device-event-1"
            return httpx.Response(200, json=captured.setdefault(key, body["record"]))
        if request.url.path == "/v1/search":
            assert request.url.params["q"] == "测试"
            return httpx.Response(200, json={"hits": []})
        if request.url.path == "/v1/evidence/demo-id":
            return httpx.Response(409, json={"detail": "stale citation"})
        assert request.url.path == "/v1/jobs"
        assert json.loads(request.content) == request_job
        return httpx.Response(
            200,
            json={
                **request_job,
                "schema_version": 1,
                "job_id": source["record_id"],
                "status": "queued",
                "attempt": 0,
            },
        )

    with ZhixuClient(
        "https://example.test", "synthetic", transport=httpx.MockTransport(handle)
    ) as client:
        validate("capabilities", client.capabilities())
        first = client.capture(source, [], "device-event-1")
        assert client.capture(source, [], "device-event-1") == first
        assert client.search("测试") == {"hits": []}
        with pytest.raises(httpx.HTTPStatusError) as error:
            client.read_evidence("demo-id")
        assert error.value.response.status_code == 409
        validate("job", client.submit_job(request_job))

    assert len(calls) == 6


def test_incompatible_capabilities_report_supported_version():
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"schema_version": 9}))
    with (
        ZhixuClient("https://example.test", transport=transport) as client,
        pytest.raises(ProtocolVersionError, match="9.*1"),
    ):
        client.capabilities()


def test_offline_bundle_returns_same_record_for_duplicate_connector_event(tmp_path):
    import zipfile

    path = tmp_path / "capture.zhixu"
    first = fixture_record()
    second = {**first, "record_id": "2a87cb89-39e5-4b40-a305-6690910d2666"}
    write_bundle([first, second], [], path)
    with zipfile.ZipFile(path) as archive:
        payload = json.loads(archive.read("manifest.json"))
        records = json.loads(archive.read("records.json"))
    assert payload["schema_version"] == 1
    assert len(records) == 1
    validate("record", records[0])
    assert records[0] == first


def test_bundle_verifies_members_and_retains_original_when_replacement_fails(tmp_path):
    import hashlib
    import zipfile

    from zhixu_client import BundleAsset

    path = tmp_path / "bundle.zhixu"
    original = fixture_record()
    repeated = {**original, "record_id": "2a87cb89-39e5-4b40-a305-6690910d2666"}
    attachment = BundleAsset(original["record_id"], "text/plain", "sample.txt", b"synthetic")
    write_bundle([original, repeated, repeated], [attachment], path)
    saved = path.read_bytes()
    with zipfile.ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        metadata = json.loads(archive.read("assets.json"))[0]
        validate("asset", metadata)
        assert archive.read(f"assets/{metadata['sha256']}") == attachment.data
        for name, info in manifest["files"].items():
            data = archive.read(name)
            assert info == {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    invalid = BundleAsset(original["record_id"], "text/plain", "../other.txt", b"synthetic")
    with pytest.raises(ValueError, match="filename"):
        write_bundle([original], [invalid], path)
    assert path.read_bytes() == saved


def test_bundle_rejects_conflicting_external_event(tmp_path):
    original = fixture_record()
    conflicting = {
        **original,
        "record_id": "2a87cb89-39e5-4b40-a305-6690910d2666",
        "body": "不同内容",
    }
    dest = tmp_path / "capture.zhixu"
    with pytest.raises(ValueError, match="external.*different content"):
        write_bundle([original, conflicting], [], dest)
    assert not dest.exists()


def test_bundle_merges_alias_attachments_and_deduplicates_hashes(tmp_path):
    import zipfile

    from zhixu_client import BundleAsset

    original = fixture_record()
    alias = {**original, "record_id": "2a87cb89-39e5-4b40-a305-6690910d2666"}
    original_file = BundleAsset(original["record_id"], "text/plain", "first.txt", b"first")
    alias_duplicate = BundleAsset(alias["record_id"], "text/plain", "first.txt", b"first")
    alias_new = BundleAsset(alias["record_id"], "text/plain", "next.txt", b"new")
    dest = tmp_path / "capture.zhixu"
    write_bundle([original, alias], [original_file, alias_duplicate, alias_new], dest)
    with zipfile.ZipFile(dest) as archive:
        attachments = json.loads(archive.read("assets.json"))
        records = json.loads(archive.read("records.json"))
        assert records == [original]
        assert len(attachments) == 2
        assert {item["record_id"] for item in attachments} == {original["record_id"]}
        blobs = [name for name in archive.namelist() if name.startswith("assets/")]
        assert len(blobs) == 2
        assert {archive.read(blob) for blob in blobs} == {b"first", b"new"}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("kind", "arbitrary"),
        ("record_id", "not-a-uuid"),
        ("record_id", "11111111111141118111111111111111"),
        ("workspace_id", "aaaaaaaaaaaa4aaa8aaaaaaaaaaaaaaa"),
        ("occurred_at", "2026-11-30 01:30:00"),
        ("created_at", "2026-11-30T01:31:00"),
        ("created_at", "2026-11-30T01:31:00+99:00"),
        ("source_timezone", "Not/AZone"),
        ("local_revision", True),
        ("local_revision", 2),
        ("revision", -1),
        ("revision", True),
    ],
)
def test_bundle_validates_v1_fields_and_refuses_missing_history(tmp_path, field, value):
    dest = tmp_path / "invalid.zhixu"
    with pytest.raises(ValueError, match=field):
        write_bundle([{**fixture_record(), field: value}], [], dest)
    assert not dest.exists()
