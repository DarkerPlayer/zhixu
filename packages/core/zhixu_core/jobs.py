from dataclasses import dataclass
from sqlite3 import Connection, Row
from uuid import UUID, uuid5

from .records import NotFound


@dataclass(frozen=True, slots=True)
class Job:
    job_id: str
    record_id: str
    input_revision: int
    task_type: str
    profile_digest: str
    status: str
    attempt: int
    lease_until: str | None = None
    fence: int = 0
    error: str | None = None
    schema_version: int = 1


def initialize(connection: Connection) -> None:
    connection.execute("""
        CREATE TABLE IF NOT EXISTS local_jobs (
            job_id TEXT PRIMARY KEY,
            record_id TEXT NOT NULL REFERENCES records(record_id),
            input_revision INTEGER NOT NULL,
            task_type TEXT NOT NULL,
            profile_digest TEXT NOT NULL,
            status TEXT NOT NULL,
            attempt INTEGER NOT NULL,
            error TEXT
        )
    """)


def save_outcome(
    connection: Connection, record_id: str, task_type: str, status: str, error: str | None = None
) -> str:
    profile = "desktop-import-v1"
    job_id = str(uuid5(UUID(record_id), f"1:{task_type}:{profile}"))
    connection.execute(
        """
        INSERT OR IGNORE INTO local_jobs(
            job_id, record_id, input_revision, task_type, profile_digest, status, attempt, error
        ) VALUES (?, ?, 1, ?, ?, ?, ?, ?)
        """,
        (job_id, record_id, task_type, profile, status, int(status != "blocked"), error),
    )
    return job_id


def get(connection: Connection, job_id: str) -> Job:
    row = connection.execute("SELECT * FROM local_jobs WHERE job_id = ?", (job_id,)).fetchone()
    if row is None:
        raise NotFound(f"job {job_id} was not found")
    return from_row(row)


def from_row(row: Row) -> Job:
    return Job(**dict(row))
