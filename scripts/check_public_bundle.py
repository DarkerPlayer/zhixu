#!/usr/bin/env python3
"""Reject private or generated material before a public commit."""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
from pathlib import Path

IGNORED_PARTS = {
    ".git",
    ".gradle",
    ".pytest_cache",
    ".ruff_cache",
    ".tools",
    ".venv",
    "__pycache__",
    "build",
    "dist",
}
PRIVATE_PREFIXES = {("docs", "internal"), ("data",), ("models",)}
PRIVATE_SUFFIXES = {
    ".aab",
    ".apk",
    ".cer",
    ".crt",
    ".db",
    ".der",
    ".gguf",
    ".jks",
    ".key",
    ".keystore",
    ".m4a",
    ".mkv",
    ".mp3",
    ".mp4",
    ".onnx",
    ".p12",
    ".pem",
    ".pfx",
    ".safetensors",
    ".sqlite",
    ".sqlite3",
    ".wav",
    ".webm",
}
FILE_LIMIT = 5 * 1024 * 1024
ALLOWED_BINARY_HASHES = {
    Path("apps/android/gradle/wrapper/gradle-wrapper.jar"): (
        "498495120a03b9a6ab5d155f5de3c8f0d986a449153702fb80fc80e134484f17"
    )
}
ALLOW_MARKER = "public-scan: allow"

PERSONAL_PATH = re.compile(
    r"(?:"
    + re.escape("/" + "Users/")
    + r"[^/\s]+/|"
    + re.escape("/" + "home/")
    + r"[^/\s]+/|[A-Za-z]:[\\/]"
    + "Users"
    + r"[\\/][^\\/\s]+[\\/])"
)
CREDENTIAL = re.compile(
    "(?:"
    + "github_pat_"
    + r"[A-Za-z0-9_]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9_-]{20,}"
    + ")"
)
PRIVATE_KEY_HEADERS = ("-----BEGIN " + "PRIVATE KEY-----",) + tuple(
    "-----BEGIN " + kind + " PRIVATE KEY-----" for kind in ("RSA", "EC", "OPENSSH")
)


def candidate_files(root: Path) -> list[Path]:
    if (root / ".git").exists():
        result = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            cwd=root,
            check=True,
            capture_output=True,
        )
        return sorted(root / item for item in result.stdout.decode().split("\0") if item)
    return sorted(
        path
        for path in root.rglob("*")
        if path.is_file()
        and not any(part in IGNORED_PARTS for part in path.relative_to(root).parts)
    )


def scan(root: Path) -> list[str]:
    findings: list[str] = []
    for path in candidate_files(root):
        relative = path.relative_to(root)
        parts = relative.parts
        display = relative.as_posix()
        if path.is_symlink():
            findings.append(f"{display}: symbolic links are forbidden in the public bundle")
            continue
        if any(parts[: len(prefix)] == prefix for prefix in PRIVATE_PREFIXES):
            findings.append(f"{display}: private/generated directory must not be published")
        if path.name.startswith(".env") and path.name != ".env.example":
            findings.append(f"{display}: environment file must not be published")
        if path.suffix.lower() in PRIVATE_SUFFIXES:
            findings.append(f"{display}: generated data, media, key, or model file is forbidden")
        try:
            size = path.stat().st_size
        except OSError as error:
            findings.append(f"{display}: could not inspect file: {error}")
            continue
        if size > FILE_LIMIT and relative not in ALLOWED_BINARY_HASHES:
            findings.append(f"{display}: file exceeds the 5 MiB public source limit")
        if size > FILE_LIMIT:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            expected_hash = ALLOWED_BINARY_HASHES.get(relative)
            if expected_hash is None:
                findings.append(f"{display}: unapproved binary file")
            elif hashlib.sha256(path.read_bytes()).hexdigest() != expected_hash:
                findings.append(f"{display}: approved binary hash mismatch")
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            if ALLOW_MARKER in line:
                continue
            if PERSONAL_PATH.search(line):
                findings.append(f"{display}:{number}: personal absolute path")
            if CREDENTIAL.search(line) or any(header in line for header in PRIVATE_KEY_HEADERS):
                findings.append(f"{display}:{number}: credential-shaped value")
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    options = parser.parse_args()
    root = options.root.resolve()
    findings = scan(root)
    if findings:
        print("public bundle check failed:")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print("public bundle check passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
