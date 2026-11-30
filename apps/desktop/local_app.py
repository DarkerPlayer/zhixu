from __future__ import annotations

import argparse
import json
import os
import secrets
import socket
import sys
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from threading import Thread
from urllib.parse import parse_qs

import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from platformdirs import user_data_path
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages/core"))

from zhixu_core.ingest import ImportRequest, KnowledgeService  # noqa: E402
from zhixu_core.insights import build_weekly_insight  # noqa: E402
from zhixu_core.platform import WorkspaceBusy, workspace_lock  # noqa: E402
from zhixu_core.records import Conflict, NotFound  # noqa: E402

UI = ROOT / "packages/web-ui"
_MAX_JSON_BYTES = 2 * 1024 * 1024
_MAX_MULTIPART_BYTES = 32 * 1024 * 1024


class BodyTooLarge(MultiPartException):
    pass


async def bounded_stream(request: Request, limit: int):
    length = request.headers.get("content-length")
    if length is not None and int(length) > limit:
        raise BodyTooLarge("Request body exceeds the import size limit")
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise BodyTooLarge("Request body exceeds the import size limit")
        yield chunk


def matches_token(candidate: str, token: str) -> bool:
    return secrets.compare_digest(candidate.encode(), token.encode())


class NoteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=1024 * 1024)
    external_source_key: str | None = Field(default=None, max_length=256)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def create_app(
    service: KnowledgeService,
    instance_id: str,
    session_token: str,
    *,
    clock: Callable[[], datetime] = _utc_now,
) -> FastAPI:
    app = FastAPI(title="知序本地工作台", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def protect_local_access(request: Request, call_next):
        origin = request.headers.get("origin")
        expected_origin = f"{request.url.scheme}://{request.url.netloc}"
        if request.method not in {"GET", "HEAD", "OPTIONS"} and (
            request.headers.get("sec-fetch-site") == "cross-site"
            or (origin is not None and origin != expected_origin)
        ):
            return JSONResponse({"detail": "Cross-origin write denied"}, status_code=403)
        path = request.url.path
        if path == "/api" or path.startswith("/api/"):
            authorization = request.headers.get("authorization", "")
            authorized = matches_token(authorization, f"Bearer {session_token}")
            if (
                not authorized
                and request.method == "POST"
                and (
                    path == "/api/export"
                    or (path.startswith("/api/records/") and path.endswith("/original"))
                )
            ):
                try:
                    body = bytearray()
                    async for chunk in bounded_stream(request, 1024):
                        body.extend(chunk)
                    (token,) = parse_qs(body.decode(), max_num_fields=1).get("session", [""])
                    authorized = matches_token(token, session_token)
                except BodyTooLarge as error:
                    return JSONResponse({"detail": error.message}, status_code=413)
                except ValueError:
                    return JSONResponse({"detail": "Invalid download request"}, status_code=400)
            if not authorized:
                return JSONResponse(
                    {"detail": "Open the workbench from the desktop launcher to sign in"},
                    status_code=401,
                    headers={"Cache-Control": "no-store"},
                )
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; "
            "frame-ancestors 'none'; form-action 'self'"
        )
        return response

    @app.exception_handler(NotFound)
    async def not_found(_request: Request, error: NotFound):
        return JSONResponse({"detail": str(error)}, status_code=404)

    @app.exception_handler(Conflict)
    async def conflict(_request: Request, error: Conflict):
        return JSONResponse({"detail": str(error)}, status_code=409)

    @app.exception_handler(ValueError)
    async def invalid(_request: Request, error: ValueError):
        return JSONResponse({"detail": str(error)}, status_code=400)

    @app.get("/")
    def index():
        return FileResponse(UI / "index.html")

    app.mount("/ui-assets", StaticFiles(directory=UI / "assets"), name="web-ui")

    @app.get("/healthz")
    def health():
        return {"status": "ok", "instance_id": instance_id}

    @app.post("/session", status_code=204)
    def start_session(request: Request):
        authorization = request.headers.get("authorization", "")
        if not matches_token(authorization, f"Bearer {session_token}"):
            raise HTTPException(401, "Invalid desktop session")
        return Response(status_code=204)

    @app.get("/api/records")
    def records():
        return [asdict(record) for record in service.list_records()]

    @app.get("/api/records/{record_id}/original")
    @app.post("/api/records/{record_id}/original")
    def original(record_id: str):
        asset = service.get_asset(record_id)
        path = service.asset_dir / asset.sha256
        if not path.is_file():
            raise NotFound("the saved original is unavailable")
        return FileResponse(
            path, media_type="application/octet-stream", filename=asset.original_filename
        )

    @app.post("/api/imports", status_code=201)
    async def save_import(request: Request):
        content_type = request.headers.get("content-type", "").partition(";")[0].lower()
        try:
            if content_type == "multipart/form-data":
                parser = MultiPartParser(
                    request.headers,
                    bounded_stream(request, _MAX_MULTIPART_BYTES),
                    max_files=1,
                    max_fields=0,
                )
                form = await parser.parse()
                try:
                    upload = form.get("file")
                    if not isinstance(upload, UploadFile) or not upload.filename:
                        raise HTTPException(400, "Provide one file in the file field")
                    job_id = await run_in_threadpool(
                        service.ingest_file, upload.file, upload.filename
                    )
                finally:
                    await form.close()
            elif content_type == "application/json":
                body = bytearray()
                async for chunk in bounded_stream(request, _MAX_JSON_BYTES):
                    body.extend(chunk)
                note = NoteInput.model_validate_json(body)
                job_id = await run_in_threadpool(service.ingest, ImportRequest(**note.model_dump()))
            else:
                raise HTTPException(415, "Use application/json or multipart/form-data")
        except BodyTooLarge as error:
            raise HTTPException(413, error.message) from error
        except MultiPartException as error:
            raise HTTPException(400, error.message) from error
        except ValidationError as error:
            raise HTTPException(400, "Provide a valid JSON note") from error
        return asdict(await run_in_threadpool(service.get_job, job_id))

    @app.get("/api/search")
    def search(q: str = Query(max_length=512), limit: int = Query(default=20, ge=1, le=200)):
        return [asdict(hit) | {"citation_id": hit.citation_id} for hit in service.search(q, limit)]

    @app.get("/api/citations/{record_id}/{local_revision}")
    def citation(record_id: str, local_revision: int):
        return {
            "record_id": record_id,
            "local_revision": local_revision,
            "body": service.read_version(record_id, local_revision),
        }

    @app.get("/api/jobs")
    def jobs():
        return [asdict(job) for job in service.list_jobs()]

    @app.get("/api/insights/weekly")
    def weekly_insight(
        offset_minutes: int = Query(default=0, ge=-840, le=840),
    ):
        return asdict(
            build_weekly_insight(
                service.list_records(),
                now=clock(),
                offset_minutes=offset_minutes,
            )
        )

    @app.get("/api/export")
    @app.post("/api/export")
    def export():
        temporary = TemporaryDirectory(prefix="zhixu-export-")
        try:
            target = Path(temporary.name) / "zhixu-workspace.zip"
            service.export_workspace(target)
            return FileResponse(
                target, filename=target.name, background=BackgroundTask(temporary.cleanup)
            )
        except BaseException:
            temporary.cleanup()
            raise

    return app


def main() -> int:
    arguments = argparse.ArgumentParser(description="Run the Zhixu PC workspace on loopback")
    arguments.add_argument("--workspace", type=Path, default=user_data_path("Zhixu") / "workspace")
    arguments.add_argument("--port", type=int, default=0)
    arguments.add_argument("--ready-file", type=Path)
    arguments.add_argument("--watch-stdin", action="store_true")
    options = arguments.parse_args()
    if not 0 <= options.port <= 65535:
        arguments.error("port must be between 0 and 65535")

    try:
        with workspace_lock(options.workspace / "workspace.lock"), socket.socket() as listener:
            listener.bind(("127.0.0.1", options.port))
            listener.listen()
            port = listener.getsockname()[1]
            instance_id = secrets.token_hex(16)
            session_token = secrets.token_urlsafe(32)
            service = KnowledgeService(options.workspace)
            server = uvicorn.Server(
                uvicorn.Config(
                    create_app(service, instance_id, session_token),
                    access_log=False,
                    proxy_headers=False,
                    timeout_graceful_shutdown=3,
                )
            )
            if options.watch_stdin:

                def watch_parent():
                    while sys.stdin.buffer.read(1):
                        pass
                    server.should_exit = True

                Thread(target=watch_parent, daemon=True).start()
            if options.ready_file is not None:
                with NamedTemporaryFile(
                    mode="w", encoding="utf-8", dir=options.ready_file.parent, delete=False
                ) as temporary:
                    staging = Path(temporary.name)
                    json.dump(
                        {
                            "port": port,
                            "instance_id": instance_id,
                            "session_token": session_token,
                        },
                        temporary,
                    )
                try:
                    os.replace(staging, options.ready_file)
                finally:
                    staging.unlink(missing_ok=True)
            else:
                print(f"http://127.0.0.1:{port}/#session={session_token}", flush=True)
            server.run(sockets=[listener])
    except (OSError, WorkspaceBusy) as error:
        print(f"Could not start the local workspace: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
