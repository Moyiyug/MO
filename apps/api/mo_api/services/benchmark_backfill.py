"""Optional benchmark backfill for the slot report flow (2026-10-12).

DEFAULT OFF (``REPORT_SLOT_BENCHMARK_BACKFILL=false``): MO's users are often in
mainland China where sites such as ann-benchmarks.com may be unreachable. When
enabled, each configured URL is fetched once with a short timeout; any network
or parse failure is skipped silently and never blocks or delays the report
beyond the timeout. Results are shown as clearly labeled external notes (with
their URL) and never enter the evidence ledger or the comparison table.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable, Sequence

logger = logging.getLogger(__name__)

Fetch = Callable[[str, float], Awaitable[str]]
_ROW_RE = re.compile(
    r"(?P<name>[A-Za-z][\w.\-]*(?:\([^)]{0,40}\))?)\s+(?P<recall>0?\.\d+|1\.0+)\s+(?P<qps>\d+(?:\.\d+)?)"
)


async def _http_fetch(url: str, timeout_s: float) -> str:
    import httpx

    from .network_config import httpx_kwargs

    async with httpx.AsyncClient(**httpx_kwargs(timeout=timeout_s, follow_redirects=True)) as client:
        response = await client.get(url)
        response.raise_for_status()
        return response.text[:500_000]


def parse_rows(text: str, methods: Sequence[str]) -> list[dict[str, str]]:
    """"name(params) recall qps" rows whose name mentions one of ``methods``."""
    wanted = {m.lower(): m for m in methods if m}
    out: list[dict[str, str]] = []
    for match in _ROW_RE.finditer(text or ""):
        name = match.group("name")
        hit = next((orig for low, orig in wanted.items() if low in name.lower()), None)
        if hit is None:
            continue
        out.append({"method": hit, "setting": name, "recall": match.group("recall"), "qps": match.group("qps")})
    return out


async def fetch_notes(
    methods: Sequence[str],
    *,
    urls: Sequence[str],
    timeout_s: float = 3.0,
    fetch: Fetch | None = None,
    max_rows_per_method: int = 2,
) -> list[dict[str, str]]:
    fetch = fetch or _http_fetch
    notes: list[dict[str, str]] = []
    for url in list(urls)[:3]:
        try:
            text = await asyncio.wait_for(fetch(url, timeout_s), timeout=timeout_s + 0.5)
        except Exception as exc:  # noqa: BLE001 - offline / blocked / slow: skip silently
            logger.info("BENCHMARK_BACKFILL_SKIPPED url=%s reason=%s", url, type(exc).__name__)
            continue
        counts: dict[str, int] = {}
        for row in parse_rows(text, methods):
            if counts.get(row["method"], 0) >= max_rows_per_method:
                continue
            counts[row["method"]] = counts.get(row["method"], 0) + 1
            notes.append({**row, "source_url": url})
    return notes
