from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from zhixu_core.sync import SyncHub


@dataclass(frozen=True, slots=True)
class BackupReceipt:
    record_count: int
    asset_count: int
    archive_sha256: str


class BackupManager:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)

    @staticmethod
    def _record_count(database: Path) -> int:
        with sqlite3.connect(database) as connection:
            exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='records'"
            ).fetchone()
            if exists is None:
                return 0
            return int(connection.execute("SELECT COUNT(*) FROM records").fetchone()[0])

    @staticmethod
    def _asset_entries(root: Path) -> list[dict[str, object]]:
        asset_root = root / "assets"
        entries: list[dict[str, object]] = []
        if not asset_root.exists():
            return entries
        for path in sorted(item for item in asset_root.rglob("*") if item.is_file()):
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            named_as_digest = len(path.name) == 64 and all(
                char in "0123456789abcdef" for char in path.name
            )
            if named_as_digest and path.name != digest:
                raise ValueError(f"asset filename does not match content hash: {path.name}")
            entries.append(
                {
                    "sha256": digest,
                    "bytes": path.stat().st_size,
                    "path": path.relative_to(root).as_posix(),
                }
            )
        return entries

    def create(self, archive: Path) -> BackupReceipt:
        candidates = (self.data_dir / "workspace.sqlite3", self.data_dir / "zhixu.db")
        database = next((candidate for candidate in candidates if candidate.is_file()), None)
        if database is None:
            raise FileNotFoundError(candidates[0])
        archive = Path(archive)
        archive.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="zhixu-backup-") as temporary_text:
            temporary = Path(temporary_text)
            snapshot = temporary / "zhixu.db"
            with sqlite3.connect(database) as source, sqlite3.connect(snapshot) as target:
                source.backup(target)
            assets = self._asset_entries(self.data_dir)
            manifest = {
                "schema_version": 1,
                "database_name": database.name,
                "record_count": self._record_count(snapshot),
                "assets": assets,
            }
            staged = archive.with_suffix(archive.suffix + ".tmp")
            with zipfile.ZipFile(staged, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
                bundle.write(snapshot, database.name)
                bundle.writestr(
                    "manifest.json",
                    json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2),
                )
                for item in assets:
                    bundle.write(self.data_dir / str(item["path"]), str(item["path"]))
            os.replace(staged, archive)
            if os.name == "posix":
                archive.chmod(0o600)
        archive_digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        return BackupReceipt(int(manifest["record_count"]), len(assets), archive_digest)

    @classmethod
    def restore(cls, archive: Path, target_dir: Path) -> BackupReceipt:
        archive = Path(archive)
        target_dir = Path(target_dir)
        if target_dir.exists() and any(target_dir.iterdir()):
            raise FileExistsError("restore target must be empty")
        target_dir.parent.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix="zhixu-restore-", dir=target_dir.parent))
        moved = False
        try:
            with zipfile.ZipFile(archive) as bundle:
                root = stage.resolve()
                for member in bundle.infolist():
                    destination = (stage / member.filename).resolve()
                    if root not in destination.parents and destination != root:
                        raise ValueError("backup contains an unsafe path")
                bundle.extractall(stage)
            manifest = json.loads((stage / "manifest.json").read_text())
            if manifest.get("schema_version") != 1:
                raise ValueError("unsupported backup schema")
            database_name = manifest.get("database_name", "zhixu.db")
            if database_name not in {"workspace.sqlite3", "zhixu.db"}:
                raise ValueError("backup contains an invalid database name")
            database = stage / database_name
            record_count = cls._record_count(database)
            if record_count != manifest["record_count"]:
                raise ValueError("record count differs from backup manifest")
            for item in manifest["assets"]:
                path = stage / item["path"]
                if not path.is_file() or path.stat().st_size != item["bytes"]:
                    raise ValueError("asset is missing or truncated")
                if hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
                    raise ValueError("asset hash differs from backup manifest")
            with sqlite3.connect(database) as connection:
                jobs = connection.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='processing_jobs'"
                ).fetchone()
                if jobs is not None:
                    connection.execute(
                        """
                        UPDATE processing_jobs
                        SET status='queued', worker_id=NULL, lease_until=NULL
                        WHERE status='running'
                        """
                    )
            SyncHub(database).rotate_epoch(str(uuid4()))
            (stage / "manifest.json").unlink()
            if target_dir.exists():
                target_dir.rmdir()
            stage.rename(target_dir)
            moved = True
        finally:
            if not moved and stage.exists():
                shutil.rmtree(stage)
        return BackupReceipt(
            record_count,
            len(manifest["assets"]),
            hashlib.sha256(archive.read_bytes()).hexdigest(),
        )
