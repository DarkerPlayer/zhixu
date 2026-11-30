from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID


class ProtocolVersionError(ValueError):
    """The peer uses an incompatible Zhixu contract version."""


def require_v1(payload: Mapping) -> None:
    version = payload.get("schema_version")
    if type(version) is not int or version != 1:
        raise ProtocolVersionError(
            f"unsupported Zhixu schema version {version!r}; this SDK supports version 1"
        )


def validate_external_id(external_id: str) -> str:
    if not isinstance(external_id, str) or not external_id:
        raise ValueError("external_id must be a non-empty string")
    try:
        length = len(external_id.encode("utf-8"))
    except UnicodeEncodeError as error:
        raise ValueError("external_id must be valid UTF-8") from error
    if length > 256:
        raise ValueError("external_id exceeds 256 UTF-8 bytes")
    if any(unicodedata.category(char) == "Cc" for char in external_id):
        raise ValueError("external_id must not contain control characters")
    return external_id


def capture_record(value: Mapping) -> dict:
    record = dict(value)
    require_v1(record)
    external_id = record.get("external_source_key")
    if external_id is not None:
        validate_external_id(external_id)
    return record


@dataclass(frozen=True, slots=True)
class BundleAsset:
    record_id: str
    mime: str
    original_filename: str
    data: bytes

    def metadata(self) -> dict:
        UUID(self.record_id)
        if not isinstance(self.data, bytes):
            raise TypeError("asset data must be bytes")
        if not 0 < len(self.mime) <= 255:
            raise ValueError("asset MIME type must contain 1–255 characters")
        name = self.original_filename
        if (
            not 0 < len(name) <= 255
            or name in {".", ".."}
            or any(char in "/\\" or unicodedata.category(char) == "Cc" for char in name)
        ):
            raise ValueError("asset original_filename must be a simple filename")
        return {
            "schema_version": 1,
            "record_id": self.record_id,
            "mime": self.mime,
            "original_filename": name,
            "sha256": sha256(self.data).hexdigest(),
            "bytes": len(self.data),
        }
