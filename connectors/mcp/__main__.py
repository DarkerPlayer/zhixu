from argparse import ArgumentParser
from pathlib import Path
from sys import stdin, stdout

from zhixu_core import RecordStore

from . import McpBridge


def main() -> None:
    parser = ArgumentParser(description="Run the local Zhixu MCP server on stdio.")
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--connector-id", required=True)
    parser.add_argument("--allow-read", action="store_true")
    args = parser.parse_args()
    bridge = McpBridge(
        RecordStore(args.database), args.workspace, args.connector_id, allow_read=args.allow_read
    )
    bridge.serve(stdin, stdout)


if __name__ == "__main__":
    main()
