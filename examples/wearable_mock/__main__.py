import json
from argparse import ArgumentParser
from pathlib import Path

from zhixu_client import write_bundle

from examples.common import WORKSPACE_ID, record

EVENTS = [
    {
        "event_id": "fixture-steps-001",
        "observed_at": "2026-11-30T01:15:00+00:00",
        "metric": "steps",
        "value": 120,
        "unit": "count",
        "source": "simulated-wearable",
    },
    {
        "event_id": "fixture-heart-rate-001",
        "observed_at": "2026-11-30T01:16:00+00:00",
        "metric": "heart_rate",
        "value": 75,
        "unit": "beats/min",
        "source": "simulated-wearable",
    },
]


def main() -> None:
    parser = ArgumentParser(description="Write synthetic wearable events to a Zhixu bundle.")
    parser.add_argument("output", type=Path)
    parser.add_argument("--workspace", default=WORKSPACE_ID)
    args = parser.parse_args()
    records = [
        record(
            args.workspace,
            "example-wearable",
            event["event_id"],
            json.dumps(event, ensure_ascii=False, sort_keys=True),
            kind="metric",
            occurred_at=event["observed_at"],
        )
        for event in EVENTS
    ]
    records.append(dict(records[0]))
    print(write_bundle(records, [], args.output))


if __name__ == "__main__":
    main()
