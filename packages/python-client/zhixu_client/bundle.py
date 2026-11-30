from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable, Mapping
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZipFile
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .models import BundleAsset, capture_record

_REQUIRED_FIELDS = {
    "schema_version",
    "record_id",
    "workspace_id",
    "kind",
    "source_device_id",
    "occurred_at",
    "source_timezone",
    "created_at",
    "body",
    "tags",
    "local_revision",
    "revision",
    "deleted",
}
_RECORD_KINDS = ("note", "audio", "document", "image", "video", "metric")
_RFC3339 = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]+)?(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def _validate_record(record: dict) -> None:
    missing = _REQUIRED_FIELDS - record.keys()
    extra = record.keys() - _REQUIRED_FIELDS - {"external_source_key"}
    if missing or extra:
        raise ValueError(
            f"invalid v1 Record fields (missing {sorted(missing)}, unexpected {list(extra)})"
        )
    for name in ("record_id", "workspace_id"):
        value = record[name]
        try:
            if not isinstance(value, str) or str(UUID(value)) != value.lower():
                raise ValueError
        except ValueError as error:
            raise ValueError(f"{name} must be a hyphenated UUID") from error
    if record["kind"] not in _RECORD_KINDS:
        raise ValueError("kind must be a v1 record kind")
    for name in ("occurred_at", "created_at"):
        value = record[name]
        try:
            if not isinstance(value, str) or not _RFC3339.fullmatch(value):
                raise ValueError
            datetime.fromisoformat(value.upper())
        except ValueError as error:
            raise ValueError(f"{name} must be an RFC 3339 timestamp with an offset") from error
    timezone = record["source_timezone"]
    try:
        if not isinstance(timezone, str) or not 0 < len(timezone) <= 64:
            raise ValueError
        ZoneInfo(timezone)
    except (ValueError, ZoneInfoNotFoundError) as error:
        raise ValueError("source_timezone must name an IANA timezone") from error
    device = record["source_device_id"]
    if not isinstance(device, str) or not 0 < len(device) <= 128:
        raise ValueError("source_device_id must contain 1–128 characters")
    if not isinstance(record["body"], str) or type(record["deleted"]) is not bool:
        raise ValueError("body must be a string and deleted must be a boolean")
    tags = record["tags"]
    if (
        not isinstance(tags, (list, tuple))
        or any(not isinstance(tag, str) or len(tag) > 128 for tag in tags)
        or len(set(tags)) != len(tags)
    ):
        raise ValueError("tags must be an array of unique strings up to 128 characters")
    if type(record["local_revision"]) is not int or record["local_revision"] != 1:
        raise ValueError("local_revision must be 1; use a workspace export for record history")
    if type(record["revision"]) is not int or record["revision"] < 0:
        raise ValueError("revision must be a non-negative integer")


def _encode(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True).encode("utf-8")


def write_bundle(
    records: Iterable[Mapping], assets: Iterable[BundleAsset], path: str | Path
) -> Path:
    """Create an atomic v1 workspace snapshot containing previously uncaptured records."""
    path = Path(path)
    by_id: dict[str, dict] = {}
    by_origin: dict[tuple[str, str], str] = {}
    submitted: dict[str, dict] = {}
    aliases: dict[str, str] = {}
    workspace_id = None
    for value in records:
        record = capture_record(value)
        _validate_record(record)
        record["tags"] = list(record["tags"])
        record_id = record["record_id"]
        if workspace_id is None:
            workspace_id = record["workspace_id"]
        if record["workspace_id"] != workspace_id:
            raise ValueError("a bundle must contain only one workspace")
        if record_id in submitted:
            if submitted[record_id] != record:
                raise ValueError("record_id was repeated with different content")
            continue
        submitted[record_id] = record
        source_key = record.get("external_source_key")
        origin = (record["source_device_id"], source_key)
        if source_key is not None and origin in by_origin:
            original_id = by_origin[origin]
            if {**record, "record_id": original_id} != by_id[original_id]:
                raise ValueError("external source key was repeated with different content")
            aliases[record_id] = original_id
            continue
        if source_key is not None:
            by_origin[origin] = record_id
        aliases[record_id] = record_id
        by_id[record_id] = record
    if workspace_id is None:
        raise ValueError("an offline bundle requires at least one record")

    asset_entries: dict[tuple[str, str], dict] = {}
    blobs = {}
    for asset in assets:
        if asset.record_id not in aliases:
            raise ValueError("asset record_id does not reference a bundled record")
        metadata = asset.metadata()
        record_id = aliases[asset.record_id]
        metadata["record_id"] = record_id
        digest = metadata["sha256"]
        key = (record_id, digest)
        if key in asset_entries and asset_entries[key] != metadata:
            raise ValueError("asset metadata conflicts with an existing record attachment")
        asset_entries[key] = metadata
        blobs[f"assets/{digest}"] = asset.data

    collections = {
        "records": list(by_id.values()),
        "record_versions": [
            {
                "record_id": record["record_id"],
                "local_revision": record["local_revision"],
                "body": record["body"],
                "tags": record["tags"],
                "deleted": record["deleted"],
                "saved_at": record["created_at"],
            }
            for record in by_id.values()
        ],
        "assets": list(asset_entries.values()),
        "derivations": [],
        "confirmations": [],
        "jobs": [],
    }
    members = {f"{name}.json": _encode(items) for name, items in collections.items()}
    members.update(blobs)
    manifest = {
        "schema_version": 1,
        "workspace_id": workspace_id,
        "files": {
            name: {"sha256": sha256(data).hexdigest(), "bytes": len(data)}
            for name, data in members.items()
        },
        "counts": {name: len(items) for name, items in collections.items()},
    }
    # Give the temporary file an explicit sibling location for atomic replacement.
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temporary_path = Path(temporary.name)
    try:
        with ZipFile(temporary_path, "w", compression=ZIP_DEFLATED) as archive:
            for name, data in members.items():
                archive.writestr(name, data)
            archive.writestr("manifest.json", _encode(manifest))
        with temporary_path.open("rb+") as handle:
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return path
