"""PaperQA deep read for a notebook gap question ('补论文证据').

The paper scout picks and cards papers from ~9k chars of excerpts per paper, not
driven by the user's gap question. When the agent asks a concrete gap question,
read the top full-text papers with PaperQA for that question and add one cited
evidence row per retrieved passage (Chinese summary + verbatim quote + page or
section locator), deduplicated against the ledger.
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import SimpleNamespace

from mo_api.models.enums import EvidenceStrength, MaterialType, SourceType
from mo_api.models.evidence import EvidenceItem

logger = logging.getLogger("mo_api.papers.deep_read")

_READ_ROLES = ("original", "survey", "benchmark", "related")  # never an application paper
_FULLTEXT = {"pdf", "arxiv_html"}


@dataclass
class DeepReadResult:
    status: str  # ok | skipped | failed
    reason: str = ""
    papers: list[str] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)
    answer: str = ""
    warnings: list[str] = field(default_factory=list)


def _readable(card) -> bool:
    # an arXiv paper is readable even when the scout card only got its abstract:
    # materialize fetches the PDF (YOLO26's card was abstract_only, its PDF has the results table)
    return card.fulltext_kind in _FULLTEXT or str(card.paper_key or "").startswith("arxiv:")


def pick_fulltext_papers(cards, picks, top_n: int = 2, roles=_READ_ROLES) -> list[tuple[object, object]]:
    """Top full-text cards in pick order, original/survey/benchmark/related first, no applications."""
    by_key = {}
    for pick in picks or []:
        by_key.setdefault(pick.paper_key, pick)
    ranked = []
    for index, card in enumerate(cards or []):
        pick = by_key.get(card.paper_key)
        role = getattr(pick, "role", "related")
        if not _readable(card) or role not in roles or not card.url:
            continue
        ranked.append((tuple(roles).index(role), index, card, pick))
    ranked.sort(key=lambda item: (item[0], item[1]))
    return [(card, pick) for _r, _i, card, pick in ranked[:top_n]]


def _question(gap_query: str) -> str:
    return (
        f"{gap_query.strip()}\n"
        "只依据论文摘录回答；涉及实验结果时给出数据集、指标、对比对象和具体数值及实验条件。"
    )


async def deep_read_gap(
    *,
    task_id: str,
    gap_query: str,
    cards,
    picks,
    evidence_service,
    settings,
    adapter=None,
    materialize=None,
    roles=_READ_ROLES,
    top_n: int | None = None,
    skip_urls=(),
    task_paper_urls=(),
) -> DeepReadResult:
    from mo_api.services.papers.materialize import MaterializeFailure, materialize_papers

    if not (gap_query or "").strip():
        return DeepReadResult(status="skipped", reason="没有具体的补证据问题")
    n = top_n if top_n is not None else int(getattr(settings, "paperqa_gap_top_n", 2))
    materialize = materialize or materialize_papers
    cache = str(settings.paper_index_dir)
    chosen: list[tuple[object, object]] = []
    papers: list = []
    # 1) the papers the user attached to the task: always full text, and the most relevant
    #    (the scout found HNSW's TPAMI version as abstract-only while the task had its arXiv PDF)
    task_urls = [u for u in dict.fromkeys(task_paper_urls or ()) if u][:n]
    if task_urls:
        got, failures = await materialize(task_urls, cache_dir=cache)
        for failure in failures or []:
            if isinstance(failure, MaterializeFailure):
                logger.info("deep read: %s %s", failure.code, failure.source_url)
        by_title = {
            _title_key(card.title): (card, pick)
            for card, pick in pick_fulltext_papers(cards, picks, 50, _READ_ROLES + ("application",))
        }
        by_title.update({
            _title_key(card.title): (card, next((p for p in picks or [] if p.paper_key == card.paper_key), None))
            for card in cards or [] if _title_key(card.title) not in by_title
        })
        for paper in got:
            match = by_title.get(_title_key(paper.title)) if paper.title else None
            scout_pick = match[1] if match else None
            pick = scout_pick if scout_pick is not None and getattr(scout_pick, "role", "") != "application" else SimpleNamespace(role="related", repo_url=None)
            card = SimpleNamespace(
                paper_key=f"task:{paper.source_url}", url=paper.source_url,
                title=paper.title or (match[0].title if match else paper.citation), fulltext_kind="pdf",
            )
            chosen.append((card, pick))
            papers.append(paper)
    taken = {_title_key(c.title) for c, _p in chosen}
    rest = n - len(chosen)
    if rest > 0:
        extra = [
            (card, pick) for card, pick in pick_fulltext_papers(cards, picks, rest + len(skip_urls) + len(taken), roles)
            if not any(_same_paper(card.url, url) for url in skip_urls) and _title_key(card.title) not in taken
        ][:rest]
        if extra:
            got, failures = await materialize([card.url for card, _p in extra], cache_dir=cache)
            for failure in failures or []:
                if isinstance(failure, MaterializeFailure):
                    logger.info("deep read: %s %s", failure.code, failure.source_url)
            chosen.extend(extra)
            papers.extend(got)
    if not chosen:
        return DeepReadResult(status="skipped", reason="没有可读全文的论文")
    urls = [card.url for card, _pick in chosen]
    if not papers:
        return DeepReadResult(status="skipped", reason="论文全文下载失败", papers=urls)
    if adapter is None:
        from mo_api.adapters.model_gateway.gateway import get_model_gateway
        from mo_api.adapters.paper_research.paperqa_adapter import PaperQAAdapter

        adapter = PaperQAAdapter(model_gateway=get_model_gateway())
    try:
        answer = await adapter.query_papers(
            [p.path for p in papers], _question(gap_query), task_id=task_id, papers=papers
        )
    except Exception as exc:  # noqa: BLE001 - deep read never fails the scout round
        logger.warning("deep read failed: %s", type(exc).__name__)
        return DeepReadResult(status="failed", reason="论文精读失败", papers=urls)

    meta = {}
    for paper in papers:
        card, pick = next(
            ((c, p) for c, p in chosen if _same_paper(c.url, paper.source_url)), chosen[0]
        )
        meta[paper.source_url] = (card, pick)
    existing = {
        (item.source_uri, item.locator, (item.quote_or_summary or "").split("\n> ")[-1][:120])
        for item in evidence_service.list_by_task(task_id)
    }
    seen_chunks: set[str] = set()
    out = DeepReadResult(status="ok", papers=urls, answer=getattr(answer, "answer", "") or "")
    if getattr(answer, "cannot_answer", False):
        out.warnings.append("论文摘录不足以回答这个问题")
    if getattr(answer, "unsupported_numbers", None):
        out.warnings.append("答案里有数字未在摘录中找到：" + "、".join(answer.unsupported_numbers[:5]))
    for c in getattr(answer, "contexts", []) or []:
        key = f"{c.source_name}#{c.chunk_name or c.locator}"
        if key in seen_chunks:
            continue
        seen_chunks.add(key)
        card, pick = meta.get(c.source_name, chosen[0])
        quote = (c.quote or "").strip()
        summary = (c.summary or "").strip()
        text = f"{summary}\n> {quote}"[:2000] if summary and quote else (summary or quote or c.text)[:2000]
        if (card.url, c.locator, quote[:120]) in existing:
            continue
        role = getattr(pick, "role", "related")
        own = role == "original"
        m = c.measurement or {}
        item = EvidenceItem(
            id=uuid.uuid4().hex,
            task_id=task_id,
            source_type=SourceType.PAPER,
            source_uri=card.url,
            locator=c.locator,
            quote_or_summary=text,
            strength=(
                EvidenceStrength.MEDIUM if quote and not c.mixed_row_claims else EvidenceStrength.WEAK
            ),
            material_type=MaterialType.OFFICIAL_REPO_PAPER if own else MaterialType.BACKGROUND_REFERENCE,
            created_at=datetime.now(timezone.utc),
            paper_scoped=True,
            paper_title=card.title,
            paper_role=role,
            repo_url=getattr(pick, "repo_url", None) if own else None,
            model=m.get("model"),
            dataset=m.get("dataset"),
            metric=m.get("metric"),
            setting=m.get("setting"),
        )
        out.evidence_ids.append(evidence_service.add(item))
    return out


def _title_key(title: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", (title or "").lower())[:60]


def _same_paper(a: str, b: str) -> bool:
    from mo_api.services.papers.materialize import parse_paper_url

    pa, pb = parse_paper_url(a), parse_paper_url(b)
    key_a = getattr(pa, "arxiv_id", None) or a
    key_b = getattr(pb, "arxiv_id", None) or b
    return key_a == key_b
