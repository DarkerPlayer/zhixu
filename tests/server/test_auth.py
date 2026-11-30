from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from zhixu_server.auth import AuthenticationError, PairingService, TokenStore

WORKSPACE_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


def test_revoked_or_under_scoped_tokens_are_rejected(tmp_path) -> None:
    """A device token must not retain access after revocation or exceed its granted scope."""

    tokens = TokenStore(tmp_path / "auth.db")
    raw = tokens.issue(WORKSPACE_ID, "reader", {"read"})
    assert tokens.authenticate(raw, "read").device_id == "reader"
    with pytest.raises(AuthenticationError):
        tokens.authenticate(raw, "write")
    tokens.revoke(raw)
    with pytest.raises(AuthenticationError):
        tokens.authenticate(raw, "read")


def test_pairing_code_is_short_lived_and_single_use(tmp_path) -> None:
    """Reusing a pairing code must not mint a second long-lived device credential."""

    tokens = TokenStore(tmp_path / "auth.db")
    pairing = PairingService(tokens)
    now = datetime(2026, 11, 30, 2, 0, tzinfo=UTC)
    code = pairing.create(WORKSPACE_ID, {"read", "write"}, now=now, ttl=timedelta(minutes=5))

    raw = pairing.exchange(code, "phone-a", now=now + timedelta(minutes=1))
    assert tokens.authenticate(raw, "write").device_id == "phone-a"
    with pytest.raises(AuthenticationError):
        pairing.exchange(code, "phone-b", now=now + timedelta(minutes=2))
