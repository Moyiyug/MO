"""Collect paper candidates: repo citations, one citation-graph hop, then keywords.

No scoring and no hard rejection. Network stays inside the source registry.
"""

from __future__ import annotations

import logging

from mo_api.adapters.paper_sources.base import (
    SourceBudgetExceeded,
    SourceRateLimited,
    SourceUnavailable,
)
from mo_api.adapters.paper_sources.merge import merge_records, same_paper
from mo_api.models.paper import PaperCandidate, PaperIds, PaperRecord
from mo_api.services.mechanism.run import CallBudget
from mo_api.services.papers.queries import build_queries, fill_queries
from mo_api.services.papers.repo_citations import RepoCitation

logger = logging.getLogger(__name__)

_ORIGIN_RANK = {
    "repo_citation": 0,
    "user_paper": 0,
    "citation_graph": 1,
    "keyword_search": 2,
}
_GRAPH_SEEDS = 3
_COARSE_MIN = 3
_TITLE_SEARCH_LIMIT = 3
_KEYWORD_SEARCH_LIMIT = 10


async def resolve_citation(reg, repo_cache, cit: RepoCitation) -> PaperRecord | None:
    """Cache first. Ids hit every available source; a title-only seed searches."""
    if cit.ids is not None:
        cached = repo_cache.get_record(cit.ids.key)
        if cached is not None:
            return cached[0]
        found = await _invoke_all(reg, "get_by_ids", cit.ids)
        if not found:
            return None
        return merge_records(found)
    if not cit.title:
        return None
    probe = PaperRecord(ids=PaperIds(s2_id="title-probe"), title=cit.title)
    matched: list[PaperRecord] = []
    for source in list(reg.available()):
        try:
            rows = await source.search(cit.title, _TITLE_SEARCH_LIMIT)
        except SourceBudgetExceeded:
            raise
        except SourceRateLimited:
            reg.mark(source.name, "rate_limited")
            continue
        except SourceUnavailable:
            reg.mark(source.name, "unavailable")
            continue
        except Exception:
            logger.info("paper source failed name=%s", source.name)
            reg.mark(source.name, "unavailable")
            continue
        for record in rows or []:
            if same_paper(probe, record):
                matched.append(record)
                break
    if not matched:
        return None
    return merge_records(matched)


async def collect_candidates(
    reg,
    repo_cache,
    *,
    repo_url: str,
    citations: list[RepoCitation],
    query_ctx,
    settings,
    gateway=None,
    budget=None,
) -> tuple[list[PaperCandidate], list[str]]:
    """Return candidates and diagnostic codes. A request-budget stop keeps the partial list."""
    found: list[PaperCandidate] = []
    diagnostics: list[str] = []
    try:
        seeds = await _repo_layer(reg, repo_cache, repo_url, citations, found)
        await _graph_layer(reg, repo_cache, repo_url, seeds[:_GRAPH_SEEDS], settings, found)
        if _coarse_hits(found, query_ctx) < _COARSE_MIN:
            await _keyword_layer(reg, repo_cache, repo_url, query_ctx, settings, gateway, budget, found)
    except SourceBudgetExceeded:
        diagnostics.append("REQUEST_BUDGET_EXCEEDED")
    merged = _merge_candidates(found)
    for candidate in merged:
        repo_cache.upsert_record(candidate.record)
    return merged, diagnostics


async def _repo_layer(reg, repo_cache, repo_url: str, citations: list[RepoCitation], found: list[PaperCandidate]):
    """Only the repo's own paper (primary citation) is protected and seeds the citation graph.

    Other cited papers (datasets docs, backbones in the README) compete on relevance like any
    candidate: a citation in a docs page does not make a paper about this repo's topic. When no
    citation is marked primary, the first one (ranked README/primary first) stands in.
    """
    seeds: list[PaperCandidate] = []
    has_primary = any(item.primary for item in citations)
    resolved_any = False
    for citation in citations:
        record = await resolve_citation(reg, repo_cache, citation)
        if record is None:
            continue
        repo_cache.upsert_record(record)
        protected = citation.primary or (not has_primary and not resolved_any)
        resolved_any = True
        candidate = _candidate(
            record,
            "repo_citation",
            f"{citation.path}#L{citation.line}",
            repo_url,
            protected=protected,
            signals={"primary": bool(protected)},
        )
        found.append(candidate)
        if protected:
            seeds.append(candidate)
    return seeds


async def _graph_layer(reg, repo_cache, repo_url: str, seeds: list[PaperCandidate], settings, found: list[PaperCandidate]):
    limit = int(settings.paper_scout_citation_fanout)
    for seed in seeds:
        key = seed.record.ids.key
        references = await _invoke_all(reg, "references", seed.record.ids, limit)
        citations = await _invoke_all(reg, "citations", seed.record.ids, limit)
        for record in references:
            repo_cache.upsert_record(record)
            found.append(_candidate(record, "citation_graph", f"cites {key}", repo_url, protected=False))
        for record in citations:
            repo_cache.upsert_record(record)
            found.append(
                _candidate(record, "citation_graph", f"cited by {key}", repo_url, protected=False)
            )


async def _keyword_layer(reg, repo_cache, repo_url, query_ctx, settings, gateway, budget, found: list[PaperCandidate]):
    queries = list(build_queries(query_ctx))
    if gateway is not None:
        spent = budget if budget is not None else CallBudget(max_calls=int(settings.paper_scout_max_calls))
        for extra in await fill_queries(gateway, query_ctx, spent, settings=settings):
            if extra not in queries:
                queries.append(extra)
    for query in queries:
        rows = await _invoke_all(reg, "search", query, _KEYWORD_SEARCH_LIMIT)
        for record in rows:
            repo_cache.upsert_record(record)
            found.append(
                _candidate(record, "keyword_search", f"query: {query}", repo_url, protected=False)
            )


async def _invoke_all(reg, method: str, *args):
    collected = []
    for source in list(reg.available()):
        call = getattr(source, method)
        try:
            result = await call(*args)
        except SourceBudgetExceeded:
            raise
        except SourceRateLimited:
            reg.mark(source.name, "rate_limited")
            continue
        except SourceUnavailable:
            reg.mark(source.name, "unavailable")
            continue
        except Exception:
            logger.info("paper source failed name=%s", source.name)
            reg.mark(source.name, "unavailable")
            continue
        if not result:
            continue
        if isinstance(result, list):
            collected.extend(result)
        else:
            collected.append(result)
    return collected


def _candidate(record, origin, detail, repo_url, *, protected: bool, signals: dict | None = None) -> PaperCandidate:
    return PaperCandidate(
        signals=dict(signals or {}),
        record=record,
        origin=origin,
        origin_detail=detail,
        repo_url=repo_url,
        protected=protected,
    )


def _coarse_hits(candidates: list[PaperCandidate], query_ctx) -> int:
    from mo_api.services.papers.queries import anchor_terms

    anchors = anchor_terms(query_ctx)
    if not anchors:
        return 0
    count = 0
    for candidate in _merge_candidates(candidates):
        text = f"{candidate.record.title}\n{candidate.record.abstract}".casefold()
        if any(anchor in text for anchor in anchors):
            count += 1
    return count


def _merge_candidates(items: list[PaperCandidate]) -> list[PaperCandidate]:
    groups: list[list[PaperCandidate]] = []
    for item in items:
        placed = False
        for group in groups:
            if same_paper(group[0].record, item.record):
                group.append(item)
                placed = True
                break
        if not placed:
            groups.append([item])
    merged: list[PaperCandidate] = []
    for group in groups:
        best = min(group, key=lambda candidate: _ORIGIN_RANK.get(candidate.origin, 9))
        record = merge_records([candidate.record for candidate in group])
        merged.append(best.model_copy(update={"record": record}))
    return merged
