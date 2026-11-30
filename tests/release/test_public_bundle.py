from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_public_bundle.py"


def scan(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root)],
        check=False,
        capture_output=True,
        text=True,
    )


def test_clean_public_tree_passes(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("Synthetic public documentation.\n", encoding="utf-8")
    result = scan(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "public bundle check passed" in result.stdout


def test_private_material_and_personal_paths_fail(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("TOKEN=" + "github" + "_pat_" + "x" * 32, encoding="utf-8")
    (tmp_path / "notes.md").write_text(
        "Local file: " + "/Users" + "/example/Private/notes.md\n", encoding="utf-8"
    )
    result = scan(tmp_path)
    assert result.returncode == 1
    assert ".env" in result.stdout
    assert "personal absolute path" in result.stdout
    assert "credential-shaped value" in result.stdout


def test_generated_data_models_and_internal_notes_fail(tmp_path: Path) -> None:
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "model.onnx").write_bytes(b"synthetic")
    (tmp_path / "docs" / "internal").mkdir(parents=True)
    (tmp_path / "docs" / "internal" / "migration.md").write_text("private", encoding="utf-8")
    result = scan(tmp_path)
    assert result.returncode == 1
    assert "model.onnx" in result.stdout
    assert "docs/internal" in result.stdout


def test_unknown_binary_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "opaque.bin").write_bytes(b"\x00\xff\x00\xff")
    result = scan(tmp_path)
    assert result.returncode == 1
    assert "unapproved binary" in result.stdout


def test_gradle_wrapper_binary_must_match_its_reviewed_hash(tmp_path: Path) -> None:
    wrapper = tmp_path / "apps" / "android" / "gradle" / "wrapper" / "gradle-wrapper.jar"
    wrapper.parent.mkdir(parents=True)
    wrapper.write_bytes(b"\x00\xffnot-the-reviewed-wrapper")
    result = scan(tmp_path)
    assert result.returncode == 1
    assert "approved binary hash mismatch" in result.stdout


def test_repository_candidate_set_passes() -> None:
    result = scan(SCRIPT.parents[1])
    assert result.returncode == 0, result.stdout + result.stderr
