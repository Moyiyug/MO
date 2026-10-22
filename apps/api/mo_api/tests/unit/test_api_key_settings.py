"""Settings → API 密钥: masking, precedence, persistence, no leaks."""

from __future__ import annotations

import logging
import os
import stat

import httpx
import pytest

from mo_api.adapters.model_gateway.gateway import ModelCallError, ModelCallFailureKind
from mo_api.services import api_key_probe
from mo_api.services.api_key_store import (
    ApiKeyError,
    ApiKeyStore,
    get_api_key_store,
    mask,
    normalize_key,
)

SECRET = "sk-test-0123456789abcdefWXYZ"
SECRET2 = "sk-other-9876543210zyxw4321"
ENV_SECRET = "sk-env-1111222233334444ENVK"


@pytest.fixture
def key_dir(tmp_path):
    return tmp_path / "secrets"


@pytest.fixture
def store(key_dir, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("QWEN_API_KEY", raising=False)
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.delenv("KIMI_API_KEY", raising=False)
    for extra in ("GITHUB_TOKEN", "SEMANTIC_SCHOLAR_API_KEY", "OPENALEX_API_KEY"):
        monkeypatch.delenv(extra, raising=False)
    s = ApiKeyStore(key_dir)
    yield s
    # Undo any os.environ overlay so later tests see their own env.
    for var in ("DEEPSEEK_API_KEY", "QWEN_API_KEY", "TAVILY_API_KEY", "KIMI_API_KEY", "GITHUB_TOKEN", "SEMANTIC_SCHOLAR_API_KEY", "OPENALEX_API_KEY"):
        os.environ.pop(var, None)


# ── store ────────────────────────────────────────────────────


def test_mask_shows_only_last_four():
    assert mask(SECRET) == "••••WXYZ"
    assert SECRET[:-4] not in mask(SECRET)
    assert mask("short") == "••••"


@pytest.mark.parametrize("bad", ["", "   ", "abc", "sk has space 1234", "sk-密钥123456", "x" * 600])
def test_normalize_rejects_bad_keys_without_echo(bad):
    with pytest.raises(ApiKeyError) as info:
        normalize_key(bad)
    if bad.strip():
        assert bad.strip() not in info.value.message


def test_normalize_strips_whitespace():
    assert normalize_key(f"  {SECRET}\n") == SECRET


def test_settings_key_overrides_env_and_clear_restores_env(store, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", ENV_SECRET)
    s = ApiKeyStore(store._dir)
    assert s.status("deepseek")["source"] == "env"
    assert s.status("deepseek")["masked"] == "••••ENVK"

    s.set("deepseek", SECRET)
    assert os.environ["DEEPSEEK_API_KEY"] == SECRET
    status = s.status("deepseek")
    assert status["source"] == "settings" and status["env_fallback"] is True
    assert status["masked"] == "••••WXYZ"

    s.clear("deepseek")
    assert os.environ["DEEPSEEK_API_KEY"] == ENV_SECRET
    assert s.status("deepseek")["source"] == "env"


def test_clear_without_env_unsets_variable(store):
    store.set("qwen", SECRET)
    assert os.environ["QWEN_API_KEY"] == SECRET
    store.clear("qwen")
    assert "QWEN_API_KEY" not in os.environ
    status = store.status("qwen")
    assert status == {**status, "configured": False, "source": "none", "masked": None}


def test_key_takes_effect_for_profile_store_without_restart(store):
    from pathlib import Path

    from mo_api.adapters.model_gateway.profiles import ProfileStore, load_profiles

    path = Path(__file__).resolve().parents[3] / "model_profiles.json"
    profiles = ProfileStore(load_profiles(str(path)))
    profile = profiles.by_id("deepseek-flash")
    assert not profiles.has_api_key(profile)
    store.set("deepseek", SECRET)
    assert profiles.resolve_api_key(profile) == SECRET
    store.set("deepseek", SECRET2)
    assert profiles.resolve_api_key(profile) == SECRET2


def test_persisted_encrypted_with_private_permissions(store, key_dir):
    store.set("deepseek", SECRET)
    data = (key_dir / "api_keys.enc").read_bytes()
    assert SECRET.encode() not in data and b"WXYZ" not in data
    assert stat.S_IMODE((key_dir / "api_keys.enc").stat().st_mode) == 0o600
    assert stat.S_IMODE((key_dir / "store.key").stat().st_mode) == 0o600
    assert stat.S_IMODE(key_dir.stat().st_mode) == 0o700
    assert not [p for p in key_dir.iterdir() if p.name.startswith(".tmp-")]


def test_reload_and_apply_all_after_restart(store, key_dir, monkeypatch):
    store.set("deepseek", SECRET)
    os.environ.pop("DEEPSEEK_API_KEY")
    monkeypatch.setenv("DEEPSEEK_API_KEY", ENV_SECRET)
    fresh = ApiKeyStore(key_dir)
    fresh.apply_all()
    assert os.environ["DEEPSEEK_API_KEY"] == SECRET
    fresh.clear("deepseek")
    assert os.environ["DEEPSEEK_API_KEY"] == ENV_SECRET


def test_unreadable_store_falls_back_to_env(store, key_dir, monkeypatch, caplog):
    store.set("deepseek", SECRET)
    (key_dir / "store.key").write_bytes(b"0" * 44)
    monkeypatch.setenv("DEEPSEEK_API_KEY", ENV_SECRET)
    with caplog.at_level(logging.WARNING):
        fresh = ApiKeyStore(key_dir)
        fresh.apply_all()
    assert os.environ["DEEPSEEK_API_KEY"] == ENV_SECRET
    assert fresh.status("deepseek")["source"] == "env"


def test_unknown_provider(store):
    with pytest.raises(ApiKeyError) as info:
        store.set("nope", SECRET)
    assert info.value.status_code == 404


def test_store_never_logs_key(store, caplog):
    with caplog.at_level(logging.DEBUG):
        store.set("deepseek", SECRET)
        store.status("deepseek")
        store.clear("deepseek")
    assert SECRET not in caplog.text and "WXYZ" not in caplog.text


# ── router ───────────────────────────────────────────────────


@pytest.fixture
def api(client, store):
    from mo_api.main import app

    app.dependency_overrides[get_api_key_store] = lambda: store
    yield client


ORIGIN = {"Origin": "http://127.0.0.1:5176"}


async def test_list_never_returns_key(api, store):
    store.set("deepseek", SECRET)
    resp = await api.get("/api/settings/api-keys", headers=ORIGIN)
    assert resp.status_code == 200
    assert SECRET not in resp.text and "DEEPSEEK_API_KEY" not in resp.text
    rows = {r["provider"]: r for r in resp.json()["providers"]}
    assert set(rows) == {"deepseek", "qwen", "kimi", "tavily", "github", "semantic_scholar", "openalex"}
    assert rows["deepseek"]["masked"] == "••••WXYZ"
    assert rows["deepseek"]["source"] == "settings"
    assert rows["qwen"]["configured"] is False


async def test_put_and_delete_roundtrip(api, caplog):
    with caplog.at_level(logging.DEBUG):
        resp = await api.put("/api/settings/api-keys/deepseek", json={"api_key": SECRET}, headers=ORIGIN)
        assert resp.status_code == 200, resp.text
        assert SECRET not in resp.text
        assert resp.json()["masked"] == "••••WXYZ"
        assert os.environ["DEEPSEEK_API_KEY"] == SECRET
        resp = await api.delete("/api/settings/api-keys/deepseek", headers=ORIGIN)
        assert resp.status_code == 200
        assert resp.json()["configured"] is False
    assert SECRET not in caplog.text


@pytest.mark.parametrize(
    "body",
    [
        {"key": SECRET},  # wrong field name: a 422 would echo the whole body
        [SECRET],
        {"api_key": SECRET + " tail"},
        {"api_key": SECRET * 30},
    ],
)
async def test_bad_put_never_echoes_key(api, body):
    resp = await api.put("/api/settings/api-keys/deepseek", json=body, headers=ORIGIN)
    assert resp.status_code == 400
    assert SECRET not in resp.text and "WXYZ" not in resp.text


async def test_put_rejects_foreign_origin_and_non_json(api):
    resp = await api.put(
        "/api/settings/api-keys/deepseek",
        json={"api_key": SECRET},
        headers={"Origin": "https://evil.example.com"},
    )
    assert resp.status_code == 403
    resp = await api.put(
        "/api/settings/api-keys/deepseek",
        content=f'{{"api_key": "{SECRET}"}}',
        headers={**ORIGIN, "Content-Type": "text/plain"},
    )
    assert resp.status_code == 415
    assert "DEEPSEEK_API_KEY" not in os.environ


async def test_non_loopback_client_rejected(store):
    from mo_api.main import app

    app.dependency_overrides[get_api_key_store] = lambda: store
    transport = httpx.ASGITransport(app=app, client=("192.168.1.20", 5000))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
        resp = await ac.get("/api/settings/api-keys")
    app.dependency_overrides.clear()
    assert resp.status_code == 403


async def test_unknown_provider_404(api):
    resp = await api.put("/api/settings/api-keys/nope", json={"api_key": SECRET}, headers=ORIGIN)
    assert resp.status_code == 404
    assert SECRET not in resp.text


# ── test connection ─────────────────────────────────────────


@pytest.mark.parametrize(
    ("raised", "expected"),
    [
        (None, "ok"),
        (ModelCallError("Authentication Fails, key ****WXYZ", kind=ModelCallFailureKind.REQUEST, code="MODEL_AUTH_FAILED"), "auth"),
        (ModelCallError("Insufficient Balance", kind=ModelCallFailureKind.REQUEST, code="MODEL_QUOTA_EXHAUSTED"), "quota"),
        (ModelCallError("timeout", kind=ModelCallFailureKind.TIMEOUT, code="MODEL_TIMEOUT"), "network"),
        (ModelCallError("boom", kind=ModelCallFailureKind.UNKNOWN), "error"),
    ],
)
async def test_test_connection_classifies(api, store, monkeypatch, raised, expected):
    store.set("deepseek", SECRET)
    seen = {}

    async def fake_ping(self, profile):
        seen["key"] = os.environ.get(profile.api_key_env)
        if raised is not None:
            raise raised
        return "pong"

    monkeypatch.setattr("mo_api.adapters.model_gateway.gateway.ModelGateway.ping_profile", fake_ping)
    resp = await api.post("/api/settings/api-keys/deepseek/test", json={}, headers=ORIGIN)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == expected and body["ok"] is (expected == "ok")
    assert seen["key"] == SECRET
    assert "WXYZ" not in resp.text and "Authentication" not in resp.text
    if expected == "auth":
        assert "Key 无效" in body["message"]
    if expected == "quota":
        assert "余额不足" in body["message"]


async def test_test_connection_not_configured_and_unsupported(api):
    resp = await api.post("/api/settings/api-keys/deepseek/test", json={}, headers=ORIGIN)
    assert resp.json()["status"] == "not_configured"
    resp = await api.post("/api/settings/api-keys/tavily/test", json={}, headers=ORIGIN)
    assert resp.json()["status"] == "unsupported"


@pytest.mark.parametrize(
    ("status_code", "text", "expected"),
    [
        (200, '{"data":[{"embedding":[0.1]}]}', "ok"),
        (401, '{"code":"InvalidApiKey","message":"Invalid API-key provided."}', "auth"),
        (400, '{"code":"Arrearage","message":"Access denied, please make sure your account is in good standing."}', "quota"),
        (500, "oops", "error"),
    ],
)
async def test_qwen_probe(status_code, text, expected):
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["auth"] = request.headers.get("authorization")
        return httpx.Response(status_code, text=text)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        assert await api_key_probe._probe_qwen(SECRET, client=http) == expected
    assert captured["auth"] == f"Bearer {SECRET}"


async def test_qwen_probe_network_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        assert await api_key_probe._probe_qwen(SECRET, client=http) == "network"
