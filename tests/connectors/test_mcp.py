import json
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from zhixu_core import RecordStore

ROOT = Path(__file__).resolve().parents[2]


def test_stdio_mcp_calls_domain_and_limits_write_only_connector(tmp_path):
    workspace = str(uuid4())
    database = tmp_path / "records.sqlite3"
    messages = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {
                    "name": "test",
                    "version": "1",
                },
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        *[
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            }
            for request_id, name, arguments in [
                (3, "capture_text", {"external_id": "demo-1", "text": "合成资料"}),
                (4, "capture_text", {"external_id": "demo-1", "text": "重复事件"}),
                (5, "knowledge_search", {"query": "合成"}),
                (6, "capture_text", {"external_id": "invalid\n", "text": "合成"}),
            ]
        ],
    ]
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "connectors.mcp",
            "--database",
            str(database),
            "--workspace",
            workspace,
            "--connector-id",
            "synthetic",
        ],
        input="".join(json.dumps(message) + "\n" for message in messages),
        capture_output=True,
        text=True,
        check=True,
        cwd=ROOT,
        timeout=10,
        env={
            **os.environ,
            "PYTHONPATH": os.pathsep.join(
                str(ROOT / path) for path in ("packages/core", "packages/python-client")
            ),
        },
    )
    replies = [json.loads(line) for line in completed.stdout.splitlines()]
    assert [reply["id"] for reply in replies] == [1, 2, 3, 4, 5, 6]
    assert replies[0]["result"]["protocolVersion"] == "2024-11-05"
    assert [tool["name"] for tool in replies[1]["result"]["tools"]] == ["capture_text"]
    capture = json.loads(replies[2]["result"]["content"][0]["text"])
    retry = json.loads(replies[3]["result"]["content"][0]["text"])
    assert retry == capture
    store = RecordStore(database)
    assert store.count_records() == 1
    assert store.get(capture["record_id"]).body == "合成资料"
    assert replies[4]["result"]["isError"]
    assert replies[5]["result"]["isError"]


def test_read_enabled_mcp_citations_detect_revision_changes(tmp_path):
    from zhixu_core import RecordPatch

    from connectors.mcp import McpBridge

    workspace = str(uuid4())
    store = RecordStore(tmp_path / "local.sqlite3")
    bridge = McpBridge(store, workspace, "synthetic", allow_read=True)
    record = bridge.capture_text(external_id="readable", text="合成初稿")

    def call(name, arguments):
        return bridge.dispatch(
            {
                "id": 1,
                "jsonrpc": "2.0",
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            }
        )["result"]

    hits = json.loads(call("knowledge_search", {"query": "合成"})["content"][0]["text"])
    citation = hits[0]["citation_id"]
    result = call("read_chunk", {"citation_id": citation})
    assert json.loads(result["content"][0]["text"])["body"] == "合成初稿"
    store.update(record["record_id"], 1, RecordPatch(body="新版本"))
    stale = call("read_chunk", {"citation_id": citation})
    assert stale["isError"]
    assert "stale" in stale["content"][0]["text"]


def test_write_only_capture_receipt_remains_private_after_edit_and_delete(tmp_path):
    from zhixu_core import RecordPatch

    from connectors.mcp import McpBridge

    workspace = str(uuid4())
    store = RecordStore(tmp_path / "local.sqlite3")
    bridge = McpBridge(store, workspace, "synthetic")

    def capture(body):
        result = bridge.dispatch(
            {
                "id": 1,
                "jsonrpc": "2.0",
                "method": "tools/call",
                "params": {
                    "name": "capture_text",
                    "arguments": {
                        "external_id": "fixture",
                        "text": body,
                    },
                },
            }
        )["result"]
        assert not result["isError"]
        return json.loads(result["content"][0]["text"])

    initial = capture("合成原文")
    record_id = initial["record_id"]
    assert initial == {"schema_version": 1, "record_id": record_id}
    store.update(record_id, 1, RecordPatch(body="本机密文", tags=("私有标签",)))
    assert capture("retry") == initial
    store.update(record_id, 2, RecordPatch(deleted=True))
    assert capture("retry") == initial
    assert store.get(record_id).deleted
    assert store.count_records() == 1
