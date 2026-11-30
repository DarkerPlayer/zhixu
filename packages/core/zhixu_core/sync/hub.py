from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path
from uuid import UUID, uuid4


class HubChanged(RuntimeError):
    def __init__(self, current_epoch: str) -> None:
        super().__init__("hub_changed")
        self.current_epoch = current_epoch


class ResyncRequired(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class Change:
    op_id: str
    record_id: str
    base_revision: int
    operation: str
    payload: dict[str, object]
    previous_op_id: str | None = None
    schema_version: int = 1

    def __post_init__(self) -> None:
        if self.schema_version != 1:
            raise ValueError("unsupported change schema")
        UUID(self.op_id)
        UUID(self.record_id)
        if self.previous_op_id is not None:
            UUID(self.previous_op_id)
        if self.base_revision < 0:
            raise ValueError("base_revision must be non-negative")
        if self.operation not in {"create", "update", "delete", "restore", "confirm", "derive"}:
            raise ValueError("unsupported change operation")


@dataclass(frozen=True, slots=True)
class Receipt:
    op_id: str
    status: str
    revision: int
    seq: int
    error: str | None = None


@dataclass(frozen=True, slots=True)
class AppliedChange:
    seq: int
    revision: int
    change: Change


class SyncHub:
    def __init__(self, path: Path, *, hub_epoch: str | None = None) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize(hub_epoch)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    def _initialize(self, requested_epoch: str | None) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS sync_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sync_records (
                    record_id TEXT PRIMARY KEY,
                    revision INTEGER NOT NULL,
                    deleted INTEGER NOT NULL CHECK(deleted IN (0, 1))
                );
                CREATE TABLE IF NOT EXISTS sync_changes (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    op_id TEXT NOT NULL UNIQUE,
                    record_id TEXT NOT NULL,
                    base_revision INTEGER NOT NULL,
                    revision INTEGER NOT NULL,
                    operation TEXT NOT NULL,
                    previous_op_id TEXT,
                    payload_json TEXT NOT NULL,
                    schema_version INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sync_receipts (
                    op_id TEXT PRIMARY KEY,
                    payload_digest TEXT NOT NULL,
                    status TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    seq INTEGER NOT NULL,
                    error TEXT
                );
                """
            )
            existing = connection.execute(
                "SELECT value FROM sync_meta WHERE key = 'hub_epoch'"
            ).fetchone()
            if existing is None:
                connection.execute(
                    "INSERT INTO sync_meta(key, value) VALUES ('hub_epoch', ?)",
                    (requested_epoch or str(uuid4()),),
                )
            connection.execute(
                "INSERT OR IGNORE INTO sync_meta(key, value) VALUES ('cursor_floor', '0')"
            )

    @property
    def hub_epoch(self) -> str:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT value FROM sync_meta WHERE key = 'hub_epoch'"
            ).fetchone()
        return str(row["value"])

    def _check_epoch(self, supplied: str) -> None:
        current = self.hub_epoch
        if supplied != current:
            raise HubChanged(current)

    @staticmethod
    def _digest(change: Change) -> str:
        encoded = json.dumps(
            asdict(change), ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    @staticmethod
    def _receipt(row: sqlite3.Row) -> Receipt:
        return Receipt(
            op_id=row["op_id"],
            status=row["status"],
            revision=row["revision"],
            seq=row["seq"],
            error=row["error"],
        )

    def push(self, change: Change, *, hub_epoch: str) -> Receipt:
        self._check_epoch(hub_epoch)
        digest = self._digest(change)
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            known = connection.execute(
                "SELECT * FROM sync_receipts WHERE op_id = ?", (change.op_id,)
            ).fetchone()
            if known is not None:
                if known["payload_digest"] == digest:
                    return self._receipt(known)
                record = connection.execute(
                    "SELECT revision FROM sync_records WHERE record_id = ?", (change.record_id,)
                ).fetchone()
                return Receipt(
                    op_id=change.op_id,
                    status="conflict",
                    revision=0 if record is None else int(record["revision"]),
                    seq=int(known["seq"]),
                    error="op_id_reused",
                )

            current = connection.execute(
                "SELECT * FROM sync_records WHERE record_id = ?", (change.record_id,)
            ).fetchone()
            current_revision = 0 if current is None else int(current["revision"])
            error: str | None = None
            if current is None:
                if change.operation != "create" or change.base_revision != 0:
                    error = "base_revision_conflict"
            elif change.operation == "create" or change.base_revision != current_revision:
                error = "base_revision_conflict"
            elif bool(current["deleted"]) and change.operation not in {"restore", "derive"}:
                error = "record_deleted"

            if error is not None:
                connection.execute(
                    """
                    INSERT INTO sync_receipts(
                        op_id, payload_digest, status, revision, seq, error
                    ) VALUES (?, ?, 'conflict', ?, 0, ?)
                    """,
                    (change.op_id, digest, current_revision, error),
                )
                return Receipt(change.op_id, "conflict", current_revision, 0, error)

            revision = current_revision + 1
            deleted = change.operation == "delete"
            if current is None:
                connection.execute(
                    "INSERT INTO sync_records(record_id, revision, deleted) VALUES (?, ?, ?)",
                    (change.record_id, revision, int(deleted)),
                )
            else:
                if change.operation == "derive":
                    deleted = bool(current["deleted"])
                connection.execute(
                    "UPDATE sync_records SET revision = ?, deleted = ? WHERE record_id = ?",
                    (revision, int(deleted), change.record_id),
                )
            payload_json = json.dumps(
                change.payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            )
            cursor = connection.execute(
                """
                INSERT INTO sync_changes(
                    op_id, record_id, base_revision, revision, operation,
                    previous_op_id, payload_json, schema_version
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    change.op_id,
                    change.record_id,
                    change.base_revision,
                    revision,
                    change.operation,
                    change.previous_op_id,
                    payload_json,
                    change.schema_version,
                ),
            )
            seq = int(cursor.lastrowid)
            connection.execute(
                """
                INSERT INTO sync_receipts(
                    op_id, payload_digest, status, revision, seq, error
                ) VALUES (?, ?, 'applied', ?, ?, NULL)
                """,
                (change.op_id, digest, revision, seq),
            )
        return Receipt(change.op_id, "applied", revision, seq)

    def pull(self, *, after_seq: int, limit: int, hub_epoch: str) -> list[AppliedChange]:
        self._check_epoch(hub_epoch)
        if limit < 1 or limit > 1000:
            raise ValueError("limit must be between 1 and 1000")
        with self._connect() as connection:
            floor = int(
                connection.execute(
                    "SELECT value FROM sync_meta WHERE key = 'cursor_floor'"
                ).fetchone()["value"]
            )
            if after_seq < floor:
                raise ResyncRequired("resync_required")
            rows = connection.execute(
                "SELECT * FROM sync_changes WHERE seq > ? ORDER BY seq LIMIT ?",
                (after_seq, limit),
            ).fetchall()
        return [
            AppliedChange(
                seq=int(row["seq"]),
                revision=int(row["revision"]),
                change=Change(
                    op_id=row["op_id"],
                    record_id=row["record_id"],
                    base_revision=int(row["base_revision"]),
                    operation=row["operation"],
                    payload=json.loads(row["payload_json"]),
                    previous_op_id=row["previous_op_id"],
                    schema_version=int(row["schema_version"]),
                ),
            )
            for row in rows
        ]

    def expire_through(self, seq: int) -> None:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("DELETE FROM sync_changes WHERE seq <= ?", (seq,))
            connection.execute(
                """
                UPDATE sync_meta SET value = ?
                WHERE key = 'cursor_floor' AND CAST(value AS INTEGER) < ?
                """,
                (str(seq), seq),
            )

    def rotate_epoch(self, new_epoch: str) -> None:
        if not new_epoch:
            raise ValueError("hub epoch must not be empty")
        with self._connect() as connection:
            connection.execute(
                "UPDATE sync_meta SET value = ? WHERE key = 'hub_epoch'", (new_epoch,)
            )

    def current_revision(self, record_id: str) -> int:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT revision FROM sync_records WHERE record_id = ?", (record_id,)
            ).fetchone()
        return 0 if row is None else int(row["revision"])

    def is_deleted(self, record_id: str) -> bool:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT deleted FROM sync_records WHERE record_id = ?", (record_id,)
            ).fetchone()
        return False if row is None else bool(row["deleted"])

    def change_count(self) -> int:
        with self._connect() as connection:
            row = connection.execute("SELECT COUNT(*) AS count FROM sync_changes").fetchone()
        return int(row["count"])
