import json
import os
from argparse import ArgumentParser
from pathlib import Path

from zhixu_client import ZhixuClient, write_bundle

from examples.common import WORKSPACE_ID, record


def main() -> None:
    parser = ArgumentParser(description="Capture a synthetic note.")
    destination = parser.add_mutually_exclusive_group(required=True)
    destination.add_argument("--bundle", type=Path)
    destination.add_argument("--base-url")
    parser.add_argument("--workspace", default=WORKSPACE_ID)
    parser.add_argument("--connector-id", default="example-text")
    args = parser.parse_args()

    note = record(args.workspace, args.connector_id, "text-001", "用于演示的合成笔记。")
    if args.bundle is not None:
        print(write_bundle([note], [], args.bundle))
    else:
        with ZhixuClient(args.base_url, os.environ.get("ZHIXU_TOKEN")) as client:
            client.capabilities()
            first = client.capture(note, [], note["external_source_key"])
            retry = client.capture(note, [], note["external_source_key"])
            if retry["record_id"] != first["record_id"]:
                raise RuntimeError("capture retry returned a different record")
            print(json.dumps(first, ensure_ascii=False))


if __name__ == "__main__":
    main()
