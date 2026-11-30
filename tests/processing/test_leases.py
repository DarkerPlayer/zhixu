from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from zhixu_core.processing import JobRequest, JobScheduler, StaleFence

NOW = datetime(2026, 11, 30, 2, 0, tzinfo=UTC)


def request() -> JobRequest:
    return JobRequest(
        record_id="11111111-1111-4111-8111-111111111111",
        input_revision=1,
        task_type="asr",
        profile_digest="cpu-fixture",
    )


def test_same_input_and_profile_submit_only_one_job(tmp_path) -> None:
    """Retrying job submission must not run expensive inference twice."""

    scheduler = JobScheduler(tmp_path / "jobs.db")

    first = scheduler.submit(request())
    repeated = scheduler.submit(request())

    assert repeated.job_id == first.job_id
    assert scheduler.count_jobs() == 1


def test_expired_lease_gets_new_fence_and_rejects_late_worker(tmp_path) -> None:
    """A timed-out worker must not overwrite the result from its replacement."""

    scheduler = JobScheduler(tmp_path / "jobs.db", lease_seconds=120)
    job = scheduler.submit(request())
    first = scheduler.claim("worker-a", {"asr"}, now=NOW)
    second = scheduler.claim("worker-b", {"asr"}, now=NOW + timedelta(seconds=121))

    assert first is not None and second is not None
    assert first.job_id == job.job_id == second.job_id
    assert second.fence > first.fence
    with pytest.raises(StaleFence):
        scheduler.finish(first.job_id, first.fence, {"text": "late"}, current_revision=1)
    finished = scheduler.finish(
        second.job_id, second.fence, {"text": "current"}, current_revision=1
    )
    assert finished.status == "succeeded"
    assert finished.stale is False


def test_result_for_changed_input_is_history_not_current(tmp_path) -> None:
    """A model result arriving after a user edit must be marked stale."""

    scheduler = JobScheduler(tmp_path / "jobs.db")
    job = scheduler.submit(request())
    lease = scheduler.claim("worker-a", {"asr"}, now=NOW)
    assert lease is not None

    finished = scheduler.finish(job.job_id, lease.fence, {"text": "old"}, current_revision=2)

    assert finished.status == "succeeded"
    assert finished.stale is True
