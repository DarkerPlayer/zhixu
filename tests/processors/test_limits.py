import sys
from threading import Event, Timer

import pytest

from processors import Cancelled, ProcessingError
from processors.execution import run_command


def test_execution_cancels_process_with_private_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("ZHIXU_DEVICE_TOKEN", "synthetic")
    cancel = Event()
    timer = Timer(0.4, cancel.set)
    timer.start()
    try:
        with pytest.raises(Cancelled):
            run_command(
                [
                    sys.executable,
                    "-c",
                    "import os, time; "
                    "assert 'ZHIXU_DEVICE_TOKEN' not in os.environ; time.sleep(60)",
                ],
                cwd=tmp_path,
                cancel=cancel,
                timeout=5,
                output_limit=1024,
            )
    finally:
        timer.cancel()


def test_execution_bounds_output(tmp_path):
    with pytest.raises(ProcessingError, match="output"):
        run_command(
            [sys.executable, "-c", "print('x' * 50000)"],
            cwd=tmp_path,
            cancel=Event(),
            timeout=5,
            output_limit=1024,
        )


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS sandbox integration")
def test_macos_decoder_cannot_write_outside_its_work_directory_or_use_network(tmp_path):
    working = tmp_path / "work"
    working.mkdir()
    public = tmp_path / "workspace.sqlite3"
    code = (
        "import errno, pathlib, socket, sys\n"
        "for operation in [lambda: pathlib.Path(sys.argv[1]).write_text('forbidden'), "
        "lambda: socket.socket().bind(('127.0.0.1', 0))]:\n"
        "    try:\n"
        "        operation()\n"
        "    except OSError as error:\n"
        "        assert error.errno in (errno.EPERM, errno.EACCES), error\n"
        "    else:\n"
        "        raise AssertionError('sandbox was bypassed')\n"
        "pathlib.Path('allowed').write_text('ok')\n"
    )
    run_command(
        [sys.executable, "-c", code, str(public)],
        cwd=working,
        cancel=Event(),
        timeout=5,
        output_limit=1024,
    )
    assert not public.exists()
    assert (working / "allowed").read_text() == "ok"


@pytest.mark.skipif(sys.platform == "win32", reason="requires POSIX process groups")
@pytest.mark.parametrize("exit_code", [0, 1])
def test_execution_kills_children_when_process_leader_exits(tmp_path, exit_code):
    from contextlib import nullcontext
    from time import sleep

    child = (
        "import time; from pathlib import Path; "
        "Path('child-started').touch(); time.sleep(0.5); Path('child-survived').touch()"
    )
    leader = (
        "import subprocess, sys, time\n"
        "from pathlib import Path\n"
        "subprocess.Popen([sys.executable, '-c', sys.argv[2]])\n"
        "while not Path('child-started').exists():\n"
        "    time.sleep(0.01)\n"
        "sys.exit(int(sys.argv[1]))\n"
    )
    context = pytest.raises(ProcessingError, match="failed") if exit_code else nullcontext()
    with context:
        run_command(
            [sys.executable, "-c", leader, str(exit_code), child],
            cwd=tmp_path,
            cancel=Event(),
            timeout=3,
            output_limit=1024,
        )
    assert (tmp_path / "child-started").exists()
    sleep(0.65)
    assert not (tmp_path / "child-survived").exists()
