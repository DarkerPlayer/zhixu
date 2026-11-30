from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryFile
from threading import Event
from time import monotonic

from . import MIB, Cancelled, ProcessingError, Unsupported, check_cancel

# Apply limits in a fresh interpreter rather than a preexec_fn in the worker.
_LIMITS = """
import os, resource, sys
seconds = int(sys.argv[1])
resource.setrlimit(resource.RLIMIT_FSIZE, (256 * 1024**2, 256 * 1024**2))
resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds + 1))
if sys.platform.startswith("linux"):
    resource.setrlimit(resource.RLIMIT_AS, (2 * 1024**3, 2 * 1024**3))
os.execvp(sys.argv[2], sys.argv[2:])
"""


def run_command(
    command: list[str],
    *,
    cwd: Path,
    cancel: Event,
    timeout: float,
    output_limit: int,
    require_isolation: bool = False,
) -> bytes:
    """Run a local decoder with bounded output and no inherited credentials."""
    check_cancel(cancel)
    executable = shutil.which(command[0])
    if executable is None:
        raise Unsupported(f"required local tool is unavailable: {command[0]}")
    env = {
        "PATH": os.defpath,
        "HOME": str(cwd),
        "TMPDIR": str(cwd),
        "TEMP": str(cwd),
        "TMP": str(cwd),
        "LC_ALL": "C.UTF-8" if os.name == "posix" else "C",
    }
    if os.name == "nt" and "SYSTEMROOT" in os.environ:
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    args = [executable, *command[1:]]
    if os.name == "posix":
        args = [sys.executable, "-I", "-S", "-c", _LIMITS, str(int(timeout) + 1), *args]

    workspace = str(cwd.resolve())
    if sys.platform == "darwin" and Path("/usr/bin/sandbox-exec").is_file():
        profile = (
            "(version 1) (allow default) (deny network*) (deny file-write*) "
            '(allow file-write* (literal "/dev/null") '
            f"(subpath {json.dumps(workspace, ensure_ascii=False)}))"
        )
        args = ["/usr/bin/sandbox-exec", "-p", profile, *args]
    elif sys.platform.startswith("linux") and (bwrap := shutil.which("bwrap")):
        args = [
            bwrap,
            "--unshare-net",
            "--die-with-parent",
            "--ro-bind",
            "/",
            "/",
            "--bind",
            workspace,
            workspace,
            "--dev",
            "/dev",
            "--proc",
            "/proc",
            "--chdir",
            workspace,
            "--",
            *args,
        ]
    elif require_isolation:
        raise Unsupported("native media tools need an isolated worker on this host")
    deadline = monotonic() + timeout
    with TemporaryFile(dir=cwd) as output:
        try:
            process = subprocess.Popen(
                args,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.DEVNULL,
                start_new_session=os.name == "posix",
            )
        except OSError as error:
            raise ProcessingError(f"could not start {command[0]}") from error
        try:
            while True:
                size = os.fstat(output.fileno()).st_size
                if size > output_limit:
                    raise ProcessingError(f"{command[0]} output exceeds the configured limit")
                check_cancel(cancel)
                if process.poll() is not None:
                    if process.returncode != 0:
                        raise ProcessingError(f"{command[0]} failed to process this asset")
                    break
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise ProcessingError(f"{command[0]} exceeded its timeout")
                if cancel.wait(min(0.05, remaining)):
                    raise Cancelled("processing was cancelled")
        finally:
            if os.name == "posix":
                # Tools may leave descendants after the group leader exits.
                with suppress(ProcessLookupError, PermissionError):
                    os.killpg(process.pid, signal.SIGKILL)
            if process.poll() is None:
                with suppress(ProcessLookupError):
                    process.kill()
                process.wait(timeout=5)
        output.seek(0)
        result = output.read(output_limit + 1)
        if len(result) > output_limit:
            raise ProcessingError(f"{command[0]} output exceeds the configured limit")
        return result


def run_media_command(
    command: list[str], *, cwd: Path, cancel: Event, timeout: float, output_limit: int
) -> bytes:
    return run_command(
        command,
        cwd=cwd,
        cancel=cancel,
        timeout=timeout,
        output_limit=output_limit,
        require_isolation=True,
    )


MAX_TEXT_OUTPUT = 8 * MIB
