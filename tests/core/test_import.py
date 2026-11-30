from hashlib import sha256

import pytest


def test_note_is_durable_and_retries_by_external_key(tmp_path):
    from zhixu_core.ingest import ImportRequest, KnowledgeService

    service = KnowledgeService(tmp_path)
    request = ImportRequest(text="Synthetic field note", external_source_key="note-001")
    job_id = service.ingest(request)

    reopened = KnowledgeService(tmp_path)
    assert reopened.ingest(request) == job_id
    job = reopened.get_job(job_id)
    assert job.status == "succeeded"
    assert [record.body for record in reopened.list_records()] == ["Synthetic field note"]


def test_file_is_copied_under_its_digest_before_source_is_removed(tmp_path):
    from zhixu_core.ingest import ImportRequest, KnowledgeService

    source = tmp_path / "field.txt"
    source.write_bytes(b"sample cedar")
    service = KnowledgeService(tmp_path / "workspace")
    job_id = service.ingest(ImportRequest(path=source))
    source.unlink()

    reopened = KnowledgeService(tmp_path / "workspace")
    record_id = reopened.get_job(job_id).record_id
    asset = reopened.get_asset(record_id)
    assert asset.original_filename == "field.txt"
    assert asset.sha256 == sha256(b"sample cedar").hexdigest()
    assert reopened.read_asset(record_id) == b"sample cedar"
    assert reopened.records.get(record_id).body == "sample cedar"


@pytest.mark.parametrize(
    ("filename", "raw_bytes", "status"),
    [("broken.txt", b"\xff\xfe", "failed"), ("original.pdf", b"%PDF synthetic", "blocked")],
)
def test_unreadable_files_keep_original_bytes_without_inventing_text(
    tmp_path, filename, raw_bytes, status
):
    from zhixu_core.ingest import ImportRequest, KnowledgeService

    service = KnowledgeService(tmp_path)
    job_id = service.ingest(ImportRequest(filename=filename, data=raw_bytes))
    record_id = service.get_job(job_id).record_id

    reopened = KnowledgeService(tmp_path)
    assert reopened.read_asset(record_id) == raw_bytes
    assert reopened.records.get(record_id).body == ""
    (parse_job,) = [job for job in reopened.list_jobs() if job.task_type == "parse"]
    assert parse_job.status == status
    assert parse_job.error


def test_distinct_file_names_can_reference_deduplicated_original(tmp_path):
    from zhixu_core.ingest import ImportRequest, KnowledgeService

    service = KnowledgeService(tmp_path)
    first = ImportRequest(filename="a.txt", data=b"same original")
    second = ImportRequest(filename="b.txt", data=b"same original")
    first_job = service.ingest(first)
    second_job = service.ingest(second)

    assert service.ingest(first) == first_job
    assert first_job != second_job
    first_asset = service.get_asset(service.get_job(first_job).record_id)
    second_asset = service.get_asset(service.get_job(second_job).record_id)
    assert (first_asset.original_filename, second_asset.original_filename) == ("a.txt", "b.txt")
    assert first_asset.sha256 == second_asset.sha256


def test_failed_file_copy_does_not_create_record_or_job(tmp_path):
    from zhixu_core.ingest import ImportRequest, KnowledgeService

    service = KnowledgeService(tmp_path / "workspace")
    with pytest.raises(FileNotFoundError):
        service.ingest(ImportRequest(path=tmp_path / "missing.txt"))
    assert service.list_records() == []
    assert service.list_jobs() == []


def test_external_source_key_rejects_changed_note_body(tmp_path):
    from zhixu_core.ingest import ImportRequest, KnowledgeService
    from zhixu_core.records import Conflict

    service = KnowledgeService(tmp_path)
    service.ingest(ImportRequest(text="First source text", external_source_key="same"))
    with pytest.raises(Conflict):
        service.ingest(ImportRequest(text="Different source text", external_source_key="same"))


def test_unexpected_parser_failure_keeps_original_record_and_failed_job(tmp_path, monkeypatch):
    from zhixu_core.ingest import ImportRequest, KnowledgeService

    def broken_parse(self, asset):
        raise RuntimeError("synthetic parser crash")

    monkeypatch.setattr(KnowledgeService, "_parse_text", broken_parse)
    service = KnowledgeService(tmp_path)
    job_id = service.ingest(ImportRequest(filename="sample.txt", data=b"cedar original"))
    reopened = KnowledgeService(tmp_path)
    record_id = reopened.get_job(job_id).record_id
    assert reopened.read_asset(record_id) == b"cedar original"
    assert reopened.records.get(record_id).body == ""
    assert [job.status for job in reopened.list_jobs() if job.task_type == "parse"] == ["failed"]


@pytest.mark.parametrize("file_import", [False, True])
def test_startup_recovers_interrupted_import_and_anonymous_retry(
    tmp_path, monkeypatch, file_import
):
    from zhixu_core import jobs
    from zhixu_core.ingest import ImportRequest, KnowledgeService

    service = KnowledgeService(tmp_path)
    request = (
        ImportRequest(filename="sample.txt", data=b"saved sample body")
        if file_import
        else ImportRequest(text="saved sample body")
    )

    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        patch.setattr(jobs, "save_outcome", interrupted)
        service.ingest(request)

    reopened = KnowledgeService(tmp_path)
    (completed,) = [job for job in reopened.list_jobs() if job.task_type == "import"]
    assert reopened.ingest(request) == completed.job_id
    assert [record.body for record in reopened.list_records()] == ["saved sample body"]
    if file_import:
        assert reopened.read_asset(completed.record_id) == b"saved sample body"
        assert [job.status for job in reopened.list_jobs() if job.task_type == "parse"] == [
            "succeeded",
        ]
