from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path


class AuthenticationError(RuntimeError):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class Principal:
    workspace_id: str
    device_id: str
    scopes: frozenset[str]


class TokenStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS device_tokens (
                    token_hash TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    device_id TEXT NOT NULL,
                    scopes_json TEXT NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS pairing_codes (
                    code_hash TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    scopes_json TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    used INTEGER NOT NULL DEFAULT 0
                );
                """
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    @staticmethod
    def _hash(raw: str) -> str:
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def issue(self, workspace_id: str, device_id: str, scopes: set[str]) -> str:
        allowed = {"read", "write", "worker"}
        if not scopes or not scopes <= allowed:
            raise ValueError("token scopes are invalid")
        raw = "zx_" + secrets.token_urlsafe(32)
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO device_tokens(
                    token_hash, workspace_id, device_id, scopes_json, revoked
                ) VALUES (?, ?, ?, ?, 0)
                """,
                (
                    self._hash(raw),
                    workspace_id,
                    device_id,
                    json.dumps(sorted(scopes), separators=(",", ":")),
                ),
            )
        return raw

    def authenticate(self, raw: str, required_scope: str) -> Principal:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM device_tokens WHERE token_hash = ?", (self._hash(raw),)
            ).fetchone()
        if row is None or bool(row["revoked"]):
            raise AuthenticationError("invalid_token")
        scopes = frozenset(json.loads(row["scopes_json"]))
        if required_scope not in scopes:
            raise AuthenticationError("insufficient_scope")
        return Principal(row["workspace_id"], row["device_id"], scopes)

    def revoke(self, raw: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE device_tokens SET revoked = 1 WHERE token_hash = ?", (self._hash(raw),)
            )


class PairingService:
    def __init__(self, tokens: TokenStore) -> None:
        self.tokens = tokens

    def create(
        self,
        workspace_id: str,
        scopes: set[str],
        *,
        now: datetime | None = None,
        ttl: timedelta = timedelta(minutes=5),
    ) -> str:
        now = now or datetime.now(UTC)
        if ttl <= timedelta(0):
            raise ValueError("pairing code lifetime must be positive")
        code = secrets.token_urlsafe(9)
        with self.tokens._connect() as connection:
            connection.execute(
                """
                INSERT INTO pairing_codes(
                    code_hash, workspace_id, scopes_json, expires_at, used
                ) VALUES (?, ?, ?, ?, 0)
                """,
                (
                    self.tokens._hash(code),
                    workspace_id,
                    json.dumps(sorted(scopes), separators=(",", ":")),
                    (now + ttl).isoformat(),
                ),
            )
        return code

    def exchange(self, code: str, device_id: str, *, now: datetime | None = None) -> str:
        now = now or datetime.now(UTC)
        with self.tokens._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM pairing_codes WHERE code_hash = ?", (self.tokens._hash(code),)
            ).fetchone()
            if row is None or bool(row["used"]) or datetime.fromisoformat(row["expires_at"]) < now:
                raise AuthenticationError("invalid_pairing_code")
            updated = connection.execute(
                "UPDATE pairing_codes SET used = 1 WHERE code_hash = ? AND used = 0",
                (self.tokens._hash(code),),
            )
            if updated.rowcount != 1:
                raise AuthenticationError("invalid_pairing_code")
            workspace_id = row["workspace_id"]
            scopes = set(json.loads(row["scopes_json"]))
        return self.tokens.issue(workspace_id, device_id, scopes)
