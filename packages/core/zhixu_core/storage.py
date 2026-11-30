from __future__ import annotations

import json
import os
import sqlite3
import unicodedata
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .records import (
    Confirmation,
    Conflict,
    Derivation,
    Evidence,
    NotFound,
    Record,
    RecordKind,
    RecordPatch,
    UnsupportedSchema,
)


class RecordStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name == "posix":
            self.path.parent.chmod(0o700)
        self._initialize()
        if os.name == "posix":
            self.path.chmod(0o600)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS records (
                    record_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    source_device_id TEXT NOT NULL,
                    external_source_key TEXT,
                    occurred_at TEXT NOT NULL,
                    source_timezone TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    body TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    schema_version INTEGER NOT NULL,
                    local_revision INTEGER NOT NULL,
                    revision INTEGER NOT NULL,
                    deleted INTEGER NOT NULL CHECK (deleted IN (0, 1))
                );
                CREATE UNIQUE INDEX IF NOT EXISTS records_external_source
                    ON records(workspace_id, source_device_id, external_source_key)
                    WHERE external_source_key IS NOT NULL;
                CREATE TABLE IF NOT EXISTS record_versions (
                    record_id TEXT NOT NULL REFERENCES records(record_id),
                    local_revision INTEGER NOT NULL,
                    body TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    deleted INTEGER NOT NULL CHECK (deleted IN (0, 1)),
                    saved_at TEXT NOT NULL,
                    PRIMARY KEY (record_id, local_revision)
                );
                CREATE TABLE IF NOT EXISTS assets (
                    sha256 TEXT PRIMARY KEY,
                    record_id TEXT NOT NULL REFERENCES records(record_id),
                    mime TEXT NOT NULL,
                    bytes INTEGER NOT NULL,
                    original_filename TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS derivations (
                    derivation_id TEXT PRIMARY KEY,
                    record_id TEXT NOT NULL REFERENCES records(record_id),
                    input_local_revision INTEGER NOT NULL,
                    input_sha256 TEXT NOT NULL,
                    task_type TEXT NOT NULL,
                    processor_version TEXT NOT NULL,
                    model_profile TEXT NOT NULL,
                    result TEXT NOT NULL,
                    evidence_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    schema_version INTEGER NOT NULL,
                    stale INTEGER NOT NULL CHECK (stale IN (0, 1))
                );
                CREATE TABLE IF NOT EXISTS confirmations (
                    confirmation_id TEXT PRIMARY KEY,
                    record_id TEXT NOT NULL REFERENCES records(record_id),
                    derivation_id TEXT NOT NULL REFERENCES derivations(derivation_id),
                    user_text TEXT NOT NULL,
                    snapshot TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    schema_version INTEGER NOT NULL
                );
                """
            )
            connection.execute(
                "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                (1, datetime.now(UTC).isoformat()),
            )

    @staticmethod
    def _validate_record(record: Record) -> None:
        if type(record.schema_version) is not int or record.schema_version != 1:
            raise UnsupportedSchema(f"unsupported record schema {record.schema_version}")
        if not isinstance(record.kind, RecordKind):
            raise ValueError("record kind must be a v1 RecordKind")
        for value, field in (
            (record.record_id, "record_id"),
            (record.workspace_id, "workspace_id"),
        ):
            try:
                UUID(value)
            except (AttributeError, TypeError, ValueError) as error:
                raise ValueError(f"{field} must be a UUID") from error
        if (
            not isinstance(record.source_device_id, str)
            or not 1 <= len(record.source_device_id) <= 128
            or any(unicodedata.category(char) == "Cc" for char in record.source_device_id)
        ):
            raise ValueError("source_device_id must contain 1-128 non-control characters")
        if record.external_source_key is not None:
            if not isinstance(record.external_source_key, str) or not record.external_source_key:
                raise ValueError("external_source_key must be a non-empty string when supplied")
            try:
                external_bytes = record.external_source_key.encode("utf-8")
            except UnicodeEncodeError as error:
                raise ValueError("external_source_key must be valid UTF-8") from error
            if len(external_bytes) > 256 or any(
                unicodedata.category(char) == "Cc" for char in record.external_source_key
            ):
                raise ValueError(
                    "external_source_key must be at most 256 UTF-8 bytes without controls"
                )
        if not isinstance(record.occurred_at, datetime) or not isinstance(
            record.created_at, datetime
        ):
            raise ValueError("record timestamps must be datetime values")
        if record.occurred_at.utcoffset() is None or record.created_at.utcoffset() is None:
            raise ValueError("record timestamps must include a UTC offset")
        if (
            not isinstance(record.source_timezone, str)
            or not 1 <= len(record.source_timezone) <= 64
        ):
            raise ValueError("source_timezone must contain 1-64 characters")
        try:
            ZoneInfo(record.source_timezone)
        except ZoneInfoNotFoundError as error:
            raise ValueError("source_timezone must be an IANA timezone") from error
        if not isinstance(record.body, str):
            raise ValueError("record body must be a string")
        if (
            not isinstance(record.tags, tuple)
            or any(not isinstance(tag, str) or len(tag) > 128 for tag in record.tags)
            or len(set(record.tags)) != len(record.tags)
        ):
            raise ValueError("record tags must be unique strings of at most 128 characters")
        if type(record.local_revision) is not int or type(record.revision) is not int:
            raise ValueError("record revisions must be integers")
        if record.local_revision < 1 or record.revision < 0:
            raise ValueError("record revisions are outside the v1 range")
        if not isinstance(record.deleted, bool):
            raise ValueError("record deleted flag must be boolean")

    @staticmethod
    def _record_from_row(row: sqlite3.Row) -> Record:
        return Record(
            record_id=row["record_id"],
            workspace_id=row["workspace_id"],
            kind=RecordKind(row["kind"]),
            source_device_id=row["source_device_id"],
            external_source_key=row["external_source_key"],
            occurred_at=datetime.fromisoformat(row["occurred_at"]),
            source_timezone=row["source_timezone"],
            created_at=datetime.fromisoformat(row["created_at"]),
            body=row["body"],
            tags=tuple(json.loads(row["tags_json"])),
            schema_version=row["schema_version"],
            local_revision=row["local_revision"],
            revision=row["revision"],
            deleted=bool(row["deleted"]),
        )

    @staticmethod
    def _same_record(left: Record, right: Record) -> bool:
        return asdict(left) == asdict(right)

    def create(self, record: Record) -> Record:
        self._validate_record(record)
        if record.local_revision != 1 or record.revision != 0:
            raise ValueError("new local records start at local_revision=1 and revision=0")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing_row = connection.execute(
                "SELECT * FROM records WHERE record_id = ?", (record.record_id,)
            ).fetchone()
            if existing_row is not None:
                existing = self._record_from_row(existing_row)
                if self._same_record(existing, record):
                    return existing
                raise Conflict(
                    "record_id already contains different content",
                    current_revision=existing.local_revision,
                )
            if record.external_source_key is not None:
                duplicate_row = connection.execute(
                    """
                    SELECT * FROM records
                    WHERE workspace_id = ? AND source_device_id = ? AND external_source_key = ?
                    """,
                    (
                        record.workspace_id,
                        record.source_device_id,
                        record.external_source_key,
                    ),
                ).fetchone()
                if duplicate_row is not None:
                    duplicate = self._record_from_row(duplicate_row)
                    if replace(duplicate, record_id=record.record_id) == record:
                        return duplicate
                    raise Conflict(
                        "external_source_key already contains different content",
                        current_revision=duplicate.local_revision,
                    )
            tags_json = json.dumps(list(record.tags), ensure_ascii=False, separators=(",", ":"))
            connection.execute(
                """
                INSERT INTO records(
                    record_id, workspace_id, kind, source_device_id, external_source_key,
                    occurred_at, source_timezone, created_at, body, tags_json,
                    schema_version, local_revision, revision, deleted
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.record_id,
                    record.workspace_id,
                    record.kind.value,
                    record.source_device_id,
                    record.external_source_key,
                    record.occurred_at.isoformat(),
                    record.source_timezone,
                    record.created_at.isoformat(),
                    record.body,
                    tags_json,
                    record.schema_version,
                    record.local_revision,
                    record.revision,
                    int(record.deleted),
                ),
            )
            connection.execute(
                """
                INSERT INTO record_versions(
                    record_id, local_revision, body, tags_json, deleted, saved_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    record.record_id,
                    record.local_revision,
                    record.body,
                    tags_json,
                    int(record.deleted),
                    datetime.now(UTC).isoformat(),
                ),
            )
        return record

    def get(self, record_id: str) -> Record:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM records WHERE record_id = ?", (record_id,)
            ).fetchone()
        if row is None:
            raise NotFound(f"record {record_id} was not found")
        return self._record_from_row(row)

    def find_external_record_id(
        self, workspace_id: str, source_device_id: str, external_source_key: str
    ) -> str | None:
        """Return only stable identity for a write-only connector retry."""
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT record_id FROM records
                WHERE workspace_id = ? AND source_device_id = ? AND external_source_key = ?
                """,
                (workspace_id, source_device_id, external_source_key),
            ).fetchone()
        return None if row is None else str(row["record_id"])

    def update(self, record_id: str, expected_revision: int, patch: RecordPatch) -> Record:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM records WHERE record_id = ?", (record_id,)
            ).fetchone()
            if row is None:
                raise NotFound(f"record {record_id} was not found")
            current = self._record_from_row(row)
            if current.local_revision != expected_revision:
                raise Conflict(
                    "record changed after the caller read it",
                    current_revision=current.local_revision,
                )
            updated = replace(
                current,
                body=current.body if patch.body is None else patch.body,
                tags=current.tags if patch.tags is None else tuple(patch.tags),
                deleted=current.deleted if patch.deleted is None else patch.deleted,
                local_revision=current.local_revision + 1,
            )
            tags_json = json.dumps(list(updated.tags), ensure_ascii=False, separators=(",", ":"))
            connection.execute(
                """
                UPDATE records
                SET body = ?, tags_json = ?, deleted = ?, local_revision = ?
                WHERE record_id = ?
                """,
                (
                    updated.body,
                    tags_json,
                    int(updated.deleted),
                    updated.local_revision,
                    updated.record_id,
                ),
            )
            connection.execute(
                """
                INSERT INTO record_versions(
                    record_id, local_revision, body, tags_json, deleted, saved_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    updated.record_id,
                    updated.local_revision,
                    updated.body,
                    tags_json,
                    int(updated.deleted),
                    datetime.now(UTC).isoformat(),
                ),
            )
        return updated

    def add_derivation(self, value: Derivation) -> Derivation:
        if value.schema_version != 1:
            raise UnsupportedSchema(f"unsupported derivation schema {value.schema_version}")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            record_row = connection.execute(
                "SELECT * FROM records WHERE record_id = ?", (value.record_id,)
            ).fetchone()
            if record_row is None:
                raise NotFound(f"record {value.record_id} was not found")
            existing_row = connection.execute(
                "SELECT * FROM derivations WHERE derivation_id = ?", (value.derivation_id,)
            ).fetchone()
            current = self._record_from_row(record_row)
            persisted = replace(
                value,
                stale=(value.input_local_revision != current.local_revision or current.deleted),
            )
            evidence_json = json.dumps(
                [asdict(item) for item in persisted.evidence],
                ensure_ascii=False,
                separators=(",", ":"),
            )
            if existing_row is not None:
                existing = self._derivation_from_row(existing_row)
                if existing == persisted:
                    return existing
                raise Conflict("derivation_id already contains different content")
            connection.execute(
                """
                INSERT INTO derivations(
                    derivation_id, record_id, input_local_revision, input_sha256,
                    task_type, processor_version, model_profile, result, evidence_json,
                    created_at, schema_version, stale
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    persisted.derivation_id,
                    persisted.record_id,
                    persisted.input_local_revision,
                    persisted.input_sha256,
                    persisted.task_type,
                    persisted.processor_version,
                    persisted.model_profile,
                    persisted.result,
                    evidence_json,
                    persisted.created_at.isoformat(),
                    persisted.schema_version,
                    int(persisted.stale),
                ),
            )
        return persisted

    @staticmethod
    def _derivation_from_row(row: sqlite3.Row) -> Derivation:
        return Derivation(
            derivation_id=row["derivation_id"],
            record_id=row["record_id"],
            input_local_revision=row["input_local_revision"],
            input_sha256=row["input_sha256"],
            task_type=row["task_type"],
            processor_version=row["processor_version"],
            model_profile=row["model_profile"],
            result=row["result"],
            evidence=tuple(Evidence(**item) for item in json.loads(row["evidence_json"])),
            created_at=datetime.fromisoformat(row["created_at"]),
            schema_version=row["schema_version"],
            stale=bool(row["stale"]),
        )

    def confirm(self, record_id: str, derivation_id: str, user_text: str) -> Confirmation:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            record = connection.execute(
                "SELECT record_id FROM records WHERE record_id = ?", (record_id,)
            ).fetchone()
            if record is None:
                raise NotFound(f"record {record_id} was not found")
            derivation = connection.execute(
                "SELECT * FROM derivations WHERE derivation_id = ?", (derivation_id,)
            ).fetchone()
            if derivation is None or derivation["record_id"] != record_id:
                raise NotFound(f"derivation {derivation_id} was not found for record {record_id}")
            confirmation = Confirmation(
                confirmation_id=str(uuid4()),
                record_id=record_id,
                derivation_id=derivation_id,
                user_text=user_text,
                snapshot=derivation["result"],
                created_at=datetime.now(UTC),
            )
            connection.execute(
                """
                INSERT INTO confirmations(
                    confirmation_id, record_id, derivation_id, user_text,
                    snapshot, created_at, schema_version
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    confirmation.confirmation_id,
                    confirmation.record_id,
                    confirmation.derivation_id,
                    confirmation.user_text,
                    confirmation.snapshot,
                    confirmation.created_at.isoformat(),
                    confirmation.schema_version,
                ),
            )
        return confirmation

    def get_confirmation(self, confirmation_id: str) -> Confirmation:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM confirmations WHERE confirmation_id = ?", (confirmation_id,)
            ).fetchone()
        if row is None:
            raise NotFound(f"confirmation {confirmation_id} was not found")
        return Confirmation(
            confirmation_id=row["confirmation_id"],
            record_id=row["record_id"],
            derivation_id=row["derivation_id"],
            user_text=row["user_text"],
            snapshot=row["snapshot"],
            created_at=datetime.fromisoformat(row["created_at"]),
            schema_version=row["schema_version"],
        )

    def count_records(self) -> int:
        with self._connect() as connection:
            row = connection.execute("SELECT COUNT(*) AS count FROM records").fetchone()
        return int(row["count"])
