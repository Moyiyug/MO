"""Shared HTTP client for paper sources: budget, arXiv spacing, one retry."""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

import httpx

from mo_api.adapters.paper_sources.base import (
    SourceBudgetExceeded,
    SourceRateLimited,
    SourceUnavailable,
)

logger = logging.getLogger(__name__)

_ARXIV_HOSTS = frozenset(
    {"arxiv.org", "export.arxiv.org", "www.arxiv.org", "cn.arxiv.org", "ar5iv.labs.arxiv.org", "ar5iv.org"}
)
_ARXIV_GAP_S = 3.0
_RETRY_CAP_S = 5.0
_RETRY_STATUSES = frozenset({429, 503})


class SourceHttp:
    def __init__(
        self,
        *,
        timeout_s: float,
        max_requests: int,
        contact_email: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        clock: Callable[[], float] | None = None,
    ):
        self.timeout_s = timeout_s
        self.max_requests = max_requests
        self.contact_email = contact_email.strip()
        self.requests_used = 0
        self._sleep = sleep or _default_sleep
        self._clock = clock or time.monotonic
        self._last_arxiv_at: float | None = None
        self._last_host_at: dict[str, float] = {}
        from ...services.network_config import httpx_kwargs

        # A test transport bypasses the network entirely; otherwise honour Settings → 网络.
        client_kwargs = dict(
            timeout=httpx.Timeout(timeout_s),
            headers={"User-Agent": self.user_agent},
            transport=transport,
            follow_redirects=True,
        )
        self._client = httpx.AsyncClient(**(client_kwargs if transport is not None else httpx_kwargs(**client_kwargs)))

    @property
    def user_agent(self) -> str:
        base = "MO-paper-scout/1.0"
        if self.contact_email:
            return f"{base} (mailto:{self.contact_email})"
        return base

    async def get(
        self,
        url: str,
        *,
        params: dict | None = None,
        headers: dict | None = None,
        source: str,
        accept_bytes: bool = False,
        gap_s: float | None = None,
    ) -> httpx.Response:
        self.requests_used += 1
        if self.requests_used > self.max_requests:
            raise SourceBudgetExceeded("paper source request budget exceeded")
        await self._throttle(url, gap_s)
        try:
            response = await self._request(url, params=params, headers=headers, accept_bytes=accept_bytes)
        except httpx.TimeoutException as exc:
            self._log(source, url, "timeout")
            raise SourceUnavailable(f"{source} unavailable") from exc
        except httpx.ConnectError as exc:
            self._log(source, url, "connect_error")
            raise SourceUnavailable(f"{source} unavailable") from exc

        if response.status_code in _RETRY_STATUSES:
            delay = _retry_after_seconds(response)
            await self._sleep(delay)
            self.requests_used += 1
            if self.requests_used > self.max_requests:
                raise SourceBudgetExceeded("paper source request budget exceeded")
            await self._throttle(url, gap_s)
            try:
                response = await self._request(
                    url, params=params, headers=headers, accept_bytes=accept_bytes
                )
            except httpx.TimeoutException as exc:
                self._log(source, url, "timeout")
                raise SourceUnavailable(f"{source} unavailable") from exc
            except httpx.ConnectError as exc:
                self._log(source, url, "connect_error")
                raise SourceUnavailable(f"{source} unavailable") from exc
            if response.status_code in _RETRY_STATUSES:
                self._log(source, url, response.status_code)
                raise SourceRateLimited(f"{source} rate limited")

        if response.status_code == 404:
            self._log(source, url, 404)
            return response
        if 500 <= response.status_code <= 599:
            self._log(source, url, response.status_code)
            raise SourceUnavailable(f"{source} unavailable")
        self._log(source, url, response.status_code)
        return response

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _request(
        self,
        url: str,
        *,
        params: dict | None,
        headers: dict | None,
        accept_bytes: bool,
    ) -> httpx.Response:
        request_headers = dict(headers or {})
        request_headers["User-Agent"] = self.user_agent
        # accept_bytes keeps PDF bodies as bytes; callers read response.content either way.
        if accept_bytes:
            request_headers.setdefault("Accept", "application/pdf,*/*")
        return await self._client.get(url, params=params, headers=request_headers)

    async def _throttle(self, url: str, gap_s: float | None = None) -> None:
        host = (urlsplit(url).hostname or "").lower()
        if host not in _ARXIV_HOSTS:
            if gap_s:
                now = float(self._clock())
                last = self._last_host_at.get(host)
                if last is not None and gap_s - (now - last) > 0:
                    await self._sleep(gap_s - (now - last))
                    now = max(float(self._clock()), last + gap_s)
                self._last_host_at[host] = now
            return
        now = float(self._clock())
        if self._last_arxiv_at is not None:
            delay = _ARXIV_GAP_S - (now - self._last_arxiv_at)
            if delay > 0:
                await self._sleep(delay)
                now = max(float(self._clock()), self._last_arxiv_at + _ARXIV_GAP_S)
        self._last_arxiv_at = now

    def _log(self, source: str, url: str, status: object) -> None:
        # Path only: query strings can carry API keys.
        logger.info("source=%s status=%s path=%s", source, status, urlsplit(url).path or "/")


def _retry_after_seconds(response: httpx.Response) -> float:
    raw = response.headers.get("Retry-After", "")
    try:
        seconds = float(raw)
    except (TypeError, ValueError):
        seconds = 1.0
    if seconds < 0:
        seconds = 0.0
    return min(seconds, _RETRY_CAP_S)


async def _default_sleep(seconds: float) -> None:
    import asyncio

    await asyncio.sleep(seconds)
