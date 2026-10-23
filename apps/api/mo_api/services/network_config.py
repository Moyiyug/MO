"""Outbound network preferences (Settings → 网络), read at call time.

One place decides how MO reaches the internet so every outbound path agrees:
httpx clients (web fetch, GitHub, paper APIs, embeddings, key probes), git
(clone / ls-remote) and the gpt-researcher subprocess environment.

Modes
-----
* ``auto``   – use ``HTTPS_PROXY`` / ``ALL_PROXY`` from the launch environment if set,
               otherwise connect directly (Clash TUN / 全局 handles routing). When
               github.com resolves into the fake-ip range (198.18.0.0/15) fake-ip
               answers are trusted for *domain* requests automatically.
* ``direct`` – ignore every proxy variable.
* ``system`` – use the proxy from the environment (``trust_env``).
* ``custom`` – use ``proxy_url`` (http://, https://, socks5://, socks5h://).

``trust_fake_ip`` (None = follow mode / .env) only relaxes the SSRF guard for
host names resolving into 198.18.0.0/15. Literal IP URLs, loopback, private
and link-local ranges stay blocked.

Saved values live in the ``network_settings`` table and override ``.env``.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
import socket
import subprocess
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

logger = logging.getLogger("mo_api.network")

MODES = ("auto", "direct", "system", "custom")
PROXY_SCHEMES = ("http", "https", "socks5", "socks5h")
FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")
SETTINGS_HINT = "可以到「设置 → 网络」一键检测并应用推荐配置。"
SETTINGS_PATH = "/settings/network"
_ENV_PROXY_VARS = ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy", "HTTP_PROXY", "http_proxy")
_SINGLETON = "global"
_FAKE_IP_TTL = 60.0


@dataclass
class NetworkPrefs:
    mode: str = "auto"
    proxy_url: str = ""
    trust_fake_ip: bool | None = None
    updated_at: str | None = None
    saved: bool = False


class NetworkConfigError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


_lock = threading.Lock()
_cache: NetworkPrefs | None = None
_fake_ip_seen: tuple[float, bool] | None = None


# ----------------------------------------------------------------------------- storage


def _load_from_db() -> NetworkPrefs:
    try:
        from sqlmodel import Session

        from ..storage.agent_tables import NetworkSettingsTable
        from ..storage.db import get_engine

        with Session(get_engine()) as session:
            row = session.get(NetworkSettingsTable, _SINGLETON)
            if row is None:
                return NetworkPrefs()
            return NetworkPrefs(
                mode=row.mode if row.mode in MODES else "auto",
                proxy_url=row.proxy_url or "",
                trust_fake_ip=row.trust_fake_ip,
                updated_at=row.updated_at.isoformat() if row.updated_at else None,
                saved=True,
            )
    except Exception as exc:  # table missing in an old DB / test DB: fall back to defaults
        logger.debug("network settings unavailable: %s", type(exc).__name__)
        return NetworkPrefs()


_load_from_db_impl = _load_from_db  # tests patch _load_from_db; keep the real loader reachable


def current() -> NetworkPrefs:
    global _cache
    with _lock:
        if _cache is None:
            _cache = _load_from_db()
        return _cache


def reset_cache() -> None:
    global _cache, _fake_ip_seen
    with _lock:
        _cache = None
        _fake_ip_seen = None


def normalize_proxy_url(raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        return ""
    if "://" not in value:
        value = "http://" + value
    parts = urlsplit(value)
    if parts.scheme.lower() not in PROXY_SCHEMES:
        raise NetworkConfigError("invalid_proxy", "代理地址只支持 http://、https://、socks5:// 或 socks5h://。")
    try:
        port = parts.port
    except ValueError as exc:
        raise NetworkConfigError("invalid_proxy", "代理端口不正确。") from exc
    if not parts.hostname or not port:
        raise NetworkConfigError("invalid_proxy", "代理地址需要包含主机和端口，例如 http://127.0.0.1:7890。")
    return value.rstrip("/")


def save(mode: str, proxy_url: str = "", trust_fake_ip: bool | None = None) -> NetworkPrefs:
    global _cache
    if mode not in MODES:
        raise NetworkConfigError("invalid_mode", "不支持的网络模式。")
    url = normalize_proxy_url(proxy_url)
    if mode == "custom" and not url:
        raise NetworkConfigError("invalid_proxy", "自定义代理模式需要填写代理地址。")
    from sqlmodel import Session

    from ..storage.agent_tables import NetworkSettingsTable
    from ..storage.db import get_engine

    now = datetime.now(timezone.utc)
    with Session(get_engine()) as session:
        row = session.get(NetworkSettingsTable, _SINGLETON)
        if row is None:
            row = NetworkSettingsTable(id=_SINGLETON)
        row.mode, row.proxy_url, row.trust_fake_ip, row.updated_at = mode, url, trust_fake_ip, now
        session.add(row)
        session.commit()
    with _lock:
        _cache = NetworkPrefs(mode, url, trust_fake_ip, now.isoformat(), True)
        return _cache


# ----------------------------------------------------------------------------- effective values


def env_proxy() -> str | None:
    for name in _ENV_PROXY_VARS:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return None


def effective_proxy(prefs: NetworkPrefs | None = None) -> str | None:
    prefs = prefs or current()
    if prefs.mode == "direct":
        return None
    if prefs.mode == "custom":
        return prefs.proxy_url or None
    return env_proxy()


def _env_trust_flags() -> bool:
    try:
        from ..config import get_settings

        settings = get_settings()
        return bool(
            getattr(settings, "notebook_url_trust_fake_ip", False)
            or getattr(settings, "web_research_allow_private_urls", False)
        )
    except Exception:
        return False


def resolves_to_fake_ip(host: str = "github.com", timeout: float = 3.0) -> bool:
    """Blocking DNS probe; True when every answer for ``host`` is in 198.18.0.0/15."""
    result: list[bool] = []

    def run() -> None:
        try:
            infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
            addrs = {info[4][0] for info in infos}
            result.append(bool(addrs) and all(is_fake_ip(a) for a in addrs))
        except OSError:
            result.append(False)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(timeout)
    return bool(result and result[0])


def _auto_fake_ip() -> bool:
    global _fake_ip_seen
    now = time.monotonic()
    if _fake_ip_seen and now - _fake_ip_seen[0] < _FAKE_IP_TTL:
        return _fake_ip_seen[1]
    seen = resolves_to_fake_ip()
    _fake_ip_seen = (now, seen)
    return seen


def note_fake_ip_seen() -> None:
    """Called by guards when a resolved answer was fake-ip (saves a DNS probe)."""
    global _fake_ip_seen
    _fake_ip_seen = (time.monotonic(), True)


def trust_fake_ip(prefs: NetworkPrefs | None = None) -> bool:
    prefs = prefs or current()
    if prefs.trust_fake_ip is not None:
        return prefs.trust_fake_ip
    if _env_trust_flags():
        return True
    return prefs.mode == "auto" and _auto_fake_ip()


def is_fake_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return isinstance(ip, ipaddress.IPv4Address) and ip in FAKE_IP_NET


def httpx_kwargs(**base: Any) -> dict[str, Any]:
    """Merge proxy settings into httpx.(Async)Client kwargs (caller kwargs otherwise kept)."""
    prefs = current()
    out = dict(base)
    proxy = effective_proxy(prefs)
    if proxy:
        out["proxy"] = proxy
        out["trust_env"] = False
    elif prefs.mode == "direct":
        out["trust_env"] = False
    elif prefs.mode in ("system", "auto") and "trust_env" in out and env_proxy():
        # Saved system/auto mode wins over a caller's trust_env=False default.
        out["proxy"] = env_proxy()
        out["trust_env"] = False
    return out


def git_config_args() -> list[str]:
    proxy = effective_proxy()
    if proxy:
        return ["-c", f"http.proxy={proxy}", "-c", f"https.proxy={proxy}"]
    if current().mode == "direct":
        return ["-c", "http.proxy=", "-c", "https.proxy="]
    return []


def subprocess_env(base: dict[str, str] | None = None) -> dict[str, str]:
    """Environment for git / child processes, with proxy variables set or stripped."""
    env = dict(os.environ if base is None else base)
    proxy = effective_proxy()
    if proxy or current().mode == "direct":
        for name in _ENV_PROXY_VARS:
            env.pop(name, None)
    if proxy:
        for name in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy"):
            env[name] = proxy
    return env


def research_env_updates() -> dict[str, str]:
    """Extra env for the gpt-researcher run (restored by the caller afterwards)."""
    out: dict[str, str] = {}
    proxy = effective_proxy()
    if proxy:
        out.update({"HTTPS_PROXY": proxy, "HTTP_PROXY": proxy, "ALL_PROXY": proxy})
    if trust_fake_ip():
        out["ALLOW_PRIVATE_URLS"] = "true"
    return out


# ----------------------------------------------------------------------------- error classification


def classify_exception(exc: BaseException) -> str:
    """Map a transport exception to fake_ip_blocked / proxy_unreachable / timeout / unreachable."""
    import httpx

    if isinstance(exc, httpx.ProxyError):
        return "proxy_unreachable"
    if isinstance(exc, httpx.TimeoutException):
        return "timeout"
    if isinstance(exc, httpx.ConnectError) and effective_proxy():
        # Through a proxy the only TCP connect httpx makes is to the proxy itself.
        return "proxy_unreachable"
    return "unreachable"


def proxy_label() -> str:
    proxy = effective_proxy()
    if not proxy:
        return "直连"
    parts = urlsplit(proxy)
    return f"{parts.scheme}://{parts.hostname}:{parts.port}"


MESSAGES = {
    "fake_ip_blocked": "域名被解析到 198.18.x.x（Clash TUN / fake-ip），MO 的安全检查默认拦下了这类地址。请在「设置 → 网络」打开「信任 fake-ip」，或点「应用推荐配置」。",
    "proxy_unreachable": "连不上代理 {proxy}。请确认 Clash 等代理软件在运行、端口正确，或到「设置 → 网络」改用直连 / 其他代理。",
    "timeout": "连接超时：当前网络到 {target} 很慢或被阻断。可以到「设置 → 网络」检测连通性并应用推荐配置。",
    "rate_limited": "{target} 暂时限流，请稍后重试；配置对应的 API Key 可以提高额度。",
    "unreachable": "无法连接 {target}（当前网络：{proxy}）。可以到「设置 → 网络」检测连通性并应用推荐配置。",
}


def message(kind: str, target: str = "该网站") -> str:
    return MESSAGES.get(kind, MESSAGES["unreachable"]).format(proxy=proxy_label(), target=target)


def public(prefs: NetworkPrefs | None = None) -> dict[str, Any]:
    prefs = prefs or current()
    data = asdict(prefs)
    data["effective_proxy"] = _redact(effective_proxy(prefs))
    data["env_proxy"] = _redact(env_proxy())
    data["effective_trust_fake_ip"] = trust_fake_ip(prefs)
    data["env_trust_fake_ip"] = _env_trust_flags()
    data["proxy_url"] = _redact(prefs.proxy_url) or ""
    return data


def _redact(url: str | None) -> str | None:
    """Hide proxy credentials (user:pass@) in anything shown to the browser."""
    if not url:
        return url
    parts = urlsplit(url)
    if parts.username or parts.password:
        host = parts.hostname or ""
        port = f":{parts.port}" if parts.port else ""
        return f"{parts.scheme}://***@{host}{port}"
    return url


# ----------------------------------------------------------------------------- detection

COMMON_PORTS = (7890, 7897, 7891, 1080, 10808, 10809, 8889, 20171, 20170)

TARGETS: tuple[dict[str, str], ...] = (
    {"id": "github_api", "label": "GitHub API", "kind": "http", "url": "https://api.github.com/zen", "host": "api.github.com", "purpose": "搜索仓库、读取仓库来源"},
    {"id": "github_git", "label": "GitHub 克隆（git）", "kind": "git", "url": "https://github.com/octocat/Hello-World.git", "host": "github.com", "purpose": "研究任务和发现来源克隆仓库"},
    {"id": "raw_github", "label": "GitHub 原始文件", "kind": "http", "url": "https://raw.githubusercontent.com/octocat/Hello-World/master/README", "host": "raw.githubusercontent.com", "purpose": "读取 README 和源码"},
    {"id": "arxiv", "label": "arXiv", "kind": "http", "url": "https://export.arxiv.org/api/query?search_query=all:transformer&max_results=1", "host": "export.arxiv.org", "purpose": "论文检索与 PDF 下载"},
    {"id": "semantic_scholar", "label": "Semantic Scholar", "kind": "http", "url": "https://api.semanticscholar.org/graph/v1/paper/search?query=attention&limit=1&fields=title", "host": "api.semanticscholar.org", "purpose": "论文检索与引用关系"},
    {"id": "openalex", "label": "OpenAlex", "kind": "http", "url": "https://api.openalex.org/works?search=attention&per-page=1", "host": "api.openalex.org", "purpose": "论文元数据"},
    {"id": "deepseek", "label": "DeepSeek", "kind": "http", "url": "https://api.deepseek.com/", "host": "api.deepseek.com", "purpose": "文本模型（国内服务，建议直连）"},
    {"id": "embedding", "label": "通义 Embedding", "kind": "http", "url": "https://dashscope.aliyuncs.com/", "host": "dashscope.aliyuncs.com", "purpose": "向量检索（国内服务，建议直连）"},
)
_DOMESTIC = {"deepseek", "embedding"}


def _dns(host: str) -> dict[str, Any]:
    try:
        addrs = sorted({info[4][0] for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)})
    except OSError:
        return {"host": host, "addresses": [], "fake_ip": False, "ok": False}
    return {"host": host, "addresses": addrs[:4], "fake_ip": bool(addrs) and all(is_fake_ip(a) for a in addrs), "ok": True}


def _probe_port(port: int, host: str = "127.0.0.1", timeout: float = 0.4) -> dict[str, Any] | None:
    kinds: list[str] = []
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.settimeout(1.0)
            sock.sendall(b"CONNECT github.com:443 HTTP/1.1\r\nHost: github.com:443\r\n\r\n")
            reply = sock.recv(16)
            if reply.startswith(b"HTTP/"):
                kinds.append("http")
    except OSError:
        if not kinds:
            # Closed port, or open but not answering HTTP: still try SOCKS below only if open.
            try:
                socket.create_connection((host, port), timeout=timeout).close()
            except OSError:
                return None
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.settimeout(1.0)
            sock.sendall(b"\x05\x01\x00")
            if sock.recv(2) == b"\x05\x00":
                kinds.append("socks5")
    except OSError:
        pass
    if not kinds:
        return {"port": port, "kinds": [], "url": None, "label": "端口开着，但不是 HTTP/SOCKS 代理"}
    url = f"http://127.0.0.1:{port}" if "http" in kinds else f"socks5h://127.0.0.1:{port}"
    label = "混合端口（HTTP + SOCKS5，Clash mixed-port）" if len(kinds) == 2 else ("HTTP 代理" if kinds == ["http"] else "SOCKS5 代理")
    return {"port": port, "kinds": kinds, "url": url, "label": label}


async def _probe_http(target: dict[str, str], proxy: str | None, timeout: float) -> dict[str, Any]:
    import httpx

    started = time.monotonic()
    kwargs: dict[str, Any] = {"timeout": httpx.Timeout(timeout, connect=min(timeout, 6.0)), "trust_env": False, "follow_redirects": True}
    if proxy:
        kwargs["proxy"] = proxy
    try:
        async with httpx.AsyncClient(**kwargs) as client:
            response = await client.get(target["url"], headers={"User-Agent": "MO-network-check/1.0"})
    except Exception as exc:
        return {"status": _transport_status(exc, proxy), "latency_ms": None, "detail": type(exc).__name__}
    latency = int((time.monotonic() - started) * 1000)
    if response.status_code in (403, 429) and target["id"] != "deepseek":
        return {"status": "rate_limited", "latency_ms": latency, "detail": f"HTTP {response.status_code}"}
    if response.status_code >= 500:
        return {"status": "http_error", "latency_ms": latency, "detail": f"HTTP {response.status_code}"}
    return {"status": "ok", "latency_ms": latency, "detail": f"HTTP {response.status_code}"}


def _transport_status(exc: BaseException, proxy: str | None) -> str:
    import httpx

    if isinstance(exc, httpx.ProxyError):
        return "proxy_unreachable"
    if isinstance(exc, httpx.TimeoutException):
        return "timeout"
    if proxy and isinstance(exc, httpx.ConnectError):
        return "proxy_unreachable"
    return "unreachable"


def _probe_git(target: dict[str, str], proxy: str | None, timeout: float) -> dict[str, Any]:
    args = ["git"]
    if proxy:
        args += ["-c", f"http.proxy={proxy}"]
    else:
        args += ["-c", "http.proxy="]
    args += ["ls-remote", "--heads", "--", target["url"]]
    env = {k: v for k, v in os.environ.items() if k not in _ENV_PROXY_VARS}
    if proxy:
        env["HTTPS_PROXY"] = env["https_proxy"] = proxy
    env["GIT_TERMINAL_PROMPT"] = "0"
    started = time.monotonic()
    try:
        result = subprocess.run(args, capture_output=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "latency_ms": None, "detail": "git ls-remote 超时"}
    except OSError:
        return {"status": "unreachable", "latency_ms": None, "detail": "未找到 git"}
    latency = int((time.monotonic() - started) * 1000)
    if result.returncode == 0:
        return {"status": "ok", "latency_ms": latency, "detail": "git ls-remote 成功"}
    err = result.stderr.decode(errors="replace").lower()
    if proxy and ("proxy" in err or "connection refused" in err):
        return {"status": "proxy_unreachable", "latency_ms": None, "detail": "代理连接失败"}
    if "timed out" in err:
        return {"status": "timeout", "latency_ms": None, "detail": "git 连接超时"}
    return {"status": "unreachable", "latency_ms": None, "detail": "git ls-remote 失败"}


async def detect(*, timeout: float = 8.0, ports: tuple[int, ...] = COMMON_PORTS) -> dict[str, Any]:
    """Run DNS, local-port and per-target probes with the current settings; return a report."""
    prefs = current()
    proxy = effective_proxy(prefs)
    trusted = trust_fake_ip(prefs)
    dns_hosts = ("github.com", "api.github.com", "arxiv.org")
    dns = await asyncio.gather(*(asyncio.to_thread(_dns, h) for h in dns_hosts))
    fake_ip = any(item["fake_ip"] for item in dns)
    if fake_ip:
        note_fake_ip_seen()
    port_results = await asyncio.gather(*(asyncio.to_thread(_probe_port, p) for p in ports))
    local_proxies = [p for p in port_results if p and p["url"]]

    async def one(target: dict[str, str]) -> dict[str, Any]:
        host_fake = (await asyncio.to_thread(_dns, target["host"]))["fake_ip"]
        if target["kind"] == "git":
            res = await asyncio.to_thread(_probe_git, target, proxy, timeout + 7)
        else:
            res = await _probe_http(target, proxy, timeout)
        res["fake_ip"] = host_fake
        if host_fake and not trusted and target["kind"] == "http":
            # The probe itself is not guarded, but MO's guarded fetchers would refuse this host.
            res["guard_blocked"] = True
        return {**{k: target[k] for k in ("id", "label", "purpose")}, **res}

    targets = await asyncio.gather(*(one(t) for t in TARGETS))
    report = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "settings": public(prefs),
        "proxy_in_use": proxy_label(),
        "dns": list(dns),
        "fake_ip_detected": fake_ip,
        "env_proxy": _redact(env_proxy()),
        "local_proxies": local_proxies,
        "targets": targets,
    }
    report["recommendation"] = recommend(report)
    return report


def recommend(report: dict[str, Any]) -> dict[str, Any]:
    """Pick the simplest working settings from a detection report."""
    fake = bool(report.get("fake_ip_detected"))
    foreign_ok = all(t["status"] == "ok" or t["status"] == "rate_limited" for t in report["targets"] if t["id"] not in _DOMESTIC)
    env = env_proxy()
    local = (report.get("local_proxies") or [None])[0]
    if fake:
        return {"mode": "auto", "proxy_url": "", "trust_fake_ip": True,
                "reason": "检测到 TUN / fake-ip（github.com 解析到 198.18.x.x）。保持自动直连，由 TUN 接管流量，并信任 fake-ip 域名。"}
    if env:
        return {"mode": "system", "proxy_url": "", "trust_fake_ip": None,
                "reason": "检测到环境变量里的代理，使用系统代理。"}
    if foreign_ok:
        return {"mode": "auto", "proxy_url": "", "trust_fake_ip": None,
                "reason": "直连已能访问 GitHub 和论文服务，保持自动即可。"}
    if local:
        return {"mode": "custom", "proxy_url": local["url"], "trust_fake_ip": None,
                "reason": f"直连访问境外服务失败，但本机 {local['port']} 端口有{local['label']}（常见于 Clash 全局 / 规则模式），改用它。"}
    return {"mode": "auto", "proxy_url": "", "trust_fake_ip": None,
            "reason": "没有找到可用的本机代理。请启动 Clash 等代理软件（开启 TUN 或记下端口）后重新检测。"}
