from __future__ import annotations

import importlib.util
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from platform import machine


class WorkspaceBusy(RuntimeError):
    pass


@contextmanager
def workspace_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                raise WorkspaceBusy(f"workspace is already open: {path.parent}") from error
        else:
            import fcntl

            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise WorkspaceBusy(f"workspace is already open: {path.parent}") from error
        yield


def platform_capabilities() -> dict[str, str | bool]:
    return {
        "os": sys.platform,
        "arch": machine(),
        "sherpa_onnx_installed": importlib.util.find_spec("sherpa_onnx") is not None,
        "mlx_installed": (
            sys.platform == "darwin"
            and machine() == "arm64"
            and importlib.util.find_spec("mlx") is not None
        ),
    }
