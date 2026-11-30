from __future__ import annotations

import base64
import binascii
import hashlib
import json
import sqlite3
import unicodedata
from dataclasses import asdict
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from zhixu_core.ingest import KnowledgeService
from zhixu_core.processing import JobRequest, JobScheduler, StaleFence
from zhixu_core.records import Conflict, NotFound, Record, RecordKind
from zhixu_core.sync import Change, HubChanged, ResyncRequired, SyncHub

from .auth import AuthenticationError, Principal, TokenStore
from .settings import ServerSettings


class ChangeBody(BaseModel):
    schema_version: int = 1
    op_id: str
    record_id: str
    previous_op_id: str | None = None
    base_revision: int = Field(ge=0)
    operation: str
    payload: dict[str, Any]


class PushBody(BaseModel):
    hub_epoch: str
    changes: list[ChangeBody]


class JobBody(BaseModel):
    record_id: str
    input_revision: int = Field(ge=1)
    task_type: str
    profile_digest: str


class CaptureBody(BaseModel):
    record: dict[str, Any]
    assets: list[dict[str, Any]] = Field(default_factory=list, max_length=16)
    idempotency_key: str


class WorkerClaimBody(BaseModel):
    capabilities: list[str] = Field(min_length=1, max_length=32)


class WorkerCompleteBody(BaseModel):
    fence: int = Field(ge=1)
    current_revision: int = Field(ge=0)
    result: dict[str, Any]


def create_app(settings: ServerSettings) -> FastAPI:
    data_dir = Path(settings.data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    knowledge = KnowledgeService(data_dir, source_device_id="server-local")
    database = knowledge.records.path
    app = FastAPI(title="Zhixu", version="0.1.0")
    app.state.settings = settings
    app.state.knowledge = knowledge
    app.state.tokens = TokenStore(database)
    app.state.hub = SyncHub(database)
    app.state.jobs = JobScheduler(database)
    with app.state.knowledge.records._connect() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS api_idempotency (
                key_hash TEXT PRIMARY KEY,
                payload_digest TEXT NOT NULL,
                response_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS api_record_assets (
                record_id TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                mime TEXT NOT NULL,
                bytes INTEGER NOT NULL,
                original_filename TEXT NOT NULL,
                PRIMARY KEY(record_id, sha256)
            );
            """
        )

    def require_scope(scope: str):
        def dependency(authorization: Annotated[str | None, Header()] = None) -> Principal:
            if not authorization or not authorization.startswith("Bearer "):
                raise HTTPException(status_code=401, detail="missing_token")
            try:
                return app.state.tokens.authenticate(authorization[7:], scope)
            except AuthenticationError as error:
                status = 403 if error.reason == "insufficient_scope" else 401
                raise HTTPException(status_code=status, detail=error.reason) from error

        return dependency

    @app.exception_handler(NotFound)
    async def not_found(_request, error: NotFound):
        return JSONResponse(status_code=404, content={"detail": str(error)})

    @app.exception_handler(Conflict)
    async def conflict(_request, error: Conflict):
        return JSONResponse(status_code=409, content={"detail": str(error)})

    def require_workspace(principal: Principal) -> None:
        if principal.workspace_id != app.state.knowledge.workspace_id:
            raise HTTPException(status_code=403, detail="wrong_workspace")

    def validate_key(value: str) -> str:
        if not value:
            raise HTTPException(status_code=422, detail="idempotency_key_required")
        try:
            length = len(value.encode("utf-8"))
        except UnicodeEncodeError as error:
            raise HTTPException(status_code=422, detail="invalid_idempotency_key") from error
        if length > 256 or any(unicodedata.category(char) == "Cc" for char in value):
            raise HTTPException(status_code=422, detail="invalid_idempotency_key")
        return value

    def parse_record(value: dict[str, Any]) -> Record:
        required = {
            "schema_version",
            "record_id",
            "workspace_id",
            "kind",
            "source_device_id",
            "occurred_at",
            "source_timezone",
            "created_at",
            "body",
            "tags",
            "local_revision",
            "revision",
            "deleted",
        }
        allowed = required | {"external_source_key"}
        if not required <= value.keys() or not value.keys() <= allowed:
            raise HTTPException(status_code=422, detail="record_contract_mismatch")
        try:
            record = Record(
                schema_version=value["schema_version"],
                record_id=value["record_id"],
                workspace_id=value["workspace_id"],
                kind=RecordKind(value["kind"]),
                source_device_id=value["source_device_id"],
                external_source_key=value.get("external_source_key"),
                occurred_at=datetime.fromisoformat(value["occurred_at"]),
                source_timezone=value["source_timezone"],
                created_at=datetime.fromisoformat(value["created_at"]),
                body=value["body"],
                tags=tuple(value["tags"]),
                local_revision=value["local_revision"],
                revision=value["revision"],
                deleted=value["deleted"],
            )
            app.state.knowledge.records._validate_record(record)
        except (KeyError, TypeError, ValueError) as error:
            raise HTTPException(status_code=422, detail="invalid_record") from error
        if record.local_revision != 1 or record.revision != 0 or record.deleted:
            raise HTTPException(status_code=422, detail="capture_requires_new_live_record")
        return record

    def record_response(record: Record) -> dict[str, Any]:
        return {
            "schema_version": record.schema_version,
            "record_id": record.record_id,
            "workspace_id": record.workspace_id,
            "kind": record.kind.value,
            "source_device_id": record.source_device_id,
            "external_source_key": record.external_source_key,
            "occurred_at": record.occurred_at.isoformat(),
            "source_timezone": record.source_timezone,
            "created_at": record.created_at.isoformat(),
            "body": record.body,
            "tags": list(record.tags),
            "local_revision": record.local_revision,
            "revision": record.revision,
            "deleted": record.deleted,
        }

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/v1/capabilities")
    def capabilities() -> dict[str, object]:
        features = ["storage", "sync", "jobs", "backup"]
        return {
            "schema_version": 1,
            "node_id": "server",
            "roles": ["hub"],
            "features": features,
            "profile": settings.profile,
            "hub_epoch": app.state.hub.hub_epoch,
            "feature_status": {"asr": False, "ocr": False, "gpu": False},
        }

    @app.post("/v1/records/capture")
    def capture_record(
        body: CaptureBody,
        principal: Principal = Depends(require_scope("write")),
    ) -> dict[str, Any]:
        require_workspace(principal)
        idempotency_key = validate_key(body.idempotency_key)
        canonical = json.dumps(
            body.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        payload_digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        key_hash = hashlib.sha256(
            f"{principal.workspace_id}\0{idempotency_key}".encode()
        ).hexdigest()
        with app.state.knowledge.records._connect() as connection:
            known = connection.execute(
                "SELECT * FROM api_idempotency WHERE key_hash = ?", (key_hash,)
            ).fetchone()
        if known is not None:
            if known["payload_digest"] != payload_digest:
                raise HTTPException(status_code=409, detail="idempotency_key_reused")
            return json.loads(known["response_json"])

        record = parse_record(body.record)
        if record.workspace_id != principal.workspace_id:
            raise HTTPException(status_code=403, detail="wrong_workspace")
        assets: list[dict[str, Any]] = []
        for item in body.assets:
            required = {
                "schema_version",
                "record_id",
                "mime",
                "original_filename",
                "sha256",
                "bytes",
                "data",
            }
            if item.keys() != required or item["schema_version"] != 1:
                raise HTTPException(status_code=422, detail="asset_contract_mismatch")
            filename = item["original_filename"]
            if (
                item["record_id"] != record.record_id
                or not isinstance(filename, str)
                or not 1 <= len(filename) <= 255
                or filename in {".", ".."}
                or any(char in "/\\" or unicodedata.category(char) == "Cc" for char in filename)
            ):
                raise HTTPException(status_code=422, detail="invalid_asset")
            try:
                content = base64.b64decode(item["data"], validate=True)
            except (binascii.Error, TypeError, ValueError) as error:
                raise HTTPException(status_code=422, detail="invalid_asset_data") from error
            if len(content) > 25 * 1024 * 1024 or item["bytes"] != len(content):
                raise HTTPException(status_code=413, detail="asset_too_large_or_truncated")
            digest = hashlib.sha256(content).hexdigest()
            if item["sha256"] != digest:
                raise HTTPException(status_code=422, detail="asset_hash_mismatch")
            saved_digest, saved_size = app.state.knowledge.save_original(BytesIO(content))
            if (saved_digest, saved_size) != (digest, len(content)):
                raise HTTPException(status_code=500, detail="asset_commit_failed")
            assets.append({key: item[key] for key in required - {"data", "schema_version"}})

        persisted = app.state.knowledge.records.create(record)
        if persisted != record:
            raise Conflict("capture identity already belongs to different content")
        response = record_response(persisted)
        response_json = json.dumps(response, ensure_ascii=False, sort_keys=True)
        with app.state.knowledge.records._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            for asset in assets:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO api_record_assets(
                        record_id, sha256, mime, bytes, original_filename
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        record.record_id,
                        asset["sha256"],
                        asset["mime"],
                        asset["bytes"],
                        asset["original_filename"],
                    ),
                )
            try:
                connection.execute(
                    """
                    INSERT INTO api_idempotency(key_hash, payload_digest, response_json)
                    VALUES (?, ?, ?)
                    """,
                    (key_hash, payload_digest, response_json),
                )
            except sqlite3.IntegrityError as error:
                known = connection.execute(
                    "SELECT * FROM api_idempotency WHERE key_hash = ?", (key_hash,)
                ).fetchone()
                if known is None or known["payload_digest"] != payload_digest:
                    raise HTTPException(status_code=409, detail="idempotency_key_reused") from error
                return json.loads(known["response_json"])
        return response

    @app.get("/v1/search")
    def search(
        q: str = Query(min_length=1, max_length=512),
        limit: int = Query(default=20, ge=1, le=200),
        principal: Principal = Depends(require_scope("read")),
    ) -> list[dict[str, Any]]:
        require_workspace(principal)
        return [
            asdict(hit) | {"citation_id": hit.citation_id}
            for hit in app.state.knowledge.search(q, limit)
        ]

    @app.get("/v1/evidence/{citation_id}")
    def read_evidence(
        citation_id: str,
        principal: Principal = Depends(require_scope("read")),
    ) -> dict[str, Any]:
        require_workspace(principal)
        record_id, separator, revision = citation_id.partition(":")
        if not separator or not revision.isascii() or not revision.isdecimal():
            raise HTTPException(status_code=422, detail="invalid_citation_id")
        record = app.state.knowledge.records.get(record_id)
        if record.workspace_id != principal.workspace_id:
            raise HTTPException(status_code=404, detail="citation_not_found")
        local_revision = int(revision)
        return {
            "schema_version": 1,
            "citation_id": citation_id,
            "record_id": record_id,
            "local_revision": local_revision,
            "body": app.state.knowledge.read_version(record_id, local_revision),
        }

    @app.post("/v1/sync/push")
    def sync_push(
        body: PushBody,
        principal: Principal = Depends(require_scope("write")),
    ) -> dict[str, object]:
        require_workspace(principal)
        receipts = []
        try:
            for item in body.changes:
                receipt = app.state.hub.push(
                    Change(
                        op_id=item.op_id,
                        record_id=item.record_id,
                        base_revision=item.base_revision,
                        operation=item.operation,
                        payload=item.payload,
                        previous_op_id=item.previous_op_id,
                        schema_version=item.schema_version,
                    ),
                    hub_epoch=body.hub_epoch,
                )
                receipts.append(asdict(receipt))
        except HubChanged as error:
            raise HTTPException(
                status_code=409,
                detail={"error": "hub_changed", "hub_epoch": error.current_epoch},
            ) from error
        return {"receipts": receipts}

    @app.get("/v1/sync/pull")
    def sync_pull(
        hub_epoch: str,
        after_seq: int = Query(ge=0),
        limit: int = Query(default=100, ge=1, le=1000),
        principal: Principal = Depends(require_scope("read")),
    ) -> dict[str, object]:
        require_workspace(principal)
        try:
            changes = app.state.hub.pull(after_seq=after_seq, limit=limit, hub_epoch=hub_epoch)
        except HubChanged as error:
            raise HTTPException(
                status_code=409,
                detail={"error": "hub_changed", "hub_epoch": error.current_epoch},
            ) from error
        except ResyncRequired as error:
            raise HTTPException(status_code=410, detail="resync_required") from error
        return {
            "changes": [
                {
                    "seq": item.seq,
                    "revision": item.revision,
                    "change": asdict(item.change),
                }
                for item in changes
            ],
            "next_seq": after_seq if not changes else changes[-1].seq,
        }

    @app.post("/v1/jobs")
    def submit_job(
        body: JobBody,
        principal: Principal = Depends(require_scope("write")),
    ) -> dict[str, object]:
        require_workspace(principal)
        app.state.knowledge.read_version(body.record_id, body.input_revision)
        job = app.state.jobs.submit(
            JobRequest(
                record_id=body.record_id,
                input_revision=body.input_revision,
                task_type=body.task_type,
                profile_digest=body.profile_digest,
            )
        )
        return {
            "schema_version": 1,
            "job_id": job.job_id,
            "record_id": body.record_id,
            "input_revision": body.input_revision,
            "task_type": body.task_type,
            "profile_digest": body.profile_digest,
            "status": job.status,
            "attempt": 0,
            "lease_until": None,
            "fence": 0,
            "error": None,
        }

    @app.post("/v1/worker/claim")
    def claim_job(
        body: WorkerClaimBody,
        principal: Principal = Depends(require_scope("worker")),
    ) -> dict[str, Any] | None:
        require_workspace(principal)
        lease = app.state.jobs.claim(principal.device_id, set(body.capabilities))
        if lease is None:
            return None
        return {
            "job_id": lease.job_id,
            "worker_id": lease.worker_id,
            "fence": lease.fence,
            "lease_until": lease.lease_until.isoformat(),
            "request": asdict(lease.request),
        }

    @app.post("/v1/worker/{job_id}/complete")
    def complete_job(
        job_id: str,
        body: WorkerCompleteBody,
        principal: Principal = Depends(require_scope("worker")),
    ) -> dict[str, Any]:
        require_workspace(principal)
        try:
            job = app.state.jobs.get(job_id)
        except KeyError as error:
            raise HTTPException(status_code=404, detail="job_not_found") from error
        current = app.state.knowledge.records.get(job.request.record_id)
        try:
            finished = app.state.jobs.finish(
                job_id,
                body.fence,
                body.result,
                current_revision=current.local_revision,
            )
        except StaleFence as error:
            raise HTTPException(status_code=409, detail="stale_fence") from error
        return asdict(finished)

    return app
