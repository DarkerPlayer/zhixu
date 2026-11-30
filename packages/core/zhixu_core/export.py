from __future__ import annotations

import json
import os
import re
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING
from zipfile import ZIP_DEFLATED, ZipFile

from . import jobs

if TYPE_CHECKING:
    from .ingest import KnowledgeService


@dataclass(frozen=True, slots=True)
class ExportReceipt:
    path: Path
    sha256: str
    bytes: int
    workspace_id: str


def _encode(value: object) -> bytes:
    def as_json(item: object) -> str:
        if isinstance(item, datetime):
            return item.isoformat()
        raise TypeError(f"cannot serialize {type(item).__name__}")

    return (json.dumps(value, ensure_ascii=False, sort_keys=True, default=as_json) + "\n").encode()


def _snapshot(service: KnowledgeService) -> dict[str, list[dict]]:
    with closing(service.records._connect()) as connection, connection:
        connection.execute("BEGIN")
        workspace = (service.workspace_id,)
        records = connection.execute(
            """
            SELECT * FROM records WHERE workspace_id = ? ORDER BY record_id
        """,
            workspace,
        )
        versions = connection.execute(
            """
            SELECT record_versions.* FROM record_versions JOIN records USING (record_id)
            WHERE workspace_id = ?
            ORDER BY record_versions.record_id, record_versions.local_revision
        """,
            workspace,
        )
        assets = connection.execute(
            """
            SELECT local_file_assets.* FROM local_file_assets JOIN records USING (record_id)
            WHERE workspace_id = ? AND records.kind != 'note'
            ORDER BY local_file_assets.record_id
        """,
            workspace,
        )
        derivations = connection.execute(
            """
            SELECT derivations.* FROM derivations JOIN records USING (record_id)
            WHERE workspace_id = ? ORDER BY derivation_id
        """,
            workspace,
        )
        confirmations = connection.execute(
            """
            SELECT confirmations.* FROM confirmations JOIN records USING (record_id)
            WHERE workspace_id = ? ORDER BY confirmation_id
        """,
            workspace,
        )
        task_rows = connection.execute(
            """
            SELECT local_jobs.* FROM local_jobs JOIN records USING (record_id)
            WHERE workspace_id = ? ORDER BY job_id
        """,
            workspace,
        )

        version_values = []
        for row in versions:
            value = dict(row)
            value["tags"] = json.loads(value.pop("tags_json"))
            value["deleted"] = bool(value["deleted"])
            version_values.append(value)
        return {
            "records": [asdict(service.records._record_from_row(row)) for row in records],
            "record_versions": version_values,
            "assets": [dict(row) | {"schema_version": 1} for row in assets],
            "derivations": [
                asdict(service.records._derivation_from_row(row)) for row in derivations
            ],
            "confirmations": [dict(row) for row in confirmations],
            "jobs": [asdict(jobs.from_row(row)) for row in task_rows],
        }


def _write_members(
    bundle: ZipFile, service: KnowledgeService, snapshot: dict[str, list[dict]]
) -> dict[str, dict[str, str | int]]:
    files: dict[str, dict[str, str | int]] = {}
    for kind, rows in snapshot.items():
        name = f"{kind}.json"
        data = _encode(rows)
        bundle.writestr(name, data)
        files[name] = {"sha256": sha256(data).hexdigest(), "bytes": len(data)}
    for asset in snapshot["assets"]:
        digest = asset["sha256"]
        if re.fullmatch(r"[0-9a-f]{64}", digest) is None:
            raise ValueError("invalid asset SHA-256 in workspace")
        member = f"assets/{digest}"
        if member not in files:
            checksum = sha256()
            size = 0
            with (
                (service.asset_dir / digest).open("rb") as source,
                bundle.open(member, "w", force_zip64=True) as target,
            ):
                while chunk := source.read(1024 * 1024):
                    target.write(chunk)
                    checksum.update(chunk)
                    size += len(chunk)
            files[member] = {"sha256": checksum.hexdigest(), "bytes": size}
        if files[member] != {"sha256": digest, "bytes": asset["bytes"]}:
            raise ValueError(f"original {digest} failed its SHA-256 or size check")
    return files


def export_workspace(service: KnowledgeService, path: Path) -> ExportReceipt:
    path = Path(path)
    _check_destination(service, path)
    snapshot = _snapshot(service)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix=".zip", delete=False) as temporary:
        staging = Path(temporary.name)
    try:
        with ZipFile(staging, "w", compression=ZIP_DEFLATED) as bundle:
            files = _write_members(bundle, service, snapshot)
            bundle.writestr(
                "manifest.json",
                _encode(
                    {
                        "schema_version": 1,
                        "workspace_id": service.workspace_id,
                        "files": files,
                        "counts": {name: len(rows) for name, rows in snapshot.items()},
                    }
                ),
            )
        with staging.open("rb+") as bundled:
            digest = file_digest(bundled, "sha256").hexdigest()
            size = os.fstat(bundled.fileno()).st_size
            os.fsync(bundled.fileno())
        _check_destination(service, path)
        os.replace(staging, path)
    finally:
        staging.unlink(missing_ok=True)
    return ExportReceipt(path, digest, size, service.workspace_id)


def _same_existing_file(left: Path, right: Path) -> bool:
    try:
        return left.samefile(right)
    except (FileNotFoundError, NotADirectoryError):
        return False


def _check_destination(service: KnowledgeService, path: Path) -> None:
    database = service.records.path
    protected = [
        database,
        database.with_name(database.name + "-wal"),
        database.with_name(database.name + "-shm"),
        database.with_name(database.name + "-journal"),
        service.root / "workspace.lock",
        service.asset_dir,
    ]
    reserved = {item.name.casefold() for item in protected}
    for candidate in (path.absolute(), path.resolve()):
        inside_assets = any(
            _same_existing_file(parent, service.asset_dir) for parent in candidate.parents
        )
        reserved_in_root = candidate.name.casefold() in reserved and _same_existing_file(
            candidate.parent, service.root
        )
        if (
            inside_assets
            or reserved_in_root
            or any(_same_existing_file(candidate, item) for item in [service.root, *protected])
        ):
            raise ValueError("choose an export destination outside workspace storage files")
    try:
        links = path.stat().st_nlink
    except FileNotFoundError:
        return
    if links > 1 and any(_same_existing_file(path, item) for item in service.asset_dir.iterdir()):
        raise ValueError("choose an export destination outside workspace storage files")
