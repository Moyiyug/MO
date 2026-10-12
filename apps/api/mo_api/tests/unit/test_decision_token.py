"""Issue and verify HMAC decision tokens."""

from __future__ import annotations

import pytest

from mo_api.services import decision_token
from mo_api.services.decision_token import DecisionTokenError, issue, verify


class _Settings:
    decision_token_secret = "unit-test-decision-secret"


@pytest.fixture(autouse=True)
def _fixed_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    decision_token._secret.cache_clear()
    monkeypatch.setattr("mo_api.config.get_settings", lambda: _Settings())
    yield
    decision_token._secret.cache_clear()


def _claims() -> dict:
    return {
        "task_id": "task-1",
        "interrupt_id": "interrupt-1",
        "plan_version": 3,
        "input_fingerprint": "fingerprint",
        "action": "reject",
    }


def test_issue_then_verify() -> None:
    token = issue(_claims(), now=1_000_000)
    claims = verify(token, now=1_000_000)
    assert claims.task_id == "task-1"
    assert claims.interrupt_id == "interrupt-1"
    assert claims.plan_version == 3
    assert claims.input_fingerprint == "fingerprint"
    assert claims.action == "reject"
    assert claims.expires_at == 1_000_000 + decision_token.TOKEN_TTL_SECONDS


def test_one_byte_change_is_rejected() -> None:
    token = issue(_claims(), now=1_000_000)
    payload, signature = token.split(".", 1)
    flipped = "A" if signature[-1] != "A" else "B"
    tampered = f"{payload}.{signature[:-1]}{flipped}"
    with pytest.raises(DecisionTokenError) as caught:
        verify(tampered, now=1_000_000)
    assert caught.value.code == "TOKEN_SIGNATURE_INVALID"


def test_past_ttl_is_expired() -> None:
    issued_at = 1_000_000
    token = issue(_claims(), now=issued_at)
    with pytest.raises(DecisionTokenError) as caught:
        verify(token, now=issued_at + decision_token.TOKEN_TTL_SECONDS + 1)
    assert caught.value.code == "TOKEN_EXPIRED"


def test_garbage_is_malformed() -> None:
    with pytest.raises(DecisionTokenError) as caught:
        verify("not-a-token")
    assert caught.value.code == "TOKEN_MALFORMED"
