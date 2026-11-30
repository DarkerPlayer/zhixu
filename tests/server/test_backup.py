from __future__ import annotations

import hashlib
import os
from datetime import UTC, datetime
from io import BytesIO
from stat import S_IMODE

from zhixu_core.ingest import KnowledgeService
from zhixu_core.records import Record, RecordKind
from zhixu_core.storage import RecordStore
from zhixu_core.sync import SyncHub
from zhixu_server.backup import BackupManager


def test_backup_restores_database_assets_and_rotates_epoch(tmp_path) -> None:
    """A restored coordinator must preserve content while invalidating newer client cursors."""

    source = tmp_path / "source"
    source.mkdir()
    database = source / "zhixu.db"
    store = RecordStore(database)
    store.create(
        Record(
            record_id="11111111-1111-4111-8111-111111111111",
            workspace_id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
            kind=RecordKind.NOTE,
            source_device_id="fixture",
            occurred_at=datetime(2026, 11, 30, 1, tzinfo=UTC),
            source_timezone="UTC",
            created_at=datetime(2026, 11, 30, 1, tzinfo=UTC),
            body="backup fixture",
        )
    )
    old_epoch = SyncHub(database, hub_epoch="epoch-before-backup").hub_epoch
    content = b"synthetic attachment"
    digest = hashlib.sha256(content).hexdigest()
    asset = source / "assets" / "sha256" / digest[:2] / digest
    asset.parent.mkdir(parents=True)
    asset.write_bytes(content)
    archive = tmp_path / "backup.zip"

    receipt = BackupManager(source).create(archive)
    target = tmp_path / "restored"
    restored = BackupManager.restore(archive, target)

    assert receipt.record_count == 1
    assert restored.record_count == 1
    assert (
        RecordStore(target / "zhixu.db").get("11111111-1111-4111-8111-111111111111").body
        == "backup fixture"
    )
    assert (target / "assets" / "sha256" / digest[:2] / digest).read_bytes() == content
    assert SyncHub(target / "zhixu.db").hub_epoch != old_epoch


def test_backup_includes_originals_saved_by_the_real_knowledge_service(tmp_path) -> None:
    source = tmp_path / "source"
    service = KnowledgeService(source)
    content = b"synthetic service original"
    job_id = service.ingest_file(BytesIO(content), "fixture.txt", external_source_key="backup-test")
    record_id = service.get_job(job_id).record_id
    asset = service.get_asset(record_id)
    assert (source / "assets" / asset.sha256).read_bytes() == content

    archive = tmp_path / "service-backup.zip"
    receipt = BackupManager(source).create(archive)
    restored = tmp_path / "restored-service"
    BackupManager.restore(archive, restored)

    assert receipt.asset_count == 1
    assert (restored / "assets" / asset.sha256).read_bytes() == content
    if os.name != "nt":
        assert S_IMODE(archive.stat().st_mode) == 0o600
