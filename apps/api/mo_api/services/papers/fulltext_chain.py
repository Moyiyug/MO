"""Full-text fallback chain for one paper. Network goes through the shared SourceHttp.

Order: OpenAlex/S2 pdf_url / oa_url, arXiv PDF on each configured host, ar5iv HTML, then give up
(the caller falls back to the abstract). 403/404 never retry; 429/503 back off, at most two
retries per host. arXiv hosts share one 1-request-per-3-seconds limit inside SourceHttp.
"""

from __future__ import annotations

import asyncio
import base64
import logging
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

from mo_api.adapters.paper_sources.base import (
    SourceBudgetExceeded,
    SourceRateLimited,
    SourceUnavailable,
)
from mo_api.models.paper import PaperRecord

logger = logging.getLogger(__name__)

_BACKOFF_S = (2.0, 4.0)


def candidate_urls(record: PaperRecord, settings) -> list[tuple[str, str]]:
    """(kind, url) in fallback order. kind is 'pdf' or 'html'."""
    urls: list[tuple[str, str]] = []
    for url in (record.pdf_url, record.oa_url):
        if url:
            urls.append(("pdf", url))
    arxiv_id = record.ids.arxiv_id
    if arxiv_id:
        hosts = list(getattr(settings, "paper_scout_pdf_mirrors", None) or ["arxiv.org"])
        hosts += list(getattr(settings, "paper_scout_optional_mirrors", None) or [])
        for host in hosts:
            host = host.strip().strip("/")
            if host:
                urls.append(("pdf", f"https://{host}/pdf/{arxiv_id}"))
        for host in getattr(settings, "paper_scout_html_mirrors", None) or ["ar5iv.labs.arxiv.org"]:
            host = host.strip().strip("/")
            if host:
                urls.append(("html", f"https://{host}/html/{arxiv_id}"))
    seen: set[str] = set()
    unique = []
    for kind, url in urls:
        if url not in seen:
            seen.add(url)
            unique.append((kind, url))
    return unique


async def fetch_fulltext(
    http,
    record: PaperRecord,
    settings,
    *,
    sleep: Callable[[float], Awaitable[None]] | None = None,
    trace: list[str] | None = None,
) -> tuple[str, str] | None:
    """Return ('pdf', base64) or ('arxiv_html', html); None when every host failed."""
    pause = sleep or asyncio.sleep
    gap = float(getattr(settings, "paper_scout_fulltext_host_gap_s", 1.0))
    dead_hosts: set[str] = set()
    for kind, url in candidate_urls(record, settings):
        host = (urlsplit(url).hostname or "").lower()
        if host in dead_hosts:
            continue
        outcome = await _try_url(http, url, kind, gap, pause)
        if trace is not None:
            trace.append(f"{host}:{outcome[0]}")
        if outcome[0] == "ok":
            return outcome[1]
        if outcome[0] in {"rate_limited", "unavailable"}:
            dead_hosts.add(host)
    return None


async def _try_url(http, url: str, kind: str, gap: float, pause) -> tuple[str, tuple[str, str] | None]:
    attempts = 0
    while True:
        try:
            response = await http.get(url, source="fulltext", accept_bytes=(kind == "pdf"), gap_s=gap)
        except SourceBudgetExceeded:
            raise
        except SourceRateLimited:
            if attempts >= len(_BACKOFF_S):
                return "rate_limited", None
            await pause(_BACKOFF_S[attempts])
            attempts += 1
            continue
        except SourceUnavailable:
            return "unavailable", None
        except Exception:
            logger.info("paper fulltext fetch failed")
            return "error", None
        status = response.status_code
        if status in (403, 404, 410):
            return str(status), None
        if status == 429 or status == 503:
            if attempts >= len(_BACKOFF_S):
                return "rate_limited", None
            await pause(_BACKOFF_S[attempts])
            attempts += 1
            continue
        if status != 200:
            return str(status), None
        return _accept(response, url, kind)


def _accept(response, url: str, kind: str) -> tuple[str, tuple[str, str] | None]:
    headers = getattr(response, "headers", {}) or {}
    content_type = (headers.get("content-type", "") if hasattr(headers, "get") else "") or ""
    if kind == "html":
        text = response.text
        if "<article" in text or "ltx_document" in text:
            return "ok", ("arxiv_html", text)
        return "not_fulltext", None
    content = getattr(response, "content", b"") or b""
    path = url.split("?", 1)[0].lower()
    if not content or ("pdf" not in content_type.lower() and not path.endswith(".pdf") and content[:4] != b"%PDF"):
        return "not_pdf", None
    return "ok", ("pdf", base64.b64encode(content).decode("ascii"))
