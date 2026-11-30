"""Bounded processors that consume immutable core assets."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from stat import S_ISREG
from tempfile import TemporaryDirectory
from threading import Event, Lock
from typing import Protocol
from uuid import uuid4

from zhixu_core import Asset, Derivation, Evidence

MIB = 1024**2


class ProcessingError(RuntimeError):
    """A media processing operation could not complete."""


class Unsupported(ProcessingError):
    """The processor cannot handle this asset or its available streams."""


class Cancelled(ProcessingError):
    """Processing was cancelled before producing a derivation."""


@dataclass(frozen=True, slots=True)
class Support:
    supported: bool
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class AssetRef:
    asset: Asset
    path: Path
    local_revision: int


class Processor(Protocol):
    def probe(self, asset: Asset) -> Support: ...

    def run(self, asset: AssetRef, options: dict) -> Derivation: ...

    def cancel(self, job_id: str) -> bool: ...


class Runner(Protocol):
    def __call__(
        self, command: list[str], *, cwd: Path, cancel: Event, timeout: float, output_limit: int
    ) -> bytes: ...


def check_cancel(cancel: Event) -> None:
    if cancel.is_set():
        raise Cancelled("processing was cancelled")


def bounded_option(options: dict, name: str, maximum: int) -> int:
    value = options.get(name, maximum)
    if type(value) is not int or not 0 < value <= maximum:
        raise ProcessingError(f"{name} must be an integer between 1 and {maximum}")
    return value


def create_derivation(
    asset: AssetRef,
    *,
    task: str,
    processor: str,
    profile: str,
    evidence: list[Evidence],
    input_sha256: str | None = None,
) -> Derivation:
    return Derivation(
        derivation_id=str(uuid4()),
        record_id=asset.asset.record_id,
        input_local_revision=asset.local_revision,
        input_sha256=input_sha256 if input_sha256 is not None else asset.asset.sha256,
        task_type=task,
        processor_version=processor,
        model_profile=profile,
        result="\n".join(part.quote for part in evidence),
        evidence=tuple(evidence),
        created_at=datetime.now(UTC),
    )


class BoundedProcessor:
    max_bytes: int
    formats: dict[str, str]

    def __init__(self) -> None:
        self._active: dict[str, Event] = {}
        self._active_lock = Lock()

    def probe(self, asset: Asset) -> Support:
        if asset.mime not in self.formats:
            return Support(False, "unsupported asset MIME type")
        if not 0 < asset.bytes <= self.max_bytes:
            return Support(False, f"asset size must be positive and at most {self.max_bytes} bytes")
        return Support(True)

    def cancel(self, job_id: str) -> bool:
        with self._active_lock:
            event = self._active.get(job_id)
            if event is None:
                return False
            event.set()
            return True

    @contextmanager
    def working_copy(self, asset: AssetRef, options: dict) -> Iterator[tuple[Path, Event, float]]:
        supported = self.probe(asset.asset)
        if not supported.supported:
            raise Unsupported(supported.reason)
        max_bytes = bounded_option(options, "max_bytes", self.max_bytes)
        timeout = bounded_option(options, "timeout", 120)
        if asset.asset.bytes > max_bytes:
            raise ProcessingError("asset exceeds the configured size limit")
        job_id = str(options.get("job_id") or uuid4())
        cancel = options.get("cancel") or Event()
        if not isinstance(cancel, Event):
            raise ValueError("cancel must be a threading.Event")
        with self._active_lock:
            if job_id in self._active:
                raise ProcessingError("job is already running")
            self._active[job_id] = cancel
        try:
            check_cancel(cancel)
            with TemporaryDirectory(prefix="zhixu-processor-") as directory:
                path = Path(directory) / ("input" + self.formats[asset.asset.mime])
                self._copy_verified(asset, path, cancel, max_bytes)
                check_cancel(cancel)
                yield path, cancel, timeout
                check_cancel(cancel)
        finally:
            with self._active_lock:
                del self._active[job_id]

    @staticmethod
    def _copy_verified(asset: AssetRef, path: Path, cancel: Event, max_bytes: int) -> None:
        hasher = sha256()
        length = 0
        try:
            flags = (
                os.O_RDONLY
                | getattr(os, "O_NONBLOCK", 0)
                | getattr(os, "O_NOFOLLOW", 0)
                | getattr(os, "O_BINARY", 0)
            )
            with (
                open(asset.path, "rb", opener=lambda name, _: os.open(name, flags)) as source,
                path.open("xb") as destination,
            ):
                details = os.fstat(source.fileno())
                if not S_ISREG(details.st_mode) or details.st_size != asset.asset.bytes:
                    raise ProcessingError(
                        "original asset is not a regular file of the declared size"
                    )
                while chunk := source.read(MIB):
                    check_cancel(cancel)
                    length += len(chunk)
                    if length > min(max_bytes, asset.asset.bytes):
                        raise ProcessingError("original asset exceeds declared size")
                    hasher.update(chunk)
                    destination.write(chunk)
        except OSError as error:
            raise ProcessingError("could not read or stage original asset") from error
        if length != asset.asset.bytes or hasher.hexdigest() != asset.asset.sha256:
            raise ProcessingError("original asset does not match its declared size and SHA256")
        path.chmod(0o400)
