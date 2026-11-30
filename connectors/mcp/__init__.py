"""Local stdio MCP bridge for scoped Zhixu connectors."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import UTC, datetime
from typing import TextIO
from uuid import UUID, uuid4

from zhixu_client import validate_external_id
from zhixu_core import Conflict, NotFound, Record, RecordKind, RecordStore
from zhixu_core.retrieval import Retrieval

_PROTOCOLS = ("2024-11-05", "2025-03-26", "2025-06-18")
_CONNECTOR_VERSION = "0.1.0"
_MAX_TEXT_BYTES = 256 * 1024
_MAX_REQUEST_CHARS = 2 * 1024 * 1024

_CAPTURE = {
    "name": "capture_text",
    "description": "Persist text locally with a connector-scoped external ID.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "external_id": {"type": "string", "minLength": 1, "maxLength": 256},
            "text": {"type": "string", "minLength": 1, "maxLength": _MAX_TEXT_BYTES},
        },
        "required": ["external_id", "text"],
        "additionalProperties": False,
    },
}
_SEARCH = {
    "name": "knowledge_search",
    "description": "Search the selected workspace for evidence.",
    "inputSchema": {
        "type": "object",
        "properties": {"query": {"type": "string", "minLength": 1}},
        "required": ["query"],
        "additionalProperties": False,
    },
}
_READ = {
    "name": "read_chunk",
    "description": "Read an evidence reference returned by knowledge_search.",
    "inputSchema": {
        "type": "object",
        "properties": {"citation_id": {"type": "string", "minLength": 1}},
        "required": ["citation_id"],
        "additionalProperties": False,
    },
}


class McpBridge:
    """The transport calls domain services in-process through scoped operations."""

    def __init__(
        self,
        store: RecordStore,
        workspace_id: str,
        connector_id: str,
        *,
        allow_read: bool = False,
    ) -> None:
        self.store = store
        self.workspace_id = str(UUID(workspace_id))
        self.connector_id = validate_external_id(connector_id)
        if len(self.connector_id) > 128:
            raise ValueError("connector_id exceeds 128 characters")
        self._tools = {_CAPTURE["name"]: (_CAPTURE, self.capture_text)}
        if allow_read:
            self._retrieval = Retrieval(store, self.workspace_id)
            self._tools[_SEARCH["name"]] = (_SEARCH, self._search)
            self._tools[_READ["name"]] = (_READ, self._read_evidence)

    def _search(self, query: str) -> list[dict]:
        return [
            {**asdict(hit), "citation_id": hit.citation_id}
            for hit in self._retrieval.search(query, limit=20)
        ]

    def _read_evidence(self, citation_id: str) -> dict:
        record_id, separator, revision = citation_id.partition(":")
        if not separator or not revision.isascii() or not revision.isdecimal():
            raise ValueError("invalid citation_id")
        if not 0 < len(revision) <= 19:
            raise ValueError("invalid citation revision")
        record = self.store.get(str(UUID(record_id)))
        if record.workspace_id != self.workspace_id:
            raise NotFound("citation is unavailable in this workspace")
        if record.deleted or record.local_revision != int(revision):
            raise Conflict("stale citation; search again for the current revision")
        return {
            "record_id": record.record_id,
            "local_revision": record.local_revision,
            "body": self._retrieval.read_version(record.record_id, record.local_revision),
        }

    def capture_text(self, *, external_id: str, text: str) -> dict:
        external_id = validate_external_id(external_id)
        if (
            not isinstance(text, str)
            or not text.strip()
            or len(text.encode("utf-8")) > _MAX_TEXT_BYTES
        ):
            raise ValueError("text must be non-empty and at most 256 KiB in UTF-8")
        known_id = self.store.find_external_record_id(
            self.workspace_id, self.connector_id, external_id
        )
        if known_id is not None:
            return {"schema_version": 1, "record_id": known_id}
        now = datetime.now(UTC)
        try:
            record = self.store.create(
                Record(
                    record_id=str(uuid4()),
                    workspace_id=self.workspace_id,
                    kind=RecordKind.NOTE,
                    source_device_id=self.connector_id,
                    external_source_key=external_id,
                    occurred_at=now,
                    source_timezone="UTC",
                    created_at=now,
                    body=text,
                )
            )
        except Conflict:
            known_id = self.store.find_external_record_id(
                self.workspace_id, self.connector_id, external_id
            )
            if known_id is None:
                raise
            return {"schema_version": 1, "record_id": known_id}
        return {"schema_version": 1, "record_id": record.record_id}

    def _tool_result(self, params: dict) -> dict:
        is_error = False
        try:
            tool = self._tools.get(params.get("name"))
            if tool is None:
                raise ValueError("tool is unavailable for this connector")
            schema, function = tool
            arguments = params.get("arguments", {})
            if not isinstance(arguments, dict) or (
                arguments.keys() != set(schema["inputSchema"]["required"])
            ):
                raise ValueError("tool arguments do not match its input schema")
            if any(not isinstance(value, str) or not value for value in arguments.values()):
                raise ValueError("tool arguments must be non-empty strings")
            result = json.dumps(function(**arguments), ensure_ascii=False, allow_nan=False)
        except (ValueError, Conflict, NotFound) as error:
            is_error = True
            result = str(error)
        except Exception:
            is_error = True
            result = "local domain operation failed"
        return {"content": [{"type": "text", "text": result}], "isError": is_error}

    def dispatch(self, request: object) -> dict | None:
        def error(code: int, message: str, request_id: str | int | None = None) -> dict:
            return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}

        if (
            not isinstance(request, dict)
            or request.get("jsonrpc") != "2.0"
            or not isinstance(request.get("method"), str)
        ):
            return error(-32600, "Invalid Request")
        if "id" not in request:
            return None
        request_id = request["id"]
        if type(request_id) not in {int, str}:
            return error(-32600, "Invalid Request")
        method = request["method"]
        params = request.get("params", {})
        if not isinstance(params, dict):
            return error(-32602, "Invalid params", request_id)

        match method:
            case "initialize":
                protocol = params.get("protocolVersion")
                result = {
                    "protocolVersion": protocol if protocol in _PROTOCOLS else _PROTOCOLS[-1],
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "zhixu", "version": _CONNECTOR_VERSION},
                }
            case "ping":
                result = {}
            case "tools/list":
                result = {"tools": [schema for schema, _ in self._tools.values()]}
            case "tools/call":
                result = self._tool_result(params)
            case _:
                return error(-32601, "Method not found", request_id)
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def serve(self, source: TextIO, destination: TextIO) -> None:
        while line := source.readline(_MAX_REQUEST_CHARS + 1):
            if len(line) > _MAX_REQUEST_CHARS:
                while line and not line.endswith("\n"):
                    line = source.readline(_MAX_REQUEST_CHARS + 1)
                reply = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32600, "message": "Request is too large"},
                }
            else:
                try:
                    reply = self.dispatch(json.loads(line))
                except (ValueError, RecursionError):
                    reply = {
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32700, "message": "Parse error"},
                    }
            if reply is not None:
                destination.write(json.dumps(reply, ensure_ascii=True) + "\n")
                destination.flush()
