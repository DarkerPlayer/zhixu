from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal


@dataclass(frozen=True, slots=True)
class ServerSettings:
    data_dir: Path
    profile: Literal["storage", "cpu", "gpu"] = "storage"
    host: str = "127.0.0.1"
    port: int = 8765

    def __post_init__(self) -> None:
        if self.profile not in {"storage", "cpu", "gpu"}:
            raise ValueError("unknown server profile")
        if not 1 <= self.port <= 65535:
            raise ValueError("port is outside the TCP range")
