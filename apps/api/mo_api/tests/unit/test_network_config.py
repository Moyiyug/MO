"""Settings → 网络: proxy selection, fake-ip trust, git/env wiring, error copy, recommendation."""

from __future__ import annotations

import asyncio
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest

from mo_api.services import network_config as nc
from mo_api.services import notebook_ingest, notebook_repo
from mo_api.services.notebook_ingest import SourceIngestError


def _set(mode="auto", proxy_url="", trust=None):
    nc._cache = nc.NetworkPrefs(mode=mode, proxy_url=proxy_url, trust_fake_ip=trust, saved=True)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in nc._ENV_PROXY_VARS:
        monkeypatch.delenv(name, raising=False)


def test_modes_pick_proxy(monkeypatch):
    _set("direct")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:7890")
    assert nc.effective_proxy() is None
    assert nc.httpx_kwargs(timeout=3)["trust_env"] is False
    _set("system")
    assert nc.effective_proxy() == "http://127.0.0.1:7890"
    _set("auto")
    assert nc.effective_proxy() == "http://127.0.0.1:7890"
    _set("custom", "socks5h://127.0.0.1:7897")
    kw = nc.httpx_kwargs(timeout=3, trust_env=True)
    assert kw["proxy"] == "socks5h://127.0.0.1:7897" and kw["trust_env"] is False and kw["timeout"] == 3


def test_normalize_proxy_url():
    assert nc.normalize_proxy_url("127.0.0.1:7890") == "http://127.0.0.1:7890"
    assert nc.normalize_proxy_url("socks5://127.0.0.1:1080/") == "socks5://127.0.0.1:1080"
    for bad in ("ftp://x:1", "http://hostonly"):
        with pytest.raises(nc.NetworkConfigError):
            nc.normalize_proxy_url(bad)


def test_save_validates_custom():
    with pytest.raises(nc.NetworkConfigError):
        nc.save("custom", "")
    with pytest.raises(nc.NetworkConfigError):
        nc.save("weird")


def test_git_args_and_env(monkeypatch):
    monkeypatch.setenv("ALL_PROXY", "http://env:1")
    _set("custom", "http://127.0.0.1:8889")
    assert nc.git_config_args() == ["-c", "http.proxy=http://127.0.0.1:8889", "-c", "https.proxy=http://127.0.0.1:8889"]
    env = nc.subprocess_env()
    assert env["HTTPS_PROXY"] == env["ALL_PROXY"] == "http://127.0.0.1:8889"
    _set("direct")
    assert nc.git_config_args() == ["-c", "http.proxy=", "-c", "https.proxy="]
    assert "ALL_PROXY" not in nc.subprocess_env()


def test_research_env(monkeypatch):
    _set("custom", "http://127.0.0.1:7890", trust=True)
    assert nc.research_env_updates() == {
        "HTTPS_PROXY": "http://127.0.0.1:7890", "HTTP_PROXY": "http://127.0.0.1:7890",
        "ALL_PROXY": "http://127.0.0.1:7890", "ALLOW_PRIVATE_URLS": "true",
    }


def test_trust_fake_ip_precedence(monkeypatch):
    _set("auto", trust=None)
    monkeypatch.setattr(nc, "_auto_fake_ip", lambda: True)
    assert nc.trust_fake_ip() is True          # auto mode + TUN detected
    _set("direct", trust=None)
    assert nc.trust_fake_ip() is False         # other modes need the explicit switch
    _set("direct", trust=True)
    assert nc.trust_fake_ip() is True
    _set("auto", trust=False)
    assert nc.trust_fake_ip() is False         # explicit off wins


def test_redacts_credentials():
    _set("custom", "http://user:secret@127.0.0.1:7890")
    out = nc.public()
    assert "secret" not in str(out) and out["proxy_url"] == "http://***@127.0.0.1:7890"


def _fake_dns(monkeypatch, address):
    async def getaddrinfo(self, host, port, **kw):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]

    monkeypatch.setattr(asyncio.base_events.BaseEventLoop, "getaddrinfo", getaddrinfo)


async def test_fake_ip_blocked_has_specific_message(monkeypatch):
    _fake_dns(monkeypatch, "198.18.0.7")
    _set("direct", trust=False)
    with pytest.raises(SourceIngestError) as info:
        await notebook_ingest._resolve_public("github.com", 443)
    assert info.value.code == "URL_FAKE_IP_BLOCKED"
    assert "设置 → 网络" in info.value.message and "198.18" in info.value.message
    mapped = notebook_repo._github_error(info.value)
    assert mapped.code == "REPO_FAKE_IP_BLOCKED" and "无法访问 GitHub" not in mapped.message


async def test_fake_ip_trusted_for_domains_only(monkeypatch):
    _fake_dns(monkeypatch, "198.18.0.7")
    _set("direct", trust=True)
    await notebook_ingest._resolve_public("github.com", 443)  # allowed
    with pytest.raises(SourceIngestError) as info:
        notebook_ingest.validate_url_shape("https://198.18.0.7/")
    assert info.value.code == "URL_BLOCKED"
    _fake_dns(monkeypatch, "10.0.0.5")
    with pytest.raises(SourceIngestError) as info:
        await notebook_ingest._resolve_public("intranet.example.com", 443)
    assert info.value.code == "URL_BLOCKED"   # private ranges stay blocked


async def test_proxy_unreachable_message(monkeypatch):
    _fake_dns(monkeypatch, "140.82.112.3")
    sock = socket.socket(); sock.bind(("127.0.0.1", 0)); port = sock.getsockname()[1]; sock.close()
    _set("custom", f"http://127.0.0.1:{port}")
    with pytest.raises(SourceIngestError) as info:
        await notebook_ingest.fetch_bytes("https://api.github.com/zen")
    assert info.value.code == "URL_PROXY_UNREACHABLE"
    assert f"127.0.0.1:{port}" in info.value.message
    assert notebook_repo._github_error(info.value).code == "REPO_PROXY_UNREACHABLE"


def test_github_errors_rate_limit_and_timeout():
    rl = notebook_repo._github_error(SourceIngestError("URL_FETCH_FAILED", "网页返回 HTTP 429，无法读取"))
    assert rl.code == "REPO_RATE_LIMITED"
    to = notebook_repo._github_error(SourceIngestError("URL_TIMEOUT", "x"))
    assert to.code == "REPO_TIMEOUT" and "设置 → 网络" in to.message


class _Proxy(BaseHTTPRequestHandler):
    seen: list[str] = []

    def do_GET(self):  # plain-http forward proxy request: absolute URL in the request line
        _Proxy.seen.append(self.path)
        body = b"via-proxy"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


async def test_httpx_clients_route_through_custom_proxy():
    server = HTTPServer(("127.0.0.1", 0), _Proxy)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        _set("custom", f"http://127.0.0.1:{server.server_port}")
        async with httpx.AsyncClient(**nc.httpx_kwargs(timeout=5)) as client:
            response = await client.get("http://example.invalid/hello")
        assert response.text == "via-proxy"
        assert _Proxy.seen[-1] == "http://example.invalid/hello"
    finally:
        server.shutdown()


def test_probe_port_detects_http_proxy():
    server = HTTPServer(("127.0.0.1", 0), _Proxy)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        found = nc._probe_port(server.server_port)
        assert found and "http" in found["kinds"] and found["url"].startswith("http://127.0.0.1:")
    finally:
        server.shutdown()
    assert nc._probe_port(1) is None


def _report(**kw):
    base = {"fake_ip_detected": False, "local_proxies": [], "targets": [
        {"id": "github_api", "status": "timeout"}, {"id": "deepseek", "status": "ok"}]}
    base.update(kw)
    return base


def test_recommendation():
    assert nc.recommend(_report(fake_ip_detected=True))["trust_fake_ip"] is True
    rec = nc.recommend(_report(local_proxies=[{"port": 7890, "url": "http://127.0.0.1:7890", "label": "HTTP 代理"}]))
    assert rec["mode"] == "custom" and rec["proxy_url"] == "http://127.0.0.1:7890"
    ok = nc.recommend(_report(targets=[{"id": "github_api", "status": "ok"}]))
    assert ok["mode"] == "auto"
