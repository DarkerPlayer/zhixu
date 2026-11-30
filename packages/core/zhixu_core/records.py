from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class RecordKind(StrEnum):
    NOTE = "note"
    AUDIO = "audio"
    DOCUMENT = "document"
    IMAGE = "image"
    VIDEO = "video"
    METRIC = "metric"


class Conflict(RuntimeError):
    def __init__(self, message: str, *, current_revision: int | None = None) -> None:
        super().__init__(message)
        self.current_revision = current_revision


class UnsupportedSchema(ValueError):
    pass


class NotFound(LookupError):
    pass


@dataclass(frozen=True, slots=True)
class Record:
    record_id: str
    workspace_id: str
    kind: RecordKind
    source_device_id: str
    occurred_at: datetime
    source_timezone: str
    created_at: datetime
    body: str = ""
    tags: tuple[str, ...] = ()
    external_source_key: str | None = None
    schema_version: int = 1
    local_revision: int = 1
    revision: int = 0
    deleted: bool = False


@dataclass(frozen=True, slots=True)
class RecordPatch:
    body: str | None = None
    tags: tuple[str, ...] | None = None
    deleted: bool | None = None


@dataclass(frozen=True, slots=True)
class Asset:
    sha256: str
    record_id: str
    mime: str
    bytes: int
    original_filename: str


@dataclass(frozen=True, slots=True)
class Evidence:
    record_id: str
    local_revision: int
    quote: str
    page: int | None = None
    start_ms: int | None = None
    end_ms: int | None = None


@dataclass(frozen=True, slots=True)
class Derivation:
    derivation_id: str
    record_id: str
    input_local_revision: int
    input_sha256: str
    task_type: str
    processor_version: str
    model_profile: str
    result: str
    evidence: tuple[Evidence, ...]
    created_at: datetime
    schema_version: int = 1
    stale: bool = False


@dataclass(frozen=True, slots=True)
class Confirmation:
    confirmation_id: str
    record_id: str
    derivation_id: str
    user_text: str
    snapshot: str
    created_at: datetime
    schema_version: int = 1
