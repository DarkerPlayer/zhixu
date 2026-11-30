from __future__ import annotations

import json
import mimetypes
import os
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from hashlib import file_digest, sha256
from io import BytesIO
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, BinaryIO
from uuid import UUID, uuid4, uuid5

from . import jobs
from .models import Answer, ModelProvider, answer_question
from .records import Asset, Conflict, Evidence, NotFound, Record, RecordKind
from .retrieval import Retrieval, RetrievedEvidence
from .storage import RecordStore

if TYPE_CHECKING:
    from .export import ExportReceipt

_TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".jsonl", ".log"}
_MAX_PARSE_BYTES = 8 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class ImportRequest:
    text: str | None = None
    path: Path | None = None
    filename: str | None = None
    data: bytes | None = None
    external_source_key: str | None = None


class KnowledgeService:
    def __init__(
        self,
        root: Path,
        *,
        provider: ModelProvider | None = None,
        workspace_id: str | None = None,
        source_device_id: str = "desktop-local",
    ) -> None:
        if not 1 <= len(source_device_id) <= 128:
            raise ValueError("source device ID must be between 1 and 128 characters")
        requested_id = str(UUID(workspace_id)) if workspace_id is not None else None
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.asset_dir = self.root / "assets"
        self.asset_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name == "posix":
            self.root.chmod(0o700)
            self.asset_dir.chmod(0o700)
        self.records = RecordStore(self.root / "workspace.sqlite3")
        self.provider = provider
        self.source_device_id = source_device_id
        with closing(self.records._connect()) as connection, connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS local_workspace (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    workspace_id TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS local_file_assets (
                    record_id TEXT PRIMARY KEY,
                    sha256 TEXT NOT NULL,
                    mime TEXT NOT NULL,
                    bytes INTEGER NOT NULL,
                    original_filename TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS local_import_intents (
                    record_id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    fingerprint TEXT NOT NULL,
                    pending_json TEXT,
                    job_id TEXT
                );
            """)
            jobs.initialize(connection)
            connection.execute(
                "INSERT OR IGNORE INTO local_workspace VALUES (1, ?)",
                (requested_id or str(uuid4()),),
            )
            self.workspace_id = connection.execute(
                "SELECT workspace_id FROM local_workspace WHERE singleton = 1"
            ).fetchone()[0]
            if requested_id and self.workspace_id != requested_id:
                raise Conflict("this directory already contains a different workspace")
        self.retrieval = Retrieval(self.records, self.workspace_id)
        with closing(self.records._connect()) as connection:
            pending = connection.execute(
                """SELECT record_id FROM local_import_intents
                WHERE workspace_id = ? AND job_id IS NULL""",
                (self.workspace_id,),
            ).fetchall()
        for row in pending:
            self._finish_import(row["record_id"])

    def ingest(self, request: ImportRequest) -> str:
        source_key = request.external_source_key
        if source_key is not None and len(source_key) > 256:
            raise ValueError("the external source key must be at most 256 characters")
        paths_chosen = sum(
            value is not None for value in (request.text, request.path, request.data)
        )
        if paths_chosen != 1 or (request.data is None) != (request.filename is None):
            raise ValueError("supply text, a local path, or file data with a filename")
        if request.text is not None:
            if not request.text.strip():
                raise ValueError("the note body cannot be empty")
            return self._register_import(RecordKind.NOTE, request.text, source_key)
        if request.path is not None:
            path = Path(request.path)
            with path.open("rb") as original:
                return self._ingest_file(original, path.name, source_key)
        assert request.data is not None and request.filename is not None
        return self._ingest_file(BytesIO(request.data), request.filename, source_key)

    def ingest_file(
        self, original: BinaryIO, filename: str, *, external_source_key: str | None = None
    ) -> str:
        if external_source_key is not None and len(external_source_key) > 256:
            raise ValueError("the external source key must be at most 256 characters")
        return self._ingest_file(original, filename, external_source_key)

    def _ingest_file(self, original: BinaryIO, filename: str, source_key: str | None) -> str:
        filename = PureWindowsPath(filename).name
        if not 1 <= len(filename) <= 255 or filename == ".." or "\x00" in filename:
            raise ValueError("invalid original filename")
        mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        kind = {
            "audio": RecordKind.AUDIO,
            "image": RecordKind.IMAGE,
            "video": RecordKind.VIDEO,
        }.get(mime.partition("/")[0], RecordKind.DOCUMENT)
        digest, size, staging = self._stage_original(original)
        if source_key is None:
            identity = sha256(json.dumps([digest, filename]).encode()).hexdigest()
            source_key = f"file:{identity}"
        asset = Asset(digest, self._record_id(source_key, ""), mime, size, filename)
        return self._register_import(kind, "", source_key, asset, staging)

    def _record_id(self, source_key: str | None, fingerprint: str) -> str:
        if source_key is None:
            key = json.dumps([self.source_device_id, None, fingerprint])
        else:
            key = json.dumps([self.source_device_id, source_key])
        return str(uuid5(UUID(self.workspace_id), key))

    def _stage_original(self, original: BinaryIO) -> tuple[str, int, Path]:
        digest = sha256()
        size = 0
        with NamedTemporaryFile(dir=self.asset_dir, delete=False) as output:
            temporary = Path(output.name)
            try:
                while chunk := original.read(1024 * 1024):
                    output.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
                output.flush()
                os.fsync(output.fileno())
            except BaseException:
                output.close()
                temporary.unlink(missing_ok=True)
                raise
        return digest.hexdigest(), size, temporary

    def save_original(self, original: BinaryIO) -> tuple[str, int]:
        """Atomically retain a content-addressed original without parsing it."""
        digest, size, staging = self._stage_original(original)
        target = self.asset_dir / digest
        try:
            if target.exists():
                with target.open("rb") as existing:
                    if file_digest(existing, "sha256").hexdigest() != digest:
                        raise OSError("an existing original failed its SHA-256 check")
                staging.unlink()
            else:
                os.replace(staging, target)
        except BaseException:
            staging.unlink(missing_ok=True)
            raise
        return digest, size

    def _materialize_original(self, asset: Asset, staged_name: str) -> None:
        staged = self.asset_dir / staged_name
        target = self.asset_dir / asset.sha256
        if target.exists():
            with target.open("rb") as existing:
                matches = file_digest(existing, "sha256").hexdigest() == asset.sha256
            if not matches:
                raise OSError("an existing original failed its SHA-256 check")
            staged.unlink(missing_ok=True)
        else:
            os.replace(staged, target)

    def _parse_text(self, asset: Asset) -> tuple[str, str, str | None]:
        if not asset.mime.startswith("text/") and (
            Path(asset.original_filename).suffix.lower() not in _TEXT_SUFFIXES
        ):
            return "", "blocked", "No parser is configured for this file type."
        if asset.bytes > _MAX_PARSE_BYTES:
            return "", "blocked", "The file exceeds the local text parser size limit."
        try:
            body = (self.asset_dir / asset.sha256).read_bytes().decode("utf-8-sig")
        except UnicodeDecodeError:
            return "", "failed", "The original could not be decoded as UTF-8."
        return body, "succeeded", None

    def _register_import(
        self,
        kind: RecordKind,
        body: str,
        source_key: str | None,
        asset: Asset | None = None,
        staging: Path | None = None,
    ) -> str:
        original = asdict(asset) if asset is not None else None
        fingerprint = sha256(json.dumps([kind, body, original]).encode()).hexdigest()
        record_id = self._record_id(source_key, fingerprint)
        pending = {
            "kind": kind,
            "body": body,
            "source_key": source_key,
            "source_device_id": self.source_device_id,
            "created_at": datetime.now(UTC).isoformat(),
            "asset": original,
            "staged_name": staging.name if staging is not None else None,
            "parse_status": None,
            "parse_error": None,
        }
        retain_staging = False
        try:
            with closing(self.records._connect()) as connection, connection:
                cursor = connection.execute(
                    """
                    INSERT OR IGNORE INTO local_import_intents(
                        record_id, workspace_id, fingerprint, pending_json
                    ) VALUES (?, ?, ?, ?)
                """,
                    (record_id, self.workspace_id, fingerprint, json.dumps(pending)),
                )
                retain_staging = cursor.rowcount == 1
                stored = connection.execute(
                    "SELECT fingerprint FROM local_import_intents WHERE record_id = ?",
                    (record_id,),
                ).fetchone()
                if stored["fingerprint"] != fingerprint:
                    raise Conflict("the external source key already refers to different content")
        finally:
            if staging is not None and not retain_staging:
                staging.unlink(missing_ok=True)
        return self._finish_import(record_id)

    def _finish_import(self, record_id: str) -> str:
        # Keep the intent across the separate RecordStore transaction. A restart can
        # publish the same record and complete its tasks from the persisted parse outcome.
        with closing(self.records._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            state = connection.execute(
                "SELECT * FROM local_import_intents WHERE record_id = ?", (record_id,)
            ).fetchone()
            if state is None:
                raise Conflict("this import was already rejected")
            if state["job_id"]:
                return state["job_id"]
            pending = json.loads(state["pending_json"])
            asset = Asset(**pending["asset"]) if pending["asset"] is not None else None
            if asset is not None and pending["parse_status"] is None:
                self._materialize_original(asset, pending["staged_name"])
                try:
                    body, status, error = self._parse_text(asset)
                except Exception:
                    body, status, error = "", "failed", "The local text parser failed."
                pending.update(body=body, parse_status=status, parse_error=error)
                connection.execute(
                    "UPDATE local_import_intents SET pending_json = ? WHERE record_id = ?",
                    (json.dumps(pending), record_id),
                )

        kind = RecordKind(pending["kind"])
        body = pending["body"]
        now = datetime.fromisoformat(pending["created_at"])
        try:
            record = self.records.create(
                Record(
                    record_id=record_id,
                    workspace_id=self.workspace_id,
                    kind=kind,
                    source_device_id=pending["source_device_id"],
                    occurred_at=now,
                    source_timezone="UTC",
                    created_at=now,
                    body=body,
                    external_source_key=pending["source_key"],
                )
            )
        except Conflict:
            record = self.records.get(record_id)
        if (
            record.workspace_id != self.workspace_id
            or record.source_device_id != pending["source_device_id"]
            or record.external_source_key != pending["source_key"]
            or record.kind != kind
            or (asset is not None and record.record_id != record_id)
            or self.read_version(record.record_id, 1) != body
        ):
            self._abandon_import(record_id)
            raise Conflict("the external source key already refers to different content")
        with closing(self.records._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            if asset is not None:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO local_file_assets(
                        record_id, sha256, mime, bytes, original_filename
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (record_id, asset.sha256, asset.mime, asset.bytes, asset.original_filename),
                )
                previous = connection.execute(
                    "SELECT * FROM local_file_assets WHERE record_id = ?", (record_id,)
                ).fetchone()
                if Asset(**dict(previous)) != asset:
                    connection.execute(
                        "DELETE FROM local_import_intents WHERE record_id = ?", (record_id,)
                    )
                    connection.commit()
                    raise Conflict("the external source key already refers to a different file")
            job_id = jobs.save_outcome(connection, record.record_id, "import", "succeeded")
            if asset is not None:
                jobs.save_outcome(
                    connection,
                    record.record_id,
                    "parse",
                    pending["parse_status"],
                    pending["parse_error"],
                )
            connection.execute(
                "UPDATE local_import_intents SET job_id = ?, pending_json = NULL "
                "WHERE record_id = ?",
                (job_id, record_id),
            )
        return job_id

    def _abandon_import(self, record_id: str) -> None:
        with closing(self.records._connect()) as connection, connection:
            connection.execute(
                "DELETE FROM local_import_intents WHERE record_id = ? AND job_id IS NULL",
                (record_id,),
            )

    def get_job(self, job_id: str) -> jobs.Job:
        with closing(self.records._connect()) as connection:
            return jobs.get(connection, job_id)

    def list_jobs(self) -> list[jobs.Job]:
        with closing(self.records._connect()) as connection:
            rows = connection.execute(
                """
                SELECT local_jobs.* FROM local_jobs JOIN records USING (record_id)
                WHERE records.workspace_id = ?
                ORDER BY records.created_at DESC, local_jobs.task_type
            """,
                (self.workspace_id,),
            ).fetchall()
        return [jobs.from_row(row) for row in rows]

    def list_records(self) -> list[Record]:
        with closing(self.records._connect()) as connection:
            rows = connection.execute(
                """
                SELECT * FROM records WHERE workspace_id = ? AND deleted = 0
                ORDER BY occurred_at DESC, record_id
            """,
                (self.workspace_id,),
            ).fetchall()
        return [self.records._record_from_row(row) for row in rows]

    def get_asset(self, record_id: str) -> Asset:
        with closing(self.records._connect()) as connection:
            row = connection.execute(
                """
                SELECT local_file_assets.* FROM local_file_assets JOIN records USING (record_id)
                WHERE records.workspace_id = ? AND record_id = ? AND records.kind != 'note'
            """,
                (self.workspace_id, record_id),
            ).fetchone()
        if row is None:
            raise NotFound(f"original for record {record_id} was not found")
        return Asset(**dict(row))

    def read_asset(self, record_id: str) -> bytes:
        return (self.asset_dir / self.get_asset(record_id).sha256).read_bytes()

    def search(self, query: str, limit: int = 20) -> list[RetrievedEvidence]:
        return self.retrieval.search(query, limit)

    def read_citation(self, evidence: Evidence) -> str:
        return self.retrieval.read_citation(evidence)

    def read_version(self, record_id: str, local_revision: int) -> str:
        return self.retrieval.read_version(record_id, local_revision)

    def ask(self, question: str) -> Answer:
        return answer_question(self.provider, question, tuple(self.search(question)))

    def export_workspace(self, path: Path) -> ExportReceipt:
        from .export import export_workspace

        return export_workspace(self, path)
