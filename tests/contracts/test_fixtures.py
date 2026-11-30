from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

CONTRACTS = Path(__file__).parents[2] / "packages" / "contracts"


@pytest.mark.parametrize(
    ("fixture_name", "schema_name"),
    [
        ("record.note.json", "record.schema.json"),
        ("derivation.summary.json", "derivation.schema.json"),
        ("confirmation.summary.json", "confirmation.schema.json"),
    ],
)
def test_v1_fixtures_validate_against_public_schemas(fixture_name: str, schema_name: str) -> None:
    """Removing a required contract field must make a published fixture invalid."""

    fixture = json.loads((CONTRACTS / "fixtures" / fixture_name).read_text())
    schema = json.loads((CONTRACTS / "schemas" / schema_name).read_text())

    Draft202012Validator(schema).validate(fixture)


def test_unknown_record_major_version_is_rejected() -> None:
    """Accepting an unknown major version would silently corrupt future records."""

    fixture = json.loads((CONTRACTS / "fixtures" / "record.note.json").read_text())
    fixture["schema_version"] = 2
    schema = json.loads((CONTRACTS / "schemas" / "record.schema.json").read_text())

    errors = list(Draft202012Validator(schema).iter_errors(fixture))

    assert len(errors) == 1
    assert errors[0].validator == "const"
