"""Settings → API 密钥: GitHub / Semantic Scholar / OpenAlex keys (to-do 7)."""

from __future__ import annotations

import os

import httpx
import pytest

from mo_api.adapters.paper_sources.openalex import OpenAlexSource
from mo_api.adapters.paper_sources.semantic_scholar import SemanticScholarSource
from mo_api.adapters.repo_discovery.github_search_adapter import GitHubSearchAdapter
from mo_api.services import api_key_probe
from mo_api.services.api_key_store import PROVIDERS, ApiKeyStore

TOKEN = "ghp_test0123456789abcdefTOKN"
S2KEY = "s2-test-0123456789abcdS2KY"
OAKEY = "oa-test-0123456789abcdOAKY"
VARS = ("GITHUB_TOKEN", "SEMANTIC_SCHOLAR_API_KEY", "OPENALEX_API_KEY")


@pytest.fixture
def store(tmp_path, monkeypatch):
    for var in VARS:
        monkeypatch.delenv(var, raising=False)
    s = ApiKeyStore(tmp_path / "secrets")
    yield s
    for var in VARS:
        os.environ.pop(var, None)


def test_new_providers_are_listed_with_env_vars():
    by_id = {p.id: p for p in PROVIDERS}
    assert by_id["github"].env_var == "GITHUB_TOKEN"
    assert by_id["semantic_scholar"].env_var == "SEMANTIC_SCHOLAR_API_KEY"
    assert by_id["openalex"].env_var == "OPENALEX_API_KEY"
    assert all(by_id[k].testable and not by_id[k].required for k in ("github", "semantic_scholar", "openalex"))


def test_status_shows_last_four_only(store):
    store.set("github", TOKEN)
    status = store.status("github")
    assert status["masked"] == "••••TOKN" and status["source"] == "settings"
    assert TOKEN not in str(status)


def test_github_search_reads_token_at_call_time(store):
    adapter = GitHubSearchAdapter(base_url="https://api.github.test")
    assert "Authorization" not in adapter._headers()
    store.set("github", TOKEN)  # saved after the adapter was built: no restart needed
    assert adapter._headers()["Authorization"] == f"Bearer {TOKEN}"
    store.clear("github")
    assert "Authorization" not in adapter._headers()


class _Settings:
    semantic_scholar_api_key = ""
    openalex_api_key = ""
    paper_scout_contact_email = ""


def test_semantic_scholar_reads_key_at_call_time(store):
    source = SemanticScholarSource.__new__(SemanticScholarSource)
    source.settings = _Settings()
    assert source._headers() == {}
    store.set("semantic_scholar", S2KEY)
    assert source._headers() == {"x-api-key": S2KEY}


def test_semantic_scholar_falls_back_to_settings_value(store):
    source = SemanticScholarSource.__new__(SemanticScholarSource)
    settings = _Settings()
    settings.semantic_scholar_api_key = "from-settings-key"
    source.settings = settings
    assert source._headers() == {"x-api-key": "from-settings-key"}
    store.set("semantic_scholar", S2KEY)  # Settings page wins over .env
    assert source._headers() == {"x-api-key": S2KEY}


def test_openalex_reads_key_at_call_time(store):
    source = OpenAlexSource.__new__(OpenAlexSource)
    source.settings = _Settings()
    assert "api_key" not in source._params({})
    store.set("openalex", OAKEY)
    assert source._params({"q": "x"}) == {"q": "x", "api_key": OAKEY}


@pytest.mark.parametrize(
    ("status_code", "headers", "expected"),
    [
        (200, {}, "ok"),
        (401, {}, "auth"),
        (403, {}, "auth"),
        (403, {"x-ratelimit-remaining": "0"}, "rate_limited"),
        (429, {}, "rate_limited"),
        (500, {}, "error"),
    ],
)
@pytest.mark.parametrize("probe", ["github", "semantic_scholar", "openalex"])
async def test_http_probes_classify_without_echo(probe, status_code, headers, expected):
    seen = {}
    key = {"github": TOKEN, "semantic_scholar": S2KEY, "openalex": OAKEY}[probe]

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        seen["x"] = request.headers.get("x-api-key")
        seen["q"] = dict(request.url.params)
        return httpx.Response(status_code, headers=headers, text=f"echo {key}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        result = await api_key_probe._HTTP_PROBES[probe](key, client=http)
    assert result == expected
    if probe == "github":
        assert seen["auth"] == f"Bearer {TOKEN}"
    elif probe == "semantic_scholar":
        assert seen["x"] == S2KEY
    else:
        assert seen["q"]["api_key"] == OAKEY


async def test_http_probe_network_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        assert await api_key_probe._probe_openalex(OAKEY, client=http) == "network"


async def test_probe_provider_message_never_contains_key(store, monkeypatch):
    store.set("openalex", OAKEY)

    async def fake(key, client=None):
        assert key == OAKEY
        return "rate_limited"

    monkeypatch.setitem(api_key_probe._HTTP_PROBES, "openalex", fake)
    result = await api_key_probe.probe_provider("openalex", store, None, None)  # type: ignore[arg-type]
    assert result["status"] == "rate_limited" and OAKEY not in str(result)
