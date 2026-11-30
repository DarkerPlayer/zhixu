from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

import uvicorn
from platformdirs import user_data_path

from .app import create_app
from .backup import BackupManager
from .settings import ServerSettings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="zhixu-server")
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="initialize one local workspace and admin token")
    init.add_argument("--data-dir", type=Path, default=user_data_path("ZhixuServer"))
    init.add_argument("--profile", choices=("storage", "cpu", "gpu"), default="storage")
    init.add_argument("--device-id", default="server-admin")

    serve = commands.add_parser("serve", help="serve the authenticated API")
    serve.add_argument("--data-dir", type=Path, default=user_data_path("ZhixuServer"))
    serve.add_argument("--profile", choices=("storage", "cpu", "gpu"), default="storage")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)

    backup = commands.add_parser("backup", help="create a consistent database and asset backup")
    backup.add_argument("--data-dir", type=Path, default=user_data_path("ZhixuServer"))
    backup.add_argument("archive", type=Path)

    restore = commands.add_parser("restore", help="restore into an empty directory")
    restore.add_argument("archive", type=Path)
    restore.add_argument("target", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    options = build_parser().parse_args(argv)
    if options.command == "init":
        app = create_app(ServerSettings(options.data_dir, options.profile))
        token = app.state.tokens.issue(
            app.state.knowledge.workspace_id,
            options.device_id,
            {"read", "write", "worker"},
        )
        print(
            json.dumps(
                {
                    "data_dir": str(options.data_dir.resolve()),
                    "workspace_id": app.state.knowledge.workspace_id,
                    "hub_epoch": app.state.hub.hub_epoch,
                    "token": token,
                },
                ensure_ascii=False,
            )
        )
        return 0
    if options.command == "serve":
        settings = ServerSettings(options.data_dir, options.profile, options.host, options.port)
        uvicorn.run(
            create_app(settings),
            host=settings.host,
            port=settings.port,
            proxy_headers=False,
        )
        return 0
    if options.command == "backup":
        print(json.dumps(asdict(BackupManager(options.data_dir).create(options.archive))))
        return 0
    if options.command == "restore":
        print(json.dumps(asdict(BackupManager.restore(options.archive, options.target))))
        return 0
    raise AssertionError(options.command)
