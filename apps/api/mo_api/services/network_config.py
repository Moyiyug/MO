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
import re
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

logger = logging.getLogger("mo_api.network")

MODES = ("auto", "direct", "system", "custom")
PROXY_SCHEMES = ("http", "https", "socks5", "socks5h")
FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")
# Clash / mihomo defaults: fake-ip-range 198.18.0.1/16 (inside 198.18.0.0/15) and fake-ip-range6.
# Known fake-ip pools: Clash/mihomo IPv4 default, Clash Verge Rev fake-ip-range6 (2001:2::/64 inside the
# RFC 5180 benchmarking /48), mihomo's documented fdfe:dcba:9876::/64, and sing-box's inet6_range fc00::/18.
DEFAULT_FAKE_IP_NETS = tuple(
    ipaddress.ip_network(n) for n in ("198.18.0.0/15", "2001:2::/48", "fdfe:dcba:9876::/64", "fc00::/18")
)
# Never trusted, even inside a fake-ip range: cloud metadata endpoints.
_METADATA_IPS = frozenset(ipaddress.ip_address(a) for a in ("169.254.169.254", "fd00:ec2::254", "100.100.100.200"))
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
    fake_ip_ranges: str = ""
    learned_fake_ip_ranges: str = ""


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
                fake_ip_ranges=getattr(row, "fake_ip_ranges", "") or "",
                learned_fake_ip_ranges=getattr(row, "learned_fake_ip_ranges", "") or "",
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


# Ranges that may never be declared fake-ip (metadata IPs are refused per address instead).
_FORBIDDEN_RANGE_NETS = tuple(
    ipaddress.ip_network(n)
    for n in ("0.0.0.0/8", "127.0.0.0/8", "169.254.0.0/16", "224.0.0.0/4", "::/127", "fe80::/10", "ff00::/8")
)


def parse_fake_ip_ranges(raw: str) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    """Parse user fake-ip ranges (comma/space/newline separated CIDRs). Raises NetworkConfigError."""
    nets: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for token in re.split(r"[\s,;，]+", raw or ""):
        if not token:
            continue
        try:
            net = ipaddress.ip_network(token, strict=False)
        except ValueError as exc:
            raise NetworkConfigError("invalid_fake_ip_range", f"fake-ip 网段格式不正确：{token}") from exc
        min_prefix = 8 if net.version == 4 else 32
        if net.prefixlen < min_prefix:
            raise NetworkConfigError("invalid_fake_ip_range", f"fake-ip 网段过大：{token}（IPv4 至少 /8，IPv6 至少 /32）。")
        if any(net.overlaps(bad) for bad in _FORBIDDEN_RANGE_NETS if bad.version == net.version):
            raise NetworkConfigError("invalid_fake_ip_range", f"不能把本机、链路本地或组播地址当作 fake-ip：{token}")
        nets.append(net)
    return nets


def normalize_fake_ip_ranges(raw: str) -> str:
    return ", ".join(str(n) for n in parse_fake_ip_ranges(raw))


def save(
    mode: str, proxy_url: str = "", trust_fake_ip: bool | None = None, fake_ip_ranges: str | None = None
) -> NetworkPrefs:
    global _cache
    if mode not in MODES:
        raise NetworkConfigError("invalid_mode", "不支持的网络模式。")
    ranges = current().fake_ip_ranges if fake_ip_ranges is None else normalize_fake_ip_ranges(fake_ip_ranges)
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
        row.fake_ip_ranges = ranges
        learned = row.learned_fake_ip_ranges or ""
        session.add(row)
        session.commit()
    with _lock:
        _cache = NetworkPrefs(mode, url, trust_fake_ip, now.isoformat(), True, ranges, learned)
        return _cache


def save_learned_ranges(ranges: list[str]) -> None:
    """Persist fake-ip pools learned by detection (merged with earlier ones); never raises."""
    global _cache
    prefs = current()
    merged = sorted(set(filter(None, (prefs.learned_fake_ip_ranges or "").split(", "))) | set(ranges))
    text = ", ".join(merged)
    if text == prefs.learned_fake_ip_ranges:
        return
    try:
        from sqlmodel import Session

        from ..storage.agent_tables import NetworkSettingsTable
        from ..storage.db import get_engine

        with Session(get_engine()) as session:
            row = session.get(NetworkSettingsTable, _SINGLETON) or NetworkSettingsTable(id=_SINGLETON)
            row.learned_fake_ip_ranges = text
            session.add(row)
            session.commit()
    except Exception as exc:  # noqa: BLE001 - learning is best effort
        logger.info("network learned ranges not saved: %s", type(exc).__name__)
    with _lock:
        _cache = replace(prefs, learned_fake_ip_ranges=text)


# ----------------------------------------------------------------------------- effective values


def env_proxy() -> str | None:
    for name in _ENV_PROXY_VARS:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return None


_os_proxy_cache: tuple[float, str | None] | None = None


def _windows_proxy() -> str | None:
    import winreg  # type: ignore[import-not-found]

    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Internet Settings")
    try:
        if not winreg.QueryValueEx(key, "ProxyEnable")[0]:
            return None
        server = str(winreg.QueryValueEx(key, "ProxyServer")[0] or "").strip()
    finally:
        winreg.CloseKey(key)
    return parse_windows_proxy_server(server)


def parse_windows_proxy_server(server: str) -> str | None:
    """``127.0.0.1:7897`` or ``http=h:p;https=h:p;socks=h:p`` -> proxy URL."""
    if not server:
        return None
    if "=" not in server:
        return normalize_proxy_url(server)
    parts = dict(item.split("=", 1) for item in server.split(";") if "=" in item)
    for key, scheme in (("https", "http"), ("http", "http"), ("socks", "socks5h")):
        if parts.get(key):
            return normalize_proxy_url(f"{scheme}://{parts[key].split('://')[-1]}")
    return None


def parse_scutil_proxy(text: str) -> str | None:
    """Parse ``scutil --proxy`` output (macOS)."""
    values = dict(re.findall(r"^\s*(\w+)\s*:\s*(\S+)", text, re.M))
    for prefix, scheme in (("HTTPS", "http"), ("HTTP", "http"), ("SOCKS", "socks5h")):
        if values.get(f"{prefix}Enable") == "1" and values.get(f"{prefix}Proxy") and values.get(f"{prefix}Port"):
            return f"{scheme}://{values[f'{prefix}Proxy']}:{values[f'{prefix}Port']}"
    return None


def os_proxy() -> str | None:
    """System proxy from the OS settings (Windows registry / macOS scutil); cached 30 s. Linux: env only."""
    global _os_proxy_cache
    now = time.monotonic()
    if _os_proxy_cache and now - _os_proxy_cache[0] < 30:
        return _os_proxy_cache[1]
    found: str | None = None
    try:
        if sys.platform == "win32":
            found = _windows_proxy()
        elif sys.platform == "darwin":
            out = subprocess.run(["scutil", "--proxy"], capture_output=True, timeout=2, text=True)
            found = parse_scutil_proxy(out.stdout)
    except Exception:  # noqa: BLE001 - detection is best effort
        found = None
    _os_proxy_cache = (now, found)
    return found


def system_proxy() -> str | None:
    return env_proxy() or os_proxy()


def effective_proxy(prefs: NetworkPrefs | None = None) -> str | None:
    prefs = prefs or current()
    if prefs.mode == "direct":
        return None
    if prefs.mode == "custom":
        return prefs.proxy_url or None
    if prefs.mode == "system":
        return system_proxy()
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
    """Blocking DNS probe; True when any answer for ``host`` is a fake-ip (v4 or v6)."""
    result: list[bool] = []

    def run() -> None:
        try:
            infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
            addrs = {info[4][0] for info in infos}
            result.append(any(is_fake_ip(a) for a in addrs))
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


def _ip(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        ip = ipaddress.ip_address(str(value).split("%", 1)[0])
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip


def is_always_blocked(value: str) -> bool:
    """Loopback / link-local / unspecified / multicast / metadata: blocked even with trust on."""
    ip = _ip(value)
    if ip is None:
        return True
    return bool(ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast or ip in _METADATA_IPS)


def fake_ip_networks(prefs: NetworkPrefs | None = None) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    prefs = prefs or current()
    nets = list(DEFAULT_FAKE_IP_NETS)
    for raw in (prefs.fake_ip_ranges, prefs.learned_fake_ip_ranges):
        try:
            nets += parse_fake_ip_ranges(raw)
        except NetworkConfigError:
            pass
    return nets


def learn_fake_ip_ranges(answers: dict[str, list[str]], *, min_hosts: int = 3) -> list[str]:
    """Infer fake-ip pools from DNS answers for several well-known public domains.

    A family (v4/v6) is learned only when >= ``min_hosts`` domains answered, every answer is
    non-global (reserved / private / benchmark), distinct domains got distinct addresses, and all
    of them sit close together in one /16 (v4) or /64 (v6) — how fake-ip pools hand out addresses.
    """
    learned: list[str] = []
    for version, prefix in ((4, 16), (6, 64)):
        per_host: dict[str, set] = {}
        for host, addrs in answers.items():
            ips = {ip for ip in (_ip(a) for a in addrs) if ip is not None and ip.version == version}
            if ips:
                per_host[host] = ips
        if len(per_host) < min_hosts:
            continue
        flat = [ip for ips in per_host.values() for ip in ips]
        if any(ip.is_global or is_always_blocked(str(ip)) for ip in flat):
            continue
        if len({min(ips) for ips in per_host.values()}) < len(per_host):
            continue  # several domains share one address: a sinkhole / captive portal, not fake-ip
        net = ipaddress.ip_network(f"{flat[0]}/{prefix}", strict=False)
        if not all(ip in net for ip in flat):
            continue
        if max(int(ip) for ip in flat) - min(int(ip) for ip in flat) > 65535:
            continue
        if any(net.overlaps(bad) for bad in _FORBIDDEN_RANGE_NETS if bad.version == version):
            continue
        if not any(net.subnet_of(known) for known in DEFAULT_FAKE_IP_NETS if known.version == version):
            learned.append(str(net))
    return learned


def is_fake_ip(value: str, prefs: NetworkPrefs | None = None) -> bool:
    """True for Clash/mihomo fake-ip answers: 198.18.0.0/15, ::ffff:198.18.x.x, fdfe:dcba:9876::/64, user ranges."""
    ip = _ip(value)
    if ip is None or is_always_blocked(str(ip)):
        return False
    return any(ip.version == net.version and ip in net for net in fake_ip_networks(prefs))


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
    "fake_ip_blocked": "域名被解析到 Clash TUN / fake-ip 假地址（如 198.18.x.x 或 2001:2::x），MO 的安全检查默认拦下了这类地址。请在「设置 → 网络」打开「信任 fake-ip」，或点「应用推荐配置」。",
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

# Clash Verge 7897, Clash/CFW 7890-7893, generic SOCKS 1080, v2rayN 10808/10809, sing-box 2080,
# Surge 6152/6153, Qv2ray/others 8889 and 20170/20171.
COMMON_PORTS = (7897, 7890, 7891, 7892, 7893, 1080, 10808, 10809, 2080, 6152, 6153, 8889, 20171, 20170)
CLASH_CONTROLLER_PORTS = (9097, 9090)
LEARN_HOSTS = ("github.com", "api.github.com", "arxiv.org", "export.arxiv.org", "api.semanticscholar.org",
               "api.openalex.org", "www.wikipedia.org", "example.com")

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
    return {"host": host, "addresses": addrs[:4], "fake_ip": any(is_fake_ip(a) for a in addrs), "ok": True}


def _probe_clash_controller(port: int, timeout: float = 0.6) -> dict[str, Any] | None:
    """Read a local Clash/mihomo external-controller ``/configs`` (no secret: skipped if auth needed)."""
    import json
    import urllib.error
    import urllib.request

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/configs", timeout=timeout) as resp:
            data = json.loads(resp.read(65536).decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            return {"port": port, "auth_required": True}
        return None
    except Exception:  # noqa: BLE001 - not a controller
        return None
    if not isinstance(data, dict) or not any(k in data for k in ("mixed-port", "port", "mode")):
        return None
    dns = data.get("dns") if isinstance(data.get("dns"), dict) else {}
    tun = data.get("tun") if isinstance(data.get("tun"), dict) else {}
    ranges = []
    for key in ("fake-ip-range", "fake-ip-range6"):
        value = data.get(key) or dns.get(key)
        if value:
            try:
                ranges.append(str(ipaddress.ip_network(str(value), strict=False)))
            except ValueError:
                pass
    ports = {k: data.get(k) for k in ("mixed-port", "port", "socks-port") if data.get(k)}
    return {"port": port, "auth_required": False, "mode": data.get("mode"), "tun": bool(tun.get("enable")),
            "ports": ports, "fake_ip_ranges": ranges}


def _full_dns(host: str) -> list[str]:
    try:
        return sorted({str(info[4][0]) for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)})
    except OSError:
        return []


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
    controllers = [c for c in await asyncio.gather(*(asyncio.to_thread(_probe_clash_controller, p) for p in CLASH_CONTROLLER_PORTS)) if c]
    full = await asyncio.gather(*(asyncio.to_thread(_full_dns, h) for h in LEARN_HOSTS))
    learned = learn_fake_ip_ranges(dict(zip(LEARN_HOSTS, full)))
    for ctl in controllers:
        learned += [r for r in ctl.get("fake_ip_ranges", []) if not any(
            ipaddress.ip_network(r).subnet_of(k) for k in DEFAULT_FAKE_IP_NETS if k.version == ipaddress.ip_network(r).version)]
    if learned:
        save_learned_ranges(learned)
        prefs = current()
        trusted = trust_fake_ip(prefs)
    dns_hosts = ("github.com", "api.github.com", "arxiv.org")
    dns = await asyncio.gather(*(asyncio.to_thread(_dns, h) for h in dns_hosts))
    fake_ip = any(item["fake_ip"] for item in dns)
    if fake_ip:
        note_fake_ip_seen()
    ctl_ports = [int(v) for c in controllers for v in (c.get("ports") or {}).values() if isinstance(v, int)]
    ports = tuple(dict.fromkeys([*ctl_ports, *ports]))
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
        "os_proxy": _redact(os_proxy()),
        "learned_fake_ip_ranges": current().learned_fake_ip_ranges,
        "clash_controllers": controllers,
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
                "reason": "检测到 TUN / fake-ip（域名解析到 Clash 假地址，IPv4 或 IPv6）。保持自动直连，由 TUN 接管流量，并信任 fake-ip 域名。"}
    if env or report.get("os_proxy"):
        return {"mode": "system", "proxy_url": "", "trust_fake_ip": None,
                "reason": "检测到系统代理（环境变量或操作系统代理设置），使用系统代理。"}
    if foreign_ok:
        return {"mode": "auto", "proxy_url": "", "trust_fake_ip": None,
                "reason": "直连已能访问 GitHub 和论文服务，保持自动即可。"}
    if local:
        return {"mode": "custom", "proxy_url": local["url"], "trust_fake_ip": None,
                "reason": f"直连访问境外服务失败，但本机 {local['port']} 端口有{local['label']}（常见于 Clash 全局 / 规则模式），改用它。"}
    return {"mode": "auto", "proxy_url": "", "trust_fake_ip": None,
            "reason": "没有找到可用的本机代理。请启动 Clash 等代理软件（开启 TUN 或记下端口）后重新检测。"}
