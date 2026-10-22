"""Run paper scout for one task. Failures stay inside the result and do not raise."""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone

from sqlmodel import Session, select

from mo_api.adapters.paper_sources.http import SourceHttp
from mo_api.adapters.paper_sources.registry import SourceRegistry

# The research node imports this module and nothing under adapters.paper_sources.
# Each source module registers itself on import, so the imports have to live here.
import mo_api.adapters.paper_sources.arxiv  # noqa: F401
import mo_api.adapters.paper_sources.crossref  # noqa: F401
import mo_api.adapters.paper_sources.openalex  # noqa: F401
import mo_api.adapters.paper_sources.semantic_scholar  # noqa: F401
from mo_api.models.mechanism import TokenUsage
from mo_api.models.paper import (
    CARD_VERSION,
    SCHEMA_VERSION,
    PaperCandidate,
    PaperRecord,
    NO_GOOD_PAPERS,
    PaperScoutResult,
)
from mo_api.services.mechanism.run import CallBudget
from mo_api.services.mechanism.source import RepoSource, load_source
from mo_api.services.papers.card_llm import CardDraft, extract_card
from mo_api.services.papers.collect import collect_candidates
from mo_api.services.papers.evidence import record_paper_evidence
from mo_api.services.papers.fulltext import load_paper_text, select_excerpts
from mo_api.services.papers.quality import score_candidates
from mo_api.services.papers.queries import QueryContext, anchor_terms, domain_terms, method_name
from mo_api.services.papers.repo_citations import extract_repo_citations
from mo_api.services.papers.select import enough_papers, select_papers
from mo_api.services.papers.validate import build_card
from mo_api.storage.paper_repository import PaperRepository
from mo_api.storage.tables import PaperScoutResultTable

logger = logging.getLogger(__name__)

_AUTO_EMBED = object()


async def run_paper_scout(
    *,
    task_id: str,
    plan_version: int | None,
    repo_urls: list[str],
    goal: str,
    gateway,
    evidence_service,
    settings=None,
    http_transport=None,
    embed=_AUTO_EMBED,
    this_year: int | None = None,
) -> PaperScoutResult:
    """Collect, score, and card the papers for this task. A miss becomes a status, not an exception."""
    if settings is None:
        from mo_api.config import get_settings

        settings = get_settings()
    if not getattr(settings, "paper_scout", False):
        return _result(status="skipped", skip_reason="未开启论文调研")
    try:
        fingerprint = _fingerprint(repo_urls, goal, settings)
        cached = _cached_result(task_id, plan_version, fingerprint)
        if cached is not None:
            return cached
    except Exception:
        logger.exception("paper scout failed")
        return _result(status="failed", skip_reason="论文调研内部错误")

    http = SourceHttp(
        timeout_s=float(settings.paper_scout_http_timeout_s),
        max_requests=int(settings.paper_scout_max_requests),
        contact_email=str(getattr(settings, "paper_scout_contact_email", "") or ""),
        transport=http_transport,
    )
    try:
        registry = SourceRegistry.from_settings(settings, http)
        await registry.probe_all(float(settings.paper_scout_probe_timeout_s))
        source_status = {str(name): str(status) for name, status in registry.status.items()}
        if not registry.available():
            result = _result(
                status="skipped",
                skip_reason="论文来源暂不可用",
                source_status=source_status,
            )
            _save(task_id, plan_version, fingerprint, result)
            return result

        year = this_year if this_year is not None else datetime.now(timezone.utc).year
        budget = CallBudget(max_calls=int(settings.paper_scout_max_calls))
        embed_fn = _resolve_embed(embed)
        urls = [url for url in repo_urls if url][: int(settings.paper_scout_max_repos)]
        step_terms = _step_terms(task_id, plan_version)
        repository = PaperRepository(_engine())
        scored_by_repo: dict[str, list[PaperCandidate]] = {}
        records: dict[str, PaperRecord] = {}
        candidate_count = 0
        for index, url in enumerate(urls):
            source = load_source(task_id, plan_version, url)
            if source is None:
                continue
            readme, title = _readme(source)
            ctx = QueryContext(
                repo_url=url,
                repo_name=_repo_name(url),
                readme_title=title,
                goal=goal,
                step_terms=list(step_terms),
                other_repo_name=_other_name(urls, index),
                org=_repo_org(url),
            )
            citations = extract_repo_citations(source)
            found, diagnostics = await collect_candidates(
                registry,
                repository,
                repo_url=url,
                citations=citations,
                query_ctx=ctx,
                settings=settings,
                gateway=gateway,
                budget=budget,
            )
            if diagnostics:
                logger.info("paper scout collect diagnostics=%s", ",".join(diagnostics))
            candidate_count += len(found)
            names = [_repo_name(item) for item in urls]
            scored = score_candidates(
                found,
                anchor_terms(ctx),
                [method_name(ctx), *[name for name in names if name]],
                embed=embed_fn,
                repo_text=readme,
                this_year=year,
                min_score=float(settings.paper_scout_min_score),
                embed_keep_ratio=float(getattr(settings, "paper_scout_embed_keep_ratio", 0.6)),
                repo_year=ctx.repo_created_year,
                domain_terms=domain_terms(ctx),
            )
            for candidate in scored:
                records.setdefault(candidate.record.ids.key, candidate.record)
            scored_by_repo[url] = scored
        source_status = {str(name): str(status) for name, status in registry.status.items()}
        picks, preview = select_papers(
            scored_by_repo,
            per_repo=int(settings.paper_scout_max_papers_per_repo),
            total=min(int(settings.paper_scout_max_papers_total), int(settings.paper_scout_read_top_n)),
            this_year=year,
        )
        cards, cached_cards = await _cards(
            picks,
            records,
            registry,
            repository,
            gateway,
            budget,
            settings,
        )
        logger.info("paper cards: %s", [(c.paper_key, c.status, c.fulltext_kind) for c in cards])
        logger.info(
            "papers rejected: %s",
            [(str(row.get("title"))[:40], row.get("reason_code")) for row in preview],
        )
        ok_sources = sum(1 for status in source_status.values() if status == "ok")
        logger.info(
            "papers: sources ok=%s/%s, candidates=%s, picked=%s, cards=%s (cached %s)",
            ok_sources,
            len(source_status),
            candidate_count,
            len(picks),
            len(cards),
            cached_cards,
        )
        if not enough_papers(cards, min_good=int(getattr(settings, "paper_scout_min_good_papers", 2))) and not _has_own_paper(
            picks, cards
        ):
            result = _result(
                status="skipped",
                skip_reason=NO_GOOD_PAPERS,
                source_status=source_status,
                picks=picks,
                cards=[],
                preview=preview,
                calls=budget.used,
            )
            _save(task_id, plan_version, fingerprint, result)
            return result
        status, skip_reason = _outcome(cards, source_status)
        result = _result(
            status=status,
            skip_reason=skip_reason,
            source_status=source_status,
            picks=picks,
            cards=cards,
            preview=preview,
            calls=budget.used,
            links=_mechanism_links(task_id, plan_version, picks, cards),
        )
        result = record_paper_evidence(evidence_service, task_id, result)
        _save(task_id, plan_version, fingerprint, result)
        return result
    except Exception:
        logger.exception("paper scout failed")
        return _result(status="failed", skip_reason="论文调研内部错误")
    finally:
        await http.aclose()


def _result(
    *,
    status: str,
    skip_reason: str | None = None,
    source_status: dict | None = None,
    picks=None,
    cards=None,
    preview=None,
    calls: int = 0,
    links=None,
) -> PaperScoutResult:
    return PaperScoutResult(
        picks=list(picks or []),
        cards=list(cards or []),
        step_links=list(links or []),
        rejected_preview=list(preview or []),
        source_status=dict(source_status or {}),
        status=status,  # type: ignore[arg-type]
        skip_reason=skip_reason,
        calls_used=calls,
    )


def _outcome(cards, source_status: dict) -> tuple[str, str | None]:
    if not cards:
        return "partial", "没有找到达标的论文"
    sources_ok = bool(source_status) and all(status == "ok" for status in source_status.values())
    if sources_ok and all(card.status != "template" for card in cards):
        return "ok", None
    return "partial", None


async def _cards(picks, records, registry, repository, gateway, budget: CallBudget, settings):
    cards = []
    cached_cards = 0
    seen: set[str] = set()
    limit = int(settings.paper_scout_max_papers_total)
    by_key: dict[str, list] = {}
    for pick in picks:
        by_key.setdefault(pick.paper_key, []).append(pick)
    for pick in picks:
        if pick.paper_key in seen:
            continue
        if len(seen) >= limit:
            break
        seen.add(pick.paper_key)
        record = records.get(pick.paper_key)
        if record is None:
            continue
        text = await load_paper_text(registry, repository, record, settings)
        excerpts = select_excerpts(text, int(settings.paper_scout_card_input_chars))
        card_fingerprint = hashlib.sha256(excerpts.encode("utf-8")).hexdigest()[:16]
        cached = repository.get_card(pick.paper_key, CARD_VERSION, card_fingerprint)
        if cached is not None:
            cards.append(cached)
            cached_cards += 1
            continue
        group = by_key.get(pick.paper_key) or [pick]
        repo_names = list(dict.fromkeys(_repo_name(item.repo_url) for item in group))
        if budget.take():
            draft = await extract_card(gateway, record, pick.role, repo_names, excerpts)
            budget.add(draft.usage)
        else:
            draft = CardDraft(raw={}, finish_reason=None, usage=TokenUsage(), error="MODEL_ERROR")
        card = build_card(draft, record, text, pick.paper_key)
        if card.status != "template" and _support_enabled():
            from .support import check_card_support

            async def _complete_json(recipe, messages):
                reply = await gateway.complete_recipe(recipe, messages)
                return reply if isinstance(reply, str) else getattr(reply, "text", "") or ""

            card, support = await check_card_support(_complete_json, card)
            if support.get("flagged"):
                logger.info("paper card support flagged %d fields key=%s", len(support["flagged"]), pick.paper_key)
        repository.save_card(card, card_fingerprint)
        cards.append(card)
    return cards, cached_cards


def _support_enabled() -> bool:
    import os

    return os.environ.get("MO_FAITH_CHECK", "1") != "0"


def _fingerprint(repo_urls: list[str], goal: str, settings) -> str:
    fields = getattr(type(settings), "model_fields", None) or {}
    names = sorted(name for name in fields if name.startswith("paper_scout"))
    blob = "|".join(f"{name}={getattr(settings, name)!r}" for name in names)
    raw = f"{'|'.join(sorted(url for url in repo_urls if url))}|{goal}|{blob}|{SCHEMA_VERSION}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _cached_result(task_id: str, plan_version: int | None, fingerprint: str) -> PaperScoutResult | None:
    with Session(_engine()) as session:
        statement = select(PaperScoutResultTable).where(
            PaperScoutResultTable.task_id == task_id,
            PaperScoutResultTable.fingerprint == fingerprint,
        )
        if plan_version is None:
            statement = statement.where(PaperScoutResultTable.plan_version.is_(None))
        else:
            statement = statement.where(PaperScoutResultTable.plan_version == plan_version)
        row = session.exec(statement.order_by(PaperScoutResultTable.created_at.desc())).first()
        if row is None:
            return None
        return PaperScoutResult.model_validate_json(row.result_json)


def _save(task_id: str, plan_version: int | None, fingerprint: str, result: PaperScoutResult) -> None:
    PaperRepository(_engine()).save_result(task_id, plan_version, fingerprint, result)


def _engine():
    from mo_api.storage.db import get_engine

    return get_engine()


def _resolve_embed(embed):
    if embed is not _AUTO_EMBED:
        return embed
    try:
        from mo_api.adapters.embeddings.paper_embedder import load_paper_embedder
        from mo_api.config import get_settings

        embedder = load_paper_embedder(str(get_settings().runtime_dir))
        if embedder is not None:
            return embedder.embed_documents
    except Exception:
        logger.info("paper scout embedder unavailable")
    return None


def _mechanism_links(task_id: str, plan_version: int | None, picks, cards):
    try:
        from mo_api.services.papers.mechanism_links import link_steps
        from mo_api.storage.mechanism_repository import MechanismRepository

        with Session(_engine()) as session:
            repos = MechanismRepository(session).list_for_task(task_id, plan_version)
    except Exception:
        logger.info("paper scout step links unavailable")
        return []
    return link_steps(repos, picks, cards)


def _step_terms(task_id: str, plan_version: int | None) -> list[str]:
    try:
        from mo_api.storage.mechanism_repository import MechanismRepository

        with Session(_engine()) as session:
            rows = MechanismRepository(session).list_for_task(task_id, plan_version)
    except Exception:
        logger.info("paper scout mechanism terms unavailable")
        return []
    terms: list[str] = []
    for repo in rows:
        for path in repo.paths:
            for step in path.steps:
                if step.title:
                    terms.append(step.title)
                terms.extend(item for item in step.params if item)
                for loc in step.locations:
                    if loc.symbol:
                        terms.append(loc.symbol)
        for card in repo.params:
            if card.name:
                terms.append(card.name)
    return terms


def _readme(source: RepoSource) -> tuple[str, str | None]:
    text = ""
    for path, body in source.files.items():
        name = path.replace("\\", "/").rsplit("/", 1)[-1].lower()
        if name.startswith("readme"):
            text = body or ""
            break
    title = None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            title = stripped.lstrip("#").strip() or None
            break
    return text, title


def _repo_name(url: str) -> str:
    tail = (url or "").rstrip("/").rsplit("/", 1)[-1]
    if tail.endswith(".git"):
        tail = tail[:-4]
    return tail or url


def _has_own_paper(picks, cards) -> bool:
    """A verified card for a repo-cited original paper is a good reference on its own."""
    own = {pick.paper_key for pick in picks if pick.role == "original" and pick.origin == "repo_citation"}
    return any(card.paper_key in own and card.status != "template" for card in cards)


def _repo_org(url: str) -> str:
    parts = [p for p in (url or "").rstrip("/").split("/") if p]
    return parts[-2] if len(parts) >= 2 and "github.com" in (url or "") else ""


def _other_name(urls: list[str], index: int) -> str | None:
    for other, url in enumerate(urls):
        if other != index:
            return _repo_name(url)
    return None
