import subprocess
import sys
from pathlib import Path
from stat import S_IMODE

import pytest


def test_loading_desktop_core_does_not_require_unix_or_model_modules():
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys

class BlockOptional:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in {"fcntl", "resource", "mlx", "mlx_whisper", "sherpa_onnx"}:
            raise AssertionError(f"unexpected module import: {fullname}")

sys.path.insert(0, "packages/core")
sys.meta_path.insert(0, BlockOptional())
from zhixu_core.ingest import KnowledgeService
from zhixu_core.platform import platform_capabilities
assert callable(platform_capabilities)
""",
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_workspace_lock_reports_running_instance_and_releases(tmp_path):
    from zhixu_core.platform import WorkspaceBusy, workspace_lock

    path = tmp_path / "workspace.lock"
    with workspace_lock(path), pytest.raises(WorkspaceBusy), workspace_lock(path):
        pytest.fail("another process may not lock the same workspace")

    with workspace_lock(path):
        assert path.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")
def test_local_workspace_files_default_to_owner_only(tmp_path):
    from zhixu_core.ingest import KnowledgeService

    root = tmp_path / "workspace"
    service = KnowledgeService(root)

    assert S_IMODE(root.stat().st_mode) == 0o700
    assert S_IMODE(service.asset_dir.stat().st_mode) == 0o700
    assert S_IMODE(service.records.path.stat().st_mode) == 0o600
