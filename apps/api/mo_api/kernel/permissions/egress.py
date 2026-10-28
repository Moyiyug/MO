"""Egress allowlist proxy: enforces the network whitelist for proxy-aware clients.

dsh's sandbox vocabulary is file-only ("network and process visibility are outside this
vocabulary"), so this is an MO addition kept beside the seam rather than inside it.

A loopback HTTP proxy (``CONNECT host:port`` for HTTPS/git, absolute-URI requests for plain
HTTP) is started once per process. Every confined command gets ``HTTP(S)_PROXY``/``ALL_PROXY``
pointing at it with a per-call credential (``http://<token>@127.0.0.1:<port>``); the token
maps to that call's one-shot extra hosts (approved by the user). Hosts outside the whitelist
and the grant get ``403`` and are recorded so the tool can ask for escalation and retry once.

Enforcement is **partial**: clients that ignore proxy env (raw sockets) bypass it. Full
enforcement would need a network namespace with only the proxy reachable (not done).
"""

from __future__ import annotations

import asyncio
import base64
import secrets
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from .network import DEFAULT_WHITELIST, host_allowed

ENFORCEMENT = "partial"


@dataclass
class _Grant:
    extra: frozenset[str]
    denied: list[str] = field(default_factory=list)
    allowed: list[str] = field(default_factory=list)


class EgressProxy:
    def __init__(self, whitelist=DEFAULT_WHITELIST) -> None:
        self.whitelist = whitelist
        self._grants: dict[str, _Grant] = {}
        self._server: asyncio.base_events.Server | None = None
        self.port: int | None = None

    async def start(self) -> None:
        if self._server is None:
            self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
            self.port = self._server.sockets[0].getsockname()[1]

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    # ---- per-call grants ------------------------------------------------------------------
    def open_call(self, extra_hosts=()) -> str:
        token = secrets.token_hex(8)
        self._grants[token] = _Grant(frozenset(h.lower() for h in extra_hosts))
        return token

    def close_call(self, token: str) -> _Grant:
        return self._grants.pop(token, _Grant(frozenset()))

    def env(self, token: str) -> dict[str, str]:
        url = f"http://{token}:x@127.0.0.1:{self.port}"
        env = {k: url for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")}
        env["NO_PROXY"] = env["no_proxy"] = ""
        return env

    def allowed(self, token: str | None, host: str) -> bool:
        grant = self._grants.get(token or "")
        host = host.lower().rstrip(".")
        return grant is not None and (host_allowed(host, self.whitelist) or host in grant.extra)

    # ---- proxy ----------------------------------------------------------------------------
    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 30)
        except Exception:  # noqa: BLE001
            writer.close()
            return
        lines = head.decode("latin-1").split("\r\n")
        try:
            method, target, version = lines[0].split(" ", 2)
        except ValueError:
            writer.close()
            return
        headers = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()
        token = None
        auth = headers.get("proxy-authorization", "")
        if auth.lower().startswith("basic "):
            try:
                token = base64.b64decode(auth[6:]).decode().split(":", 1)[0]
            except Exception:  # noqa: BLE001
                token = None
        if method.upper() == "CONNECT":
            host, _, port = target.rpartition(":")
            host, port_n = host.strip("[]"), int(port or 443)
        else:
            parts = urlsplit(target)
            host, port_n = parts.hostname or "", parts.port or (443 if parts.scheme == "https" else 80)
        grant = self._grants.get(token or "")
        if not self.allowed(token, host):
            if grant is not None:
                grant.denied.append(host)
            writer.write(f"{version} 403 Forbidden\r\nContent-Type: text/plain\r\nConnection: close\r\n\r\n"
                         f"mo-egress: host {host} is not on the network whitelist\n".encode())
            await writer.drain()
            writer.close()
            return
        grant.allowed.append(host)  # type: ignore[union-attr]
        try:
            up_r, up_w = await asyncio.wait_for(asyncio.open_connection(host, port_n), 30)
        except Exception:  # noqa: BLE001
            writer.write(f"{version} 502 Bad Gateway\r\nConnection: close\r\n\r\n".encode())
            await writer.drain()
            writer.close()
            return
        if method.upper() == "CONNECT":
            writer.write(f"{version} 200 Connection Established\r\n\r\n".encode())
            await writer.drain()
        else:
            parts = urlsplit(target)
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            kept = [l for l in lines[1:] if l and not l.lower().startswith("proxy-")]
            up_w.write((f"{method} {path} {version}\r\n" + "\r\n".join(kept) + "\r\n\r\n").encode("latin-1"))
            await up_w.drain()

        async def pipe(src, dst):
            try:
                while data := await src.read(65536):
                    dst.write(data)
                    await dst.drain()
            except Exception:  # noqa: BLE001
                pass
            finally:
                try:
                    dst.close()
                except Exception:  # noqa: BLE001
                    pass

        await asyncio.gather(pipe(reader, up_w), pipe(up_r, writer))


_PROXY: EgressProxy | None = None


async def get_egress_proxy() -> EgressProxy:
    global _PROXY
    if _PROXY is None:
        _PROXY = EgressProxy()
    await _PROXY.start()
    return _PROXY
