from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path

from zhixu_client import BundleAsset, write_bundle

from examples.common import WORKSPACE_ID, record

LIMIT = 25 * 1024**2
FIXTURES = Path(__file__).with_name("fixtures")


def main() -> None:
    parser = ArgumentParser(description="Pack a flat directory of synthetic text files.")
    parser.add_argument("output", type=Path)
    parser.add_argument("--directory", type=Path, default=FIXTURES)
    parser.add_argument("--workspace", default=WORKSPACE_ID)
    args = parser.parse_args()

    records = []
    assets = []
    for path in sorted(args.directory.iterdir()):
        if path.is_symlink() or not path.is_file() or path.suffix.lower() not in {".txt", ".md"}:
            continue
        with path.open("rb") as handle:
            data = handle.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise ValueError(f"file exceeds 25 MiB: {path.name}")
        # Stable across reruns and machines with the same relative name and bytes.
        external_id = sha256(path.name.encode("utf-8") + b"\0" + data).hexdigest()
        note = record(
            args.workspace,
            "example-folder",
            external_id,
            data.decode("utf-8-sig"),
            kind="document",
        )
        mime = "text/markdown" if path.suffix.lower() == ".md" else "text/plain"
        records.append(note)
        assets.append(BundleAsset(note["record_id"], mime, path.name, data))
    print(write_bundle(records, assets, args.output))


if __name__ == "__main__":
    main()
