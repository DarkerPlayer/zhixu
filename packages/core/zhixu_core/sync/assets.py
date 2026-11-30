from __future__ import annotations

import hashlib
import os
from contextlib import suppress
from pathlib import Path
from tempfile import NamedTemporaryFile


class AssetHashMismatch(ValueError):
    pass


class AssetStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.committed = self.root / "sha256"
        self.uploads = self.root / ".uploads"
        self.committed.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.uploads.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name == "posix":
            for directory in (self.root, self.committed, self.uploads):
                directory.chmod(0o700)

    @staticmethod
    def _validate_digest(digest: str) -> None:
        if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
            raise ValueError("asset digest must be lowercase SHA256")

    def _target(self, digest: str) -> Path:
        return self.committed / digest[:2] / digest

    def put_part(self, digest: str, part: int, content: bytes) -> Path:
        self._validate_digest(digest)
        if part < 0:
            raise ValueError("part index must be non-negative")
        directory = self.uploads / digest
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name == "posix":
            directory.chmod(0o700)
        target = directory / f"{part:08d}.part"
        temporary = directory / f"{part:08d}.tmp"
        temporary.write_bytes(content)
        if os.name == "posix":
            temporary.chmod(0o600)
        os.replace(temporary, target)
        return target

    @staticmethod
    def _committed_hash(target: Path) -> str | None:
        try:
            with target.open("rb") as committed:
                return hashlib.file_digest(committed, "sha256").hexdigest()
        except FileNotFoundError:
            return None

    def complete(self, digest: str, *, total_parts: int) -> Path:
        self._validate_digest(digest)
        if total_parts < 1:
            raise ValueError("an asset needs at least one part")
        target = self._target(digest)
        if self._committed_hash(target) == digest:
            return target

        directory = self.uploads / digest
        parts = [directory / f"{index:08d}.part" for index in range(total_parts)]
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name == "posix":
            target.parent.chmod(0o700)
        hasher = hashlib.sha256()
        temporary = None
        try:
            with NamedTemporaryFile(dir=target.parent, delete=False) as output:
                temporary = Path(output.name)
                for part in parts:
                    try:
                        content = part.read_bytes()
                    except FileNotFoundError as error:
                        # Another completion may have committed the object and removed its parts.
                        committed_hash = self._committed_hash(target)
                        if committed_hash == digest:
                            return target
                        if committed_hash is not None:
                            raise AssetHashMismatch(
                                "committed asset does not match its claimed SHA256"
                            ) from error
                        raise FileNotFoundError("asset upload is incomplete") from error
                    hasher.update(content)
                    output.write(content)
                output.flush()
                os.fsync(output.fileno())
            if hasher.hexdigest() != digest:
                raise AssetHashMismatch("assembled asset does not match its claimed SHA256")
            os.replace(temporary, target)
            if os.name == "posix":
                target.chmod(0o600)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        for part in parts:
            part.unlink(missing_ok=True)
        with suppress(OSError):
            directory.rmdir()
        return target

    def has(self, digest: str) -> bool:
        self._validate_digest(digest)
        return self._target(digest).is_file()
