from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4


class StaleFence(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class JobRequest:
    record_id: str
    input_revision: int
    task_type: str
    profile_digest: str


@dataclass(frozen=True, slots=True)
class Job:
    job_id: str
    request: JobRequest
    status: str


@dataclass(frozen=True, slots=True)
class Lease:
    job_id: str
    worker_id: str
    fence: int
    lease_until: datetime
    request: JobRequest


@dataclass(frozen=True, slots=True)
class FinishedJob:
    job_id: str
    status: str
    result: dict[str, object]
    stale: bool


class JobScheduler:
    def __init__(self, path: Path, *, lease_seconds: int = 120) -> None:
        if lease_seconds < 1:
            raise ValueError("lease_seconds must be positive")
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lease_seconds = lease_seconds
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS processing_jobs (
                    job_id TEXT PRIMARY KEY,
                    record_id TEXT NOT NULL,
                    input_revision INTEGER NOT NULL,
                    task_type TEXT NOT NULL,
                    profile_digest TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempt INTEGER NOT NULL,
                    worker_id TEXT,
                    lease_until TEXT,
                    fence INTEGER NOT NULL,
                    result_json TEXT,
                    stale INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(record_id, input_revision, task_type, profile_digest)
                );
                """
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    @staticmethod
    def _request(row: sqlite3.Row) -> JobRequest:
        return JobRequest(
            record_id=row["record_id"],
            input_revision=int(row["input_revision"]),
            task_type=row["task_type"],
            profile_digest=row["profile_digest"],
        )

    def submit(self, request: JobRequest) -> Job:
        if request.input_revision < 1:
            raise ValueError("input_revision must be positive")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                """
                SELECT * FROM processing_jobs
                WHERE record_id = ? AND input_revision = ?
                  AND task_type = ? AND profile_digest = ?
                """,
                (
                    request.record_id,
                    request.input_revision,
                    request.task_type,
                    request.profile_digest,
                ),
            ).fetchone()
            if existing is not None:
                return Job(existing["job_id"], self._request(existing), existing["status"])
            job_id = str(uuid4())
            connection.execute(
                """
                INSERT INTO processing_jobs(
                    job_id, record_id, input_revision, task_type, profile_digest,
                    status, attempt, fence
                ) VALUES (?, ?, ?, ?, ?, 'queued', 0, 0)
                """,
                (
                    job_id,
                    request.record_id,
                    request.input_revision,
                    request.task_type,
                    request.profile_digest,
                ),
            )
        return Job(job_id, request, "queued")

    def get(self, job_id: str) -> Job:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM processing_jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
        if row is None:
            raise KeyError(job_id)
        return Job(row["job_id"], self._request(row), row["status"])

    def claim(
        self, worker_id: str, capabilities: set[str], *, now: datetime | None = None
    ) -> Lease | None:
        if not capabilities:
            return None
        now = now or datetime.now(UTC)
        placeholders = ",".join("?" for _ in capabilities)
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                f"""
                SELECT * FROM processing_jobs
                WHERE task_type IN ({placeholders})
                  AND (
                    status = 'queued'
                    OR (status = 'running' AND lease_until < ?)
                  )
                ORDER BY rowid
                LIMIT 1
                """,
                (*sorted(capabilities), now.isoformat()),
            ).fetchone()
            if row is None:
                return None
            fence = int(row["fence"]) + 1
            lease_until = now + timedelta(seconds=self.lease_seconds)
            connection.execute(
                """
                UPDATE processing_jobs
                SET status = 'running', attempt = attempt + 1, worker_id = ?,
                    lease_until = ?, fence = ?
                WHERE job_id = ?
                """,
                (worker_id, lease_until.isoformat(), fence, row["job_id"]),
            )
        return Lease(row["job_id"], worker_id, fence, lease_until, self._request(row))

    def finish(
        self,
        job_id: str,
        fence: int,
        result: dict[str, object],
        *,
        current_revision: int,
    ) -> FinishedJob:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM processing_jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
            if row is None or row["status"] != "running" or int(row["fence"]) != fence:
                raise StaleFence("stale worker fence")
            stale = int(row["input_revision"]) != current_revision
            connection.execute(
                """
                UPDATE processing_jobs
                SET status = 'succeeded', result_json = ?, stale = ?, lease_until = NULL
                WHERE job_id = ?
                """,
                (
                    json.dumps(result, ensure_ascii=False, sort_keys=True),
                    int(stale),
                    job_id,
                ),
            )
        return FinishedJob(job_id, "succeeded", result, stale)

    def count_jobs(self) -> int:
        with self._connect() as connection:
            row = connection.execute("SELECT COUNT(*) AS count FROM processing_jobs").fetchone()
        return int(row["count"])
