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


def _fake_dns_many(monkeypatch, *addresses):
    async def getaddrinfo(self, host, port, **kw):
        return [
            (socket.AF_INET6 if ":" in a else socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, port))
            for a in addresses
        ]

    monkeypatch.setattr(asyncio.base_events.BaseEventLoop, "getaddrinfo", getaddrinfo)


@pytest.mark.parametrize(
    "value,expected",
    [
        ("198.18.0.5", True),
        ("198.19.255.1", True),
        ("::ffff:198.18.0.5", True),
        ("fdfe:dcba:9876::5", True),
        ("fdfe:dcba:9877::5", False),
        ("10.0.0.5", False),
        ("127.0.0.1", False),
        ("169.254.169.254", False),
        ("fe80::1", False),
        ("8.8.8.8", False),
    ],
)
def test_is_fake_ip_unified(value, expected):
    _set("auto")
    assert nc.is_fake_ip(value) is expected
    assert notebook_ingest._is_fake_ip(value) is expected


async def test_dual_stack_fake_ip_trusted(monkeypatch):
    """Clash TUN with IPv6: A 198.18.x.x + AAAA fdfe:dcba:9876::x (the user's 'all 6 failed' case)."""
    _fake_dns_many(monkeypatch, "198.18.0.5", "fdfe:dcba:9876::5")
    _set("auto", trust=True)
    await notebook_ingest._resolve_public("arxiv.org", 443)
    _fake_dns_many(monkeypatch, "::ffff:198.18.0.9")
    await notebook_ingest._resolve_public("github.com", 443)


async def test_dual_stack_fake_ip_untrusted_reports_fake_ip(monkeypatch):
    _fake_dns_many(monkeypatch, "198.18.0.5", "fdfe:dcba:9876::5")
    _set("direct", trust=False)
    with pytest.raises(SourceIngestError) as info:
        await notebook_ingest._resolve_public("arxiv.org", 443)
    assert info.value.code == "URL_FAKE_IP_BLOCKED"


async def test_fake_ip_mixed_with_unknown_private_points_to_ranges(monkeypatch):
    _fake_dns_many(monkeypatch, "198.18.0.5", "100.64.0.5")
    _set("auto", trust=True)
    with pytest.raises(SourceIngestError) as info:
        await notebook_ingest._resolve_public("arxiv.org", 443)
    assert info.value.code == "URL_FAKE_IP_BLOCKED" and "100.64.0.5" in info.value.message


async def test_custom_fake_ip_ranges(monkeypatch):
    _fake_dns_many(monkeypatch, "100.64.0.5")
    nc._cache = nc.NetworkPrefs(mode="auto", trust_fake_ip=True, saved=True, fake_ip_ranges="100.64.0.0/10")
    await notebook_ingest._resolve_public("arxiv.org", 443)
    nc._cache = nc.NetworkPrefs(mode="auto", trust_fake_ip=False, saved=True, fake_ip_ranges="100.64.0.0/10")
    with pytest.raises(SourceIngestError) as info:
        await notebook_ingest._resolve_public("arxiv.org", 443)
    assert info.value.code == "URL_FAKE_IP_BLOCKED"
    with pytest.raises(SourceIngestError):  # literal IPs never trusted
        notebook_ingest.validate_url_shape("https://100.64.0.5/")


@pytest.mark.parametrize("bad", ["127.0.0.1", "::1", "169.254.169.254", "fe80::1", "0.0.0.0"])
async def test_always_blocked_even_with_trust(monkeypatch, bad):
    _fake_dns_many(monkeypatch, "198.18.0.5", bad)
    nc._cache = nc.NetworkPrefs(mode="auto", trust_fake_ip=True, saved=True, fake_ip_ranges="10.0.0.0/8")
    with pytest.raises(SourceIngestError) as info:
        await notebook_ingest._resolve_public("arxiv.org", 443)
    assert info.value.code == "URL_BLOCKED"


@pytest.mark.parametrize("bad", ["127.0.0.0/8", "169.254.0.0/16", "fe80::/10", "0.0.0.0/0", "1.2.3.4/4", "nope"])
def test_fake_ip_ranges_validation(bad):
    with pytest.raises(nc.NetworkConfigError):
        nc.parse_fake_ip_ranges(bad)
    assert nc.normalize_fake_ip_ranges("100.64.0.0/10，28.0.0.1/8") == "100.64.0.0/10, 28.0.0.0/8"


def test_auto_detect_accepts_ipv6_fake_ip(monkeypatch):
    _set("auto")
    monkeypatch.setattr(
        nc.socket, "getaddrinfo",
        lambda *a, **k: [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("fdfe:dcba:9876::3", 443, 0, 0)),
                         (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("140.82.112.3", 443))],
    )
    assert nc.resolves_to_fake_ip("github.com") is True


def test_repo_url_blocked_has_specific_code():
    mapped = notebook_repo._github_error(SourceIngestError("URL_BLOCKED", "x"))
    assert mapped.code == "REPO_URL_BLOCKED" and "设置 → 网络" in mapped.message


# --- Clash Verge 2.5.4 / mihomo 1.19.31 (user's machine): every host answers A + AAAA fake-ip ---
USER_ANSWERS = {
    "arxiv.org": ["198.18.0.213", "2001:2::d3"],
    "export.arxiv.org": ["198.18.0.209", "2001:2::d0"],
    "api.semanticscholar.org": ["198.18.0.211", "2001:2::d1"],
    "github.com": ["198.18.0.98", "2001:2::61"],
    "api.github.com": ["198.18.0.192", "2001:2::be"],
    "doi.org": ["198.18.0.215", "2001:2::d5"],
}


@pytest.mark.parametrize("host", sorted(USER_ANSWERS))
async def test_user_clash_verge_dual_stack_trusted(monkeypatch, host):
    _fake_dns_many(monkeypatch, *USER_ANSWERS[host])
    _set("auto", trust=True)
    await notebook_ingest._resolve_public(host, 443)


async def test_user_clash_verge_dual_stack_untrusted_says_fake_ip(monkeypatch):
    _fake_dns_many(monkeypatch, *USER_ANSWERS["arxiv.org"])
    _set("auto", trust=False)
    with pytest.raises(SourceIngestError) as info:
        await notebook_ingest._resolve_public("arxiv.org", 443)
    assert info.value.code == "URL_FAKE_IP_BLOCKED"
    assert notebook_repo._github_error(info.value).code == "REPO_FAKE_IP_BLOCKED"


@pytest.mark.parametrize("answers", [["2001:2::d3"], ["198.18.0.213"], ["fc00::5"], ["fc00::5", "198.18.3.4"]])
async def test_single_family_and_singbox_fake_ip(monkeypatch, answers):
    _fake_dns_many(monkeypatch, *answers)
    _set("auto", trust=True)
    await notebook_ingest._resolve_public("arxiv.org", 443)


def test_detect_marks_user_dual_stack_as_fake_ip(monkeypatch):
    _set("auto")
    monkeypatch.setattr(
        nc.socket, "getaddrinfo",
        lambda host, *a, **k: [(socket.AF_INET6 if ":" in x else socket.AF_INET, socket.SOCK_STREAM, 6, "", (x, 443))
                               for x in USER_ANSWERS.get(host, USER_ANSWERS["github.com"])],
    )
    assert nc._dns("github.com")["fake_ip"] is True
    assert nc.resolves_to_fake_ip("github.com") is True
    assert nc.recommend({"fake_ip_detected": True, "targets": [], "local_proxies": []})["trust_fake_ip"] is True


# --- explicit proxy: the proxy resolves names remotely, local fake-ip DNS is irrelevant ---
async def test_explicit_proxy_skips_local_dns_guard(monkeypatch):
    _fake_dns_many(monkeypatch, "10.0.0.5", "fe80::1")
    _set("custom", "http://127.0.0.1:7897")
    await notebook_ingest._guard_host("arxiv.org", 443)
    with pytest.raises(SourceIngestError) as info:
        await notebook_ingest._guard_host("nas", 443)
    assert info.value.code == "URL_BLOCKED"
    for url in ("https://127.0.0.1/", "https://[2001:2::1]/", "https://router.lan/", "https://localhost/"):
        with pytest.raises(SourceIngestError):
            notebook_ingest.validate_url_shape(url)
    _set("direct")
    with pytest.raises(SourceIngestError):
        await notebook_ingest._guard_host("arxiv.org", 443)


# --- auto-learn unknown fake-ip pools from several public domains ---
def test_learn_fake_ip_ranges():
    hosts = ["a.com", "b.com", "c.com", "d.com"]
    learned = nc.learn_fake_ip_ranges({h: [f"10.10.0.{i + 1}", f"fd12:3456::{i + 1}"] for i, h in enumerate(hosts)})
    assert learned == ["10.10.0.0/16", "fd12:3456::/64"]
    assert nc.learn_fake_ip_ranges(USER_ANSWERS) == []  # already known pools: nothing new to store
    assert nc.learn_fake_ip_ranges({h: ["10.10.0.1"] for h in hosts}) == []  # sinkhole, not fake-ip
    assert nc.learn_fake_ip_ranges({h: [f"10.10.0.{i + 1}"] for i, h in enumerate(hosts[:2])}) == []  # too few
    assert nc.learn_fake_ip_ranges({**{h: [f"10.10.0.{i + 1}"] for i, h in enumerate(hosts)}, "e.com": ["8.8.8.8"]}) == []
    assert nc.learn_fake_ip_ranges({h: [f"127.0.0.{i + 1}"] for i, h in enumerate(hosts)}) == []


def test_learned_ranges_are_trusted(monkeypatch):
    nc._cache = nc.NetworkPrefs(mode="auto", trust_fake_ip=True, saved=True, learned_fake_ip_ranges="10.10.0.0/16")
    assert nc.is_fake_ip("10.10.3.4") and not nc.is_fake_ip("10.11.0.1")


# --- system proxy (Windows registry / macOS scutil) and Clash external-controller ---
def test_parse_windows_and_mac_proxy():
    assert nc.parse_windows_proxy_server("127.0.0.1:7897") == "http://127.0.0.1:7897"
    assert nc.parse_windows_proxy_server("http=127.0.0.1:7890;https=127.0.0.1:7890") == "http://127.0.0.1:7890"
    assert nc.parse_windows_proxy_server("socks=127.0.0.1:1080") == "socks5h://127.0.0.1:1080"
    assert nc.parse_windows_proxy_server("") is None
    mac = "<dictionary> {\n  HTTPEnable : 1\n  HTTPPort : 6152\n  HTTPProxy : 127.0.0.1\n  HTTPSEnable : 0\n}"
    assert nc.parse_scutil_proxy(mac) == "http://127.0.0.1:6152"
    assert nc.parse_scutil_proxy("<dictionary> {\n  HTTPEnable : 0\n}") is None


def test_system_mode_uses_os_proxy(monkeypatch):
    for name in nc._ENV_PROXY_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(nc, "os_proxy", lambda: "http://127.0.0.1:7897")
    _set("system")
    assert nc.effective_proxy() == "http://127.0.0.1:7897"
    _set("auto")
    assert nc.effective_proxy() is None


def _serve(status, body):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_clash_controller_probe():
    import json

    cfg = {"mixed-port": 7897, "mode": "global", "tun": {"enable": True},
           "dns": {"fake-ip-range": "198.18.0.1/16", "fake-ip-range6": "2001:2::/64"}}
    server = _serve(200, json.dumps(cfg))
    try:
        info = nc._probe_clash_controller(server.server_address[1])
    finally:
        server.shutdown()
    assert info["ports"] == {"mixed-port": 7897} and info["tun"] is True
    assert info["fake_ip_ranges"] == ["198.18.0.0/16", "2001:2::/64"]
    locked = _serve(401, "{}")
    try:
        assert nc._probe_clash_controller(locked.server_address[1]) == {"port": locked.server_address[1], "auth_required": True}
    finally:
        locked.shutdown()


def test_common_ports_cover_popular_clients():
    for port in (7897, 7890, 7891, 7892, 7893, 1080, 10808, 10809, 2080, 6152, 6153, 8889):
        assert port in nc.COMMON_PORTS
