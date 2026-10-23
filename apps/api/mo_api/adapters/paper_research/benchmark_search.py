"""Benchmark-targeted web search for method-comparison tasks (2026-10-12).

General web research rarely returns pages that state a metric next to a method name, so
the comparison table stayed "未报告". This adapter asks Tavily for benchmark sources
(ann-benchmarks, papers-with-code, official benchmark pages, READMEs with numbers) with the
method names in the query and keeps only paragraphs that contain a number AND a method
name. Attribution/comparability rules downstream are unchanged.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Sequence

import httpx

from .base import WebSource

logger = logging.getLogger(__name__)
_TAVILY_URL = "https://api.tavily.com/search"
_MAX_EXCERPT = 1950


def method_names_from_repos(repo_urls: Sequence[str]) -> list[str]:
    names = []
    for url in repo_urls:
        tail = url.rstrip("/").split("/")[-1].removesuffix(".git")
        if tail and tail.lower() not in {n.lower() for n in names}:
            names.append(tail)
    return names[:4]


def benchmark_queries(names: Sequence[str]) -> list[str]:
    if len(names) < 2:
        return []
    pair = " vs ".join(names[:2])
    return [
        f"{pair} benchmark recall queries per second ann-benchmarks results",
        f"{pair} benchmark build time memory index size comparison",
        *[f"{name} benchmark results recall QPS official" for name in names[:2]],
    ][:4]


def method_number_excerpt(text: str, names: Sequence[str]) -> str:
    """Paragraphs (or table lines) that contain both a number and one of the method names."""
    lowered = [n.lower() for n in names]
    parts = [" ".join(p.split()) for p in re.split(r"\n\s*\n|\n", text or "")]
    keep: list[str] = []
    used = 0
    for part in parts:
        low = part.lower()
        if len(part) < 12 or not re.search(r"\d", part) or not any(n in low for n in lowered):
            continue
        if used + len(part) + 1 > _MAX_EXCERPT:
            continue
        keep.append(part)
        used += len(part) + 1
    return "\n".join(keep)


async def benchmark_sources(names: Sequence[str], *, max_results: int = 5) -> list[WebSource]:
    key = os.environ.get("TAVILY_API_KEY")
    from ...config import get_settings

    queries = benchmark_queries(names)[: get_settings().report_benchmark_search_max_queries]
    if not key or not queries:
        return []
    seen: set[str] = set()
    out: list[WebSource] = []
    from ...services.network_config import httpx_kwargs

    async with httpx.AsyncClient(**httpx_kwargs(timeout=40)) as client:
        for query in queries:
            try:
                response = await client.post(_TAVILY_URL, json={
                    "api_key": key, "query": query, "search_depth": "advanced",
                    "max_results": max_results, "include_raw_content": True,
                })
                response.raise_for_status()
                results = response.json().get("results") or []
            except Exception:  # noqa: BLE001 - benchmark search is best effort
                logger.warning("BENCHMARK_SEARCH_FAILED query=%s", query[:80])
                continue
            for item in results:
                url = str(item.get("url") or "")
                if not url or url in seen:
                    continue
                excerpt = method_number_excerpt(
                    f"{item.get('content') or ''}\n{item.get('raw_content') or ''}", names
                )
                if excerpt:
                    seen.add(url)
                    out.append(WebSource(url=url, summary=excerpt))
    return out[:8]
