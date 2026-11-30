from __future__ import annotations

import hashlib
import os
from stat import S_IMODE

import pytest
from zhixu_core.sync import AssetHashMismatch, AssetStore


def test_interrupted_asset_upload_resumes_and_verifies_hash(tmp_path) -> None:
    """Completing a partial or corrupt upload must never claim the original is saved."""

    content = b"synthetic-asset-content"
    digest = hashlib.sha256(content).hexdigest()
    store = AssetStore(tmp_path / "assets")
    store.put_part(digest, 1, content[10:])
    store.put_part(digest, 0, content[:10])

    completed = store.complete(digest, total_parts=2)

    assert completed.read_bytes() == content
    assert store.has(digest)


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
def test_asset_store_defaults_to_owner_only_permissions(tmp_path) -> None:
    content = b"private synthetic asset"
    digest = hashlib.sha256(content).hexdigest()
    store = AssetStore(tmp_path / "assets")
    part = store.put_part(digest, 0, content)
    part_mode = S_IMODE(part.stat().st_mode)
    committed = store.complete(digest, total_parts=1)

    assert S_IMODE(store.root.stat().st_mode) == 0o700
    assert S_IMODE(store.committed.stat().st_mode) == 0o700
    assert S_IMODE(committed.parent.stat().st_mode) == 0o700
    assert part_mode == 0o600
    assert S_IMODE(committed.stat().st_mode) == 0o600


def test_wrong_asset_hash_keeps_upload_incomplete(tmp_path) -> None:
    """A hash mismatch must leave no committed asset at the claimed digest."""

    expected = hashlib.sha256(b"expected").hexdigest()
    store = AssetStore(tmp_path / "assets")
    store.put_part(expected, 0, b"corrupt")

    with pytest.raises(AssetHashMismatch):
        store.complete(expected, total_parts=1)

    assert store.has(expected) is False


def test_complete_replays_from_verified_committed_asset_after_parts_are_removed(tmp_path) -> None:
    content = b"synthetic retry with verified original"
    digest = hashlib.sha256(content).hexdigest()
    store = AssetStore(tmp_path / "assets")
    store.put_part(digest, 0, content[:9])
    store.put_part(digest, 1, content[9:])
    committed = store.complete(digest, total_parts=2)
    assert not (store.uploads / digest).exists()

    reopened = AssetStore(store.root)
    assert reopened.complete(digest, total_parts=2) == committed
    assert committed.read_bytes() == content


def test_complete_checks_hash_of_existing_committed_asset(tmp_path) -> None:
    content = b"synthetic original"
    digest = hashlib.sha256(content).hexdigest()
    store = AssetStore(tmp_path / "assets")
    store.put_part(digest, 0, content)
    committed = store.complete(digest, total_parts=1)
    committed.write_bytes(b"synthetic disk corruption")

    with pytest.raises(AssetHashMismatch):
        store.complete(digest, total_parts=1)

    store.put_part(digest, 0, content)
    assert store.complete(digest, total_parts=1).read_bytes() == content


def test_complete_rechecks_committed_asset_when_concurrent_upload_cleans_parts(
    tmp_path, monkeypatch
) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path
    from threading import Event, current_thread, main_thread

    content = b"synthetic concurrent completion"
    digest = hashlib.sha256(content).hexdigest()
    store = AssetStore(tmp_path / "assets")
    first_part = store.put_part(digest, 0, content)
    reading_part = Event()
    committed = Event()
    open_path = Path.open

    def interleave_part_read(path, *args, **kwargs):
        if path == first_part and current_thread() is not main_thread():
            reading_part.set()
            assert committed.wait(timeout=5)
        return open_path(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", interleave_part_read)
    with ThreadPoolExecutor(max_workers=1) as executor:
        retry = executor.submit(store.complete, digest, total_parts=1)
        try:
            assert reading_part.wait(timeout=5)
            first = store.complete(digest, total_parts=1)
        finally:
            committed.set()
        assert retry.result(timeout=5) == first
    assert first.read_bytes() == content
