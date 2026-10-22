"""Discover-sources dialog (PLAN §4): goal -> candidate repos + papers, user picks, batch add.

* Repos reuse ``discover_candidates`` (GitHub search + ``discovery.brief``/``discovery.rerank``).
* Papers: a thin goal-based wrapper over the scout parts — one ``discovery.paper_queries`` call
  (English academic queries), the registry's sources searched concurrently, ``merge_records``,
  scored by relevance / citations / recency, then one ``discovery.paper_rerank`` call for a
  Chinese one-line reason and a relevance cut.
* Read-only metadata: no ledger writes, no downloads, no approval card (Q12 A). Results live in
  ``notebook_discovery_runs`` and never enter the chat prefix. In-chat entry is a frontend-only
  button (Q13 B). Unanalyzed GitHub repos are read online (Q14 A).
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlmodel import Session, select

from ..storage.agent_tables import NotebookDiscoveryRunTable

logger = logging.getLogger(__name__)

PAPER_QUERY_PROMPT = (
    "你帮用户为学习目标找学术论文。根据目标和笔记本已有来源，写 3-4 条英文学术检索词"
    "（每条 2-8 个词，覆盖：原始方法论文、综述/基准、关键改进），不要加引号或年份。"
    "只输出 JSON：{\"queries\":[\"...\"]}"
)
PAPER_RERANK_PROMPT = (
    "下面是为学习目标检索到的候选论文。逐篇判断和目标的相关度（0-1），并写一句不超过 40 字的中文理由，"
    "说明它对这个目标有什么用（例如：提出了该方法 / 系统对比了… / 是…的基准）。不相关就给低分。"
    "role 取 original|survey|benchmark|improvement|related。"
    "只输出 JSON：{\"items\":[{\"id\":1,\"score\":0.9,\"role\":\"original\",\"reason\":\"...\"}]}"
)
_STOP = {"the", "a", "an", "of", "for", "and", "in", "on", "with", "to", "via", "using", "is", "how", "why"}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _json(raw: Any) -> dict[str, Any]:
    text = raw if isinstance(raw, str) else getattr(raw, "text", "") or ""
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        return {}
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _terms(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9][a-z0-9\-]+", (text or "").lower()) if w not in _STOP and len(w) > 2}


def score_record(record, terms: set[str], this_year: int) -> float:
    words = _terms(f"{record.title} {record.title} {record.abstract[:1200]}")
    rel = len(words & terms) / max(4, len(terms))
    cites = math.log10(1 + (record.cited_by_count or 0)) / 5
    age = this_year - (record.year or this_year - 10)
    recency = 0.1 if age <= 3 else 0.05 if age <= 8 else 0.0
    return round(min(1.0, rel) * 0.7 + min(cites, 1.0) * 0.25 + recency, 4)


def paper_key(record) -> str:
    ids = record.ids
    if ids.arxiv_id:
        return f"arxiv:{ids.arxiv_id}"
    if ids.doi:
        return f"doi:{ids.doi}"
    return f"openalex:{ids.openalex_id}" if ids.openalex_id else f"s2:{ids.s2_id}"


async def discover_papers(goal: str, context_terms: list[str], *, gateway, registry=None, limit: int = 8,
                          stats: dict | None = None) -> tuple[list[dict[str, Any]], str | None]:
    from ..adapters.paper_sources.merge import merge_records, same_paper
    from ..models.paper import paper_url

    stats = stats if stats is not None else {}
    note = None
    queries: list[str] = []
    try:
        raw = await gateway.complete_recipe("discovery.paper_queries", [
            {"role": "system", "content": PAPER_QUERY_PROMPT},
            {"role": "user", "content": json.dumps({"goal": goal, "notebook": context_terms[:8]}, ensure_ascii=False)},
        ])
        stats["calls"] = stats.get("calls", 0) + 1
        queries = [str(q).strip()[:120] for q in (_json(raw).get("queries") or []) if str(q).strip()][:4]
    except Exception as exc:  # noqa: BLE001
        logger.info("discover paper queries failed: %s", type(exc).__name__)
    if not queries:
        queries = [" ".join(sorted(_terms(goal)))[:120] or goal[:120]]
    stats["paper_queries"] = queries
    own_registry = registry is None
    if registry is None:
        registry = await _registry()
    sources = registry.available()
    if not sources:
        if own_registry:
            await _close(registry)
        return [], "论文库暂时不可用，请稍后再试。"

    async def one(source, query):
        try:
            return await source.search(query, limit=10)
        except Exception as exc:  # noqa: BLE001 - one source failing is fine
            registry.mark(source.name, "unavailable" if "RateLimited" not in type(exc).__name__ else "rate_limited")
            return []

    results = await asyncio.gather(*(one(s, q) for s in sources for q in queries))
    found = [r for batch in results for r in batch if r.title and not r.is_retracted]
    groups: list[list] = []
    for rec in found:
        for group in groups:
            if same_paper(group[0], rec):
                group.append(rec)
                break
        else:
            groups.append([rec])
    merged = [merge_records(g) if len(g) > 1 else g[0] for g in groups]
    terms = _terms(goal + " " + " ".join(queries))
    year = _utcnow().year
    ranked = sorted(merged, key=lambda r: -score_record(r, terms, year))[: max(limit + 6, 12)]
    failed = [n for n, st in registry.status.items() if st in {"unavailable", "rate_limited"}]
    if failed:
        note = "部分论文库暂时不可用：" + "、".join(failed)
    picks: dict[int, dict[str, Any]] = {}
    if ranked:
        rows = [{"id": i + 1, "title": r.title, "year": r.year, "venue": r.venue, "cited": r.cited_by_count,
                 "abstract": (r.abstract or "")[:300]} for i, r in enumerate(ranked)]
        try:
            raw = await gateway.complete_recipe("discovery.paper_rerank", [
                {"role": "system", "content": PAPER_RERANK_PROMPT},
                {"role": "user", "content": json.dumps({"goal": goal, "papers": rows}, ensure_ascii=False)},
            ])
            stats["calls"] = stats.get("calls", 0) + 1
            for item in _json(raw).get("items") or []:
                try:
                    picks[int(item.get("id"))] = item
                except (TypeError, ValueError):
                    continue
        except Exception as exc:  # noqa: BLE001
            logger.info("discover paper rerank failed: %s", type(exc).__name__)
    out = []
    for i, rec in enumerate(ranked):
        judged = picks.get(i + 1)
        rel = float(judged.get("score", 0)) if judged else score_record(rec, terms, year)
        if judged and rel < 0.35:
            continue
        out.append({
            "kind": "paper", "key": paper_key(rec), "title": rec.title, "authors": rec.authors[:4], "year": rec.year,
            "venue": rec.venue, "cited_by": rec.cited_by_count, "url": paper_url(rec.ids),
            "add_ref": f"arxiv:{rec.ids.arxiv_id}" if rec.ids.arxiv_id else (rec.pdf_url or rec.oa_url or (f"https://doi.org/{rec.ids.doi}" if rec.ids.doi else paper_url(rec.ids))),
            "fulltext": bool(rec.ids.arxiv_id or rec.pdf_url or rec.is_oa),
            "role": str((judged or {}).get("role") or ""), "reason": str((judged or {}).get("reason") or "")[:80],
            "score": round(rel, 3),
        })
    out.sort(key=lambda x: -x["score"])
    if own_registry:
        await _close(registry)
    return out[:limit], note


async def _registry():
    import mo_api.services.papers.run  # noqa: F401 - registers the built-in sources
    from ..adapters.paper_sources.http import SourceHttp
    from ..adapters.paper_sources.registry import SourceRegistry
    from ..config import get_settings

    settings = get_settings()
    http = SourceHttp(timeout_s=float(settings.paper_scout_http_timeout_s), max_requests=40,
                      contact_email=str(getattr(settings, "paper_scout_contact_email", "") or ""))
    registry = SourceRegistry.from_settings(settings, http)
    registry._mo_http = http
    await registry.probe_all(float(settings.paper_scout_probe_timeout_s))
    return registry


async def _close(registry) -> None:
    http = getattr(registry, "_mo_http", None)
    if http is not None:
        try:
            await http.aclose()
        except Exception:  # noqa: BLE001
            pass


async def discover_repos(goal: str, existing: list[str], *, gateway, adapter=None, limit: int = 6) -> tuple[list[dict[str, Any]], str | None]:
    from ..adapters.repo_discovery import get_repo_discovery_adapter
    from ..workflows.nodes.repo_discovery import discover_candidates

    candidates, note = await discover_candidates(goal, [], adapter=adapter or get_repo_discovery_adapter(), gateway=gateway)
    out = [{
        "kind": "repo", "key": c.repo_url.lower().rstrip("/"), "title": c.repo_name, "url": c.repo_url,
        "add_ref": c.repo_url, "stars": c.stars, "language": c.language, "description": (c.description or "")[:200],
        "reason": c.relevance_reason[:80], "score": c.relevance_score,
    } for c in candidates if c.discovered_by != "user"]
    return out[:limit], note


class DiscoverService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def start(self, notebook_id: str, goal: str, kinds: list[str]) -> NotebookDiscoveryRunTable:
        from .notebook_service import NotebookService

        NotebookService(self.session)._conversation(notebook_id)
        row = NotebookDiscoveryRunTable(id=uuid.uuid4().hex, conversation_id=notebook_id, goal=goal.strip()[:300],
                                        status="running", result={"kinds": kinds, "stage": "queries", "repos": [], "papers": []})
        self.session.add(row)
        self.session.commit()
        self.session.refresh(row)
        return row

    def get(self, notebook_id: str, run_id: str | None = None) -> NotebookDiscoveryRunTable | None:
        q = select(NotebookDiscoveryRunTable).where(NotebookDiscoveryRunTable.conversation_id == notebook_id)
        if run_id:
            q = q.where(NotebookDiscoveryRunTable.id == run_id)
        return self.session.exec(q.order_by(NotebookDiscoveryRunTable.created_at.desc())).first()

    def _save(self, run_id: str, **changes) -> None:
        row = self.session.get(NotebookDiscoveryRunTable, run_id)
        if row is None:
            return
        result = dict(row.result or {})
        status = changes.pop("status", None)
        result.update(changes)
        row.result = result
        if status:
            row.status = status
        row.updated_at = _utcnow()
        self.session.add(row)
        self.session.commit()

    async def run(self, run_id: str, *, gateway, repo_adapter=None, registry=None) -> None:
        from .notebook_service import NotebookService

        row = self.session.get(NotebookDiscoveryRunTable, run_id)
        if row is None:
            return
        started = time.monotonic()
        kinds = (row.result or {}).get("kinds") or ["repo", "paper"]
        svc = NotebookService(self.session)
        sources = [s for s in svc.list_sources(row.conversation_id)]
        have_repo = {(s.url or "").lower().rstrip("/") for s in sources if s.kind == "repo"}
        have_paper = {(s.paper or {}).get("paper_key") for s in sources if s.kind == "paper"}
        context = [s.title for s in sources][:8]
        notes: list[str] = []
        stats: dict[str, Any] = {}

        async def repos():
            if "repo" not in kinds:
                return
            try:
                items, note = await discover_repos(row.goal, list(have_repo), gateway=gateway, adapter=repo_adapter)
            except Exception as exc:  # noqa: BLE001
                logger.warning("discover repos failed: %s", type(exc).__name__)
                items, note = [], "仓库搜索暂时不可用。"
            for it in items:
                it["in_notebook"] = it["key"] in have_repo
            if note:
                notes.append(note)
            self._save(run_id, repos=items, repos_ms=int((time.monotonic() - started) * 1000))

        async def papers():
            if "paper" not in kinds:
                return
            try:
                items, note = await discover_papers(row.goal, context, gateway=gateway, registry=registry, stats=stats)
            except Exception as exc:  # noqa: BLE001
                logger.warning("discover papers failed: %s", type(exc).__name__)
                items, note = [], "论文搜索暂时不可用。"
            for it in items:
                it["in_notebook"] = it["key"] in have_paper
            if note:
                notes.append(note)
            self._save(run_id, papers=items, papers_ms=int((time.monotonic() - started) * 1000))

        self._save(run_id, stage="searching")
        await asyncio.gather(repos(), papers())
        self._save(run_id, status="done", stage="done", notes=notes, stats=stats, elapsed_ms=int((time.monotonic() - started) * 1000))


def public(row: NotebookDiscoveryRunTable | None, session: Session | None = None) -> dict[str, Any] | None:
    if row is None:
        return None
    out = {"id": row.id, "goal": row.goal, "status": row.status, "created_at": row.created_at.isoformat(), **(row.result or {})}
    if session is not None:
        # "已在笔记本" must reflect the sources as they are now, not when the run finished
        # (a batch add, delete or re-add happens after the run).
        from .notebook_service import NotebookService

        sources = NotebookService(session).list_sources(row.conversation_id)
        have_repo = {(s.url or "").lower().rstrip("/") for s in sources if s.kind == "repo"}
        have_paper = {(s.paper or {}).get("paper_key") for s in sources if s.kind == "paper"}
        for key, have in (("repos", have_repo), ("papers", have_paper)):
            if isinstance(out.get(key), list):
                out[key] = [{**it, "in_notebook": it.get("key") in have} for it in out[key] if isinstance(it, dict)]
    return out


_BACKGROUND: set[asyncio.Task] = set()


def launch(run_id: str) -> None:
    async def _job() -> None:
        from ..adapters.model_gateway.gateway import get_model_gateway
        from ..storage.db import get_engine

        with Session(get_engine(), expire_on_commit=False) as session:
            svc = DiscoverService(session)
            try:
                await svc.run(run_id, gateway=get_model_gateway())
            except Exception as exc:  # noqa: BLE001
                logger.warning("discover run failed: %s", type(exc).__name__)
                svc._save(run_id, status="failed", stage="failed", notes=["发现失败，请稍后重试。"])

    task = asyncio.get_running_loop().create_task(_job())
    _BACKGROUND.add(task)
    task.add_done_callback(_BACKGROUND.discard)
