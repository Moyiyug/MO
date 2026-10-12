"""Offline checks for signed smoke authorization files."""

from __future__ import annotations

import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import respx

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


def _live_authorization() -> SmokeAuthorizationFile:
    """A file the CLI clock (datetime.now) still accepts."""
    now = datetime.now(timezone.utc)
    return _authorization().model_copy(update={
        "issued_at": now - timedelta(minutes=1),
        "expires_at": now + timedelta(minutes=60),
    })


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


def _cli():
    path = Path(__file__).resolve().parents[5] / "scripts" / "smoke_live_image_framework.py"
    spec = importlib.util.spec_from_file_location("smoke_live_image_framework", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_authorize_writes_a_verifiable_file_when_every_answer_is_yes(tmp_path, smoke_key, monkeypatch, capsys) -> None:
    monkeypatch.setattr("builtins.input", lambda _prompt="": "yes")
    cli = _cli()
    code = cli.main(["authorize", "--issued-by", "tester", "--root", str(tmp_path)])
    captured = capsys.readouterr()
    assert code == 0
    files = list((tmp_path / "authorizations").glob("*.json"))
    assert len(files) == 1
    loaded = load_and_verify(files[0], now=datetime.now(timezone.utc), used_nonces=tmp_path / "used.txt")
    assert loaded.issued_by == "tester"
    assert loaded.logical_budget == 2
    assert loaded.signature not in captured.out
    assert str(files[0]) in captured.out


def test_authorize_writes_nothing_when_an_answer_is_not_yes(tmp_path, smoke_key, monkeypatch, capsys) -> None:
    answers = iter(["yes", "no"])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(answers))
    cli = _cli()
    code = cli.main(["authorize", "--issued-by", "tester", "--root", str(tmp_path)])
    assert code == 2
    assert list(tmp_path.rglob("*.json")) == []
    capsys.readouterr()


@pytest.mark.parametrize("kind", ["schema", "signature", "expired", "missing_key", "reused"])
def test_run_rejection_paths_make_no_requests(tmp_path, kind, smoke_key, monkeypatch, capsys) -> None:
    root = tmp_path / kind
    root.mkdir()
    data = _live_authorization()
    if kind == "expired":
        data = data.model_copy(update={
            "issued_at": _NOW - timedelta(hours=2),
            "expires_at": _NOW - timedelta(hours=1),
        })
    signed = sign(data)
    path = root / "authorization.json"
    if kind == "schema":
        path.write_text("{", encoding="utf-8")
    else:
        path.write_text(signed.model_dump_json(), encoding="utf-8")
    if kind == "signature":
        body = SmokeAuthorizationFile.model_validate_json(path.read_text(encoding="utf-8"))
        path.write_text(
            body.model_copy(update={"logical_budget": 9}).model_dump_json(),
            encoding="utf-8",
        )
    if kind == "reused":
        consume_nonce(signed, root / "used-nonces.txt")
    if kind == "missing_key":
        monkeypatch.delenv("MO_SMOKE_AUTH_KEY", raising=False)
    expected = {
        "schema": "AUTH_SCHEMA_INVALID",
        "signature": "AUTH_SIGNATURE_INVALID",
        "expired": "AUTH_EXPIRED",
        "missing_key": "AUTH_KEY_MISSING",
        "reused": "AUTH_NONCE_REUSED",
    }[kind]
    cli = _cli()
    with respx.mock(assert_all_called=False):
        code = cli.main([
            "run",
            "--authorization",
            str(path),
            "--root",
            str(root),
            "--api-base",
            "http://127.0.0.1:9",
        ])
        assert len(respx.calls) == 0
    assert code == 2
    assert expected in capsys.readouterr().err


def test_run_drives_with_the_file_budget_and_records_the_nonce(tmp_path, smoke_key, monkeypatch) -> None:
    signed = sign(_live_authorization().model_copy(update={
        "logical_budget": 4,
        "transport_budget": 5,
        "time_budget_minutes": 15,
        "recovery_categories": ["report_recovery"],
    }))
    path = _write(tmp_path, signed)
    cli = _cli()
    seen: dict[str, object] = {}

    async def fake_driver(*, client, root, clock, authorization, session_id=None):
        seen["authorization"] = authorization
        seen["root"] = root
        return cli.SmokeDriverResult(exit_code=0, api_calls=0)

    monkeypatch.setattr(cli, "run_smoke_driver", fake_driver)
    with respx.mock(assert_all_called=False):
        code = cli.main([
            "run",
            "--authorization",
            str(path),
            "--root",
            str(tmp_path),
            "--api-base",
            "http://127.0.0.1:9",
        ])
        assert len(respx.calls) == 0
    assert code == 0
    grant = seen["authorization"]
    assert grant.logical_budget == 4
    assert grant.transport_budget == 5
    assert grant.time_budget == timedelta(minutes=15)
    assert grant.recovery_categories == ("report_recovery",)
    assert signed.nonce in (tmp_path / "used-nonces.txt").read_text(encoding="utf-8").split()


def test_run_refuses_a_scoped_task_without_consuming_the_nonce(tmp_path, smoke_key, monkeypatch, capsys) -> None:
    signed = sign(_live_authorization().model_copy(update={"task_scope": "task-123"}))
    path = _write(tmp_path, signed)
    cli = _cli()

    async def fail_driver(**_kwargs):
        raise AssertionError("driver must not run")

    monkeypatch.setattr(cli, "run_smoke_driver", fail_driver)
    code = cli.main(["run", "--authorization", str(path), "--root", str(tmp_path)])
    assert code == 2
    assert "task_scope must be new" in capsys.readouterr().err
    assert not (tmp_path / "used-nonces.txt").exists()


def test_authorize_live_still_refuses_and_names_the_subcommand(capsys) -> None:
    cli = _cli()
    code = cli.main(["--authorize-live", "x"])
    assert code == 2
    assert "authorize" in capsys.readouterr().err


def test_missing_key_is_rejected(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MO_SMOKE_AUTH_KEY", raising=False)
    path = tmp_path / "authorization.json"
    path.write_text(_authorization().model_dump_json(), encoding="utf-8")
    with pytest.raises(SmokeAuthorizationError) as caught:
        load_and_verify(path, now=_NOW, used_nonces=tmp_path / "used.txt")
    assert caught.value.code == "AUTH_KEY_MISSING"
