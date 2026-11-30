from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from .hub import Change, Receipt


class FrozenChange(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class PendingChange:
    op_id: str
    record_id: str
    previous_op_id: str | None
    base_revision: int | None
    operation: str
    payload: dict[str, object]
    state: str

    def as_change(self) -> Change:
        if self.base_revision is None:
            raise ValueError("change has not received a coordinator base revision")
        return Change(
            op_id=self.op_id,
            record_id=self.record_id,
            previous_op_id=self.previous_op_id,
            base_revision=self.base_revision,
            operation=self.operation,
            payload=self.payload,
        )


class Outbox:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS sync_outbox (
                    ordering INTEGER PRIMARY KEY AUTOINCREMENT,
                    op_id TEXT NOT NULL UNIQUE,
                    record_id TEXT NOT NULL,
                    previous_op_id TEXT,
                    base_revision INTEGER,
                    operation TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    state TEXT NOT NULL
                        CHECK(state IN ('queued', 'sent', 'acked', 'conflict'))
                );
                CREATE INDEX IF NOT EXISTS sync_outbox_record_order
                    ON sync_outbox(record_id, ordering);
                """
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    @staticmethod
    def _pending(row: sqlite3.Row) -> PendingChange:
        return PendingChange(
            op_id=row["op_id"],
            record_id=row["record_id"],
            previous_op_id=row["previous_op_id"],
            base_revision=row["base_revision"],
            operation=row["operation"],
            payload=json.loads(row["payload_json"]),
            state=row["state"],
        )

    def queue(
        self,
        record_id: str,
        operation: str,
        payload: dict[str, object],
        *,
        base_revision: int | None = None,
    ) -> PendingChange:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            previous = connection.execute(
                """
                SELECT op_id FROM sync_outbox
                WHERE record_id = ? ORDER BY ordering DESC LIMIT 1
                """,
                (record_id,),
            ).fetchone()
            previous_op_id = None if previous is None else previous["op_id"]
            if previous_op_id is None and base_revision is None:
                raise ValueError("the first queued change needs a base revision")
            pending = PendingChange(
                op_id=str(uuid4()),
                record_id=record_id,
                previous_op_id=previous_op_id,
                base_revision=base_revision,
                operation=operation,
                payload=dict(payload),
                state="queued",
            )
            connection.execute(
                """
                INSERT INTO sync_outbox(
                    op_id, record_id, previous_op_id, base_revision,
                    operation, payload_json, state
                ) VALUES (?, ?, ?, ?, ?, ?, 'queued')
                """,
                (
                    pending.op_id,
                    pending.record_id,
                    pending.previous_op_id,
                    pending.base_revision,
                    pending.operation,
                    json.dumps(pending.payload, ensure_ascii=False, sort_keys=True),
                ),
            )
        return pending

    def next_sendable(self) -> PendingChange | None:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM sync_outbox
                WHERE state IN ('queued', 'sent')
                ORDER BY ordering
                """
            ).fetchall()
            for row in rows:
                if row["base_revision"] is None:
                    continue
                if row["previous_op_id"] is not None:
                    previous = connection.execute(
                        "SELECT state FROM sync_outbox WHERE op_id = ?", (row["previous_op_id"],)
                    ).fetchone()
                    if previous is None or previous["state"] != "acked":
                        continue
                return self._pending(row)
        return None

    def mark_sent(self, op_id: str) -> None:
        with self._connect() as connection:
            updated = connection.execute(
                "UPDATE sync_outbox SET state = 'sent' WHERE op_id = ? AND state = 'queued'",
                (op_id,),
            )
            if updated.rowcount != 1:
                row = connection.execute(
                    "SELECT state FROM sync_outbox WHERE op_id = ?", (op_id,)
                ).fetchone()
                if row is None:
                    raise KeyError(op_id)
                if row["state"] != "sent":
                    raise FrozenChange(f"change is already {row['state']}")

    def replace_payload(self, op_id: str, payload: dict[str, object]) -> None:
        with self._connect() as connection:
            updated = connection.execute(
                """
                UPDATE sync_outbox SET payload_json = ?
                WHERE op_id = ? AND state = 'queued'
                """,
                (json.dumps(payload, ensure_ascii=False, sort_keys=True), op_id),
            )
            if updated.rowcount != 1:
                raise FrozenChange("a change is immutable after its first send")

    def acknowledge(self, receipt: Receipt) -> None:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM sync_outbox WHERE op_id = ?", (receipt.op_id,)
            ).fetchone()
            if row is None:
                raise KeyError(receipt.op_id)
            if receipt.status == "applied":
                connection.execute(
                    "UPDATE sync_outbox SET state = 'acked' WHERE op_id = ?", (receipt.op_id,)
                )
                connection.execute(
                    """
                    UPDATE sync_outbox SET base_revision = ?
                    WHERE previous_op_id = ? AND state = 'queued' AND base_revision IS NULL
                    """,
                    (receipt.revision, receipt.op_id),
                )
            elif receipt.status == "conflict":
                connection.execute(
                    "UPDATE sync_outbox SET state = 'conflict' WHERE op_id = ?", (receipt.op_id,)
                )
            else:
                raise ValueError("unknown receipt status")

    def blocked_records(self) -> list[str]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT DISTINCT record_id FROM sync_outbox "
                "WHERE state = 'conflict' ORDER BY record_id"
            ).fetchall()
        return [row["record_id"] for row in rows]
