"""Offline checks for signed smoke authorization files."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from mo_api.services.smoke_authorization import (
    SmokeAuthorizationError,
    SmokeAuthorizationFile,
    consume_nonce,
    load_and_verify,
    sign,
)

_NOW = datetime(2026, 10, 10, tzinfo=timezone.utc)


@pytest.fixture
def smoke_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MO_SMOKE_AUTH_KEY", "unit-test-smoke-key")


def _authorization() -> SmokeAuthorizationFile:
    return SmokeAuthorizationFile(
        issued_by="tester",
        issued_at=_NOW,
        expires_at=_NOW + timedelta(minutes=60),
        nonce="abc123def4567890",
        logical_budget=2,
        transport_budget=2,
        time_budget_minutes=30,
    )


def _write(tmp_path, data: SmokeAuthorizationFile):
    path = tmp_path / "authorization.json"
    path.write_text(data.model_dump_json(), encoding="utf-8")
    return path


def test_signed_file_verifies(tmp_path, smoke_key) -> None:
    path = _write(tmp_path, sign(_authorization()))
    loaded = load_and_verify(path, now=_NOW, used_nonces=tmp_path / "used.txt")
    assert loaded.logical_budget == 2
    assert loaded.nonce == "abc123def4567890"


def test_changed_field_without_resigning_is_rejected(tmp_path, smoke_key) -> None:
    path = _write(tmp_path, sign(_authorization()))
    body = SmokeAuthorizationFile.model_validate_json(path.read_text(encoding="utf-8"))
    path.write_text(
        body.model_copy(update={"logical_budget": 3}).model_dump_json(),
        encoding="utf-8",
    )
    with pytest.raises(SmokeAuthorizationError) as caught:
        load_and_verify(path, now=_NOW, used_nonces=tmp_path / "used.txt")
    assert caught.value.code == "AUTH_SIGNATURE_INVALID"


def test_expired_authorization_is_rejected(tmp_path, smoke_key) -> None:
    signed = sign(_authorization())
    path = _write(tmp_path, signed)
    with pytest.raises(SmokeAuthorizationError) as caught:
        load_and_verify(path, now=signed.expires_at, used_nonces=tmp_path / "used.txt")
    assert caught.value.code == "AUTH_EXPIRED"


def test_consumed_nonce_cannot_be_reused(tmp_path, smoke_key) -> None:
    signed = sign(_authorization())
    path = _write(tmp_path, signed)
    used = tmp_path / "used.txt"
    consume_nonce(signed, used)
    with pytest.raises(SmokeAuthorizationError) as caught:
        load_and_verify(path, now=_NOW, used_nonces=used)
    assert caught.value.code == "AUTH_NONCE_REUSED"


def test_missing_key_is_rejected(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MO_SMOKE_AUTH_KEY", raising=False)
    path = tmp_path / "authorization.json"
    path.write_text(_authorization().model_dump_json(), encoding="utf-8")
    with pytest.raises(SmokeAuthorizationError) as caught:
        load_and_verify(path, now=_NOW, used_nonces=tmp_path / "used.txt")
    assert caught.value.code == "AUTH_KEY_MISSING"
