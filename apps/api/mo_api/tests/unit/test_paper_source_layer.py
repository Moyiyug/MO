"""P5-02 paper source HTTP client and registry. Offline mocks only."""

import asyncio
import logging

import httpx
import pytest
import respx

from mo_api.adapters.paper_sources.base import (
    PaperSource,
    SourceBudgetExceeded,
    SourceRateLimited,
    SourceUnavailable,
)
from mo_api.adapters.paper_sources.http import SourceHttp
from mo_api.adapters.paper_sources.registry import SOURCE_FACTORIES, SourceRegistry, register_source
from mo_api.config import Settings
from mo_api.models.paper import PaperIds, PaperRecord


def _http(*, max_requests: int = 10, contact_email: str = "", transport=None, clock=None):
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)

    client = SourceHttp(
        timeout_s=5,
        max_requests=max_requests,
        contact_email=contact_email,
        transport=transport,
        sleep=sleep,
        clock=clock or (lambda: 0.0),
    )
    return client, sleeps


def _transport(handler):
    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_budget_exceeded():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, text="ok")

    client, _sleeps = _http(max_requests=2, transport=_transport(handler))
    await client.get("https://example.test/works", source="openalex")
    await client.get("https://example.test/works", source="openalex")
    with pytest.raises(SourceBudgetExceeded):
        await client.get("https://example.test/works", source="openalex")
    assert calls["n"] == 2
    await client.aclose()


@pytest.mark.asyncio
async def test_arxiv_throttle_uses_injected_sleep():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="ok")

    client, sleeps = _http(transport=_transport(handler))
    await client.get("https://export.arxiv.org/api/query", params={"id_list": "1"}, source="arxiv")
    await client.get("https://api.example.test/works", source="openalex")
    await client.get("https://arxiv.org/pdf/1603.09320.pdf", source="arxiv")
    await client.aclose()
    assert len(sleeps) == 1
    assert sleeps[0] == pytest.approx(3.0)


@pytest.mark.asyncio
async def test_retry_after_once_then_rate_limited():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "2"}, text="slow down")

    client, sleeps = _http(transport=_transport(handler))
    with pytest.raises(SourceRateLimited):
        await client.get("https://example.test/paper", source="semantic_scholar")
    await client.aclose()
    assert sleeps == [pytest.approx(2.0)]


@pytest.mark.asyncio
async def test_connect_error_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("dns failed")

    client, sleeps = _http(transport=_transport(handler))
    with pytest.raises(SourceUnavailable) as raised:
        await client.get("https://example.test/works", source="openalex")
    await client.aclose()
    assert not isinstance(raised.value, SourceRateLimited)
    assert sleeps == []


@pytest.mark.asyncio
async def test_user_agent_mailto():
    async with respx.mock:
        route = respx.get("https://api.openalex.org/works").mock(
            return_value=httpx.Response(200, text="ok")
        )
        client, _sleeps = _http(contact_email="reader@example.com")
        response = await client.get("https://api.openalex.org/works", source="openalex")
        await client.aclose()
    assert response.status_code == 200
    sent = route.calls.last.request.headers["user-agent"]
    assert sent == "MO-paper-scout/1.0 (mailto:reader@example.com)"


@pytest.mark.asyncio
async def test_logs_have_no_body_or_query(caplog):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="SECRET-BODY")

    client, _sleeps = _http(transport=_transport(handler))
    caplog.set_level(logging.INFO, logger="mo_api.adapters.paper_sources.http")
    await client.get(
        "https://example.test/works",
        params={"api_key": "SECRETKEY"},
        source="openalex",
    )
    await client.aclose()
    text = caplog.text
    assert "SECRET" not in text
    assert "api_key" not in text
    assert "openalex" in text
    assert "path=/works" in text


@pytest.mark.asyncio
async def test_not_found_returns_response():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="missing")

    client, sleeps = _http(transport=_transport(handler))
    response = await client.get("https://example.test/works/missing", source="crossref")
    await client.aclose()
    assert response.status_code == 404
    assert sleeps == []


@pytest.mark.asyncio
async def test_server_error_does_not_retry():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(500, text="boom")

    client, sleeps = _http(transport=_transport(handler))
    with pytest.raises(SourceUnavailable) as raised:
        await client.get("https://example.test/works", source="openalex")
    await client.aclose()
    assert not isinstance(raised.value, SourceRateLimited)
    assert calls["n"] == 1
    assert sleeps == []


def _record(title: str = "HNSW") -> PaperRecord:
    return PaperRecord(ids=PaperIds(arxiv_id="1603.09320"), title=title, sources=["arxiv"])


class _OkSource(PaperSource):
    name = "ok"

    async def probe(self) -> bool:
        return True


class _RateLimitedSource(PaperSource):
    name = "limited"

    async def probe(self) -> bool:
        raise SourceRateLimited("limited")


class _HangingSource(PaperSource):
    name = "hang"

    async def probe(self) -> bool:
        await asyncio.Event().wait()
        return True


class _FailingLookup(PaperSource):
    name = "bad"

    async def probe(self) -> bool:
        return True

    async def get_by_ids(self, ids: PaperIds) -> PaperRecord | None:
        raise SourceUnavailable("down")


class _GoodLookup(PaperSource):
    name = "good"

    async def probe(self) -> bool:
        return True

    async def get_by_ids(self, ids: PaperIds) -> PaperRecord | None:
        return _record("found")


@pytest.mark.asyncio
async def test_probe_all_mixed():
    client, _sleeps = _http(max_requests=1)
    registry = SourceRegistry(
        [_OkSource(client), _RateLimitedSource(client), _HangingSource(client)]
    )
    status = await registry.probe_all(0.05)
    await client.aclose()
    assert status == {"ok": "ok", "limited": "rate_limited", "hang": "unavailable"}
    assert [source.name for source in registry.available()] == ["ok"]


@pytest.mark.asyncio
async def test_first_skips_failing_source():
    client, _sleeps = _http(max_requests=1)
    bad = _FailingLookup(client)
    good = _GoodLookup(client)
    registry = SourceRegistry([bad, good])
    await registry.probe_all(1)
    found = await registry.first("get_by_ids", PaperIds(arxiv_id="1603.09320"))
    await client.aclose()
    assert found is not None
    assert found.title == "found"
    assert registry.status["bad"] == "unavailable"
    assert registry.status["good"] == "ok"


@pytest.mark.asyncio
async def test_from_settings_skips_unknown_name(caplog, monkeypatch):
    monkeypatch.delenv("PAPER_SCOUT_SOURCES", raising=False)

    @register_source("demo_source")
    class _Demo(PaperSource):
        async def probe(self) -> bool:
            return True

    client, _sleeps = _http(max_requests=1)
    settings = Settings(_env_file=None)
    settings.paper_scout_sources = ["demo_source", "not-a-source"]
    caplog.set_level(logging.WARNING, logger="mo_api.adapters.paper_sources.registry")
    try:
        registry = SourceRegistry.from_settings(settings, client)
    finally:
        SOURCE_FACTORIES.pop("demo_source", None)
        await client.aclose()
    assert [source.name for source in registry._sources] == ["demo_source"]
    assert "not-a-source" in caplog.text
    assert "api_key" not in caplog.text
