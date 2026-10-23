"""paper_research 节点：论文 RAG + 可选联网调研（PRD F-006）。"""

from __future__ import annotations

import asyncio
import json
import logging
import re

logger = logging.getLogger("mo_api.paper_research")
import uuid
from datetime import datetime, timezone

from sqlmodel import Session

from ...adapters.paper_research import PaperResearchError
from ...models.enums import EvidenceStrength, MaterialType, NodeStatus, SourceType
from ...models.evidence import EvidenceItem
from ...models.reproducibility import PaperMaterial
from ...models.research_synthesis import PaperQAAnswerRecord
from ...services.report_seed_service import ReportSeedService
from ...storage import db
from ...storage.repositories import RepoCardRepository
from ..execute_context import get_context, maybe_skip_node, publish_node_event
from ..state import MOState

NODE_ID = "paper_research"


def _parse_classification(raw: str) -> tuple[MaterialType, bool]:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            mt = str(data.get("material_type", "unverified_reference"))
            rel = bool(data.get("relationship_clear", False))
            try:
                return MaterialType(mt), rel
            except ValueError:
                return MaterialType.UNVERIFIED_REFERENCE, False
    except json.JSONDecodeError:
        logger.debug("JSON parse failed for LLM output: %s", text[:100])
    if "official_repo_paper" in text:
        return MaterialType.OFFICIAL_REPO_PAPER, True
    if "official_doc" in text:
        return MaterialType.OFFICIAL_DOC, True
    if "background_reference" in text:
        return MaterialType.BACKGROUND_REFERENCE, True
    if "model_suggested_reference" in text:
        return MaterialType.MODEL_SUGGESTED_REFERENCE, False
    return MaterialType.UNVERIFIED_REFERENCE, False


async def _classify_material(
    ctx,
    *,
    source_uri: str,
    summary: str,
    repo_urls: list[str],
    is_user_paper: bool,
    from_web: bool,
) -> tuple[MaterialType, bool]:
    if from_web:
        return MaterialType.BACKGROUND_REFERENCE, True
    if not is_user_paper:
        if any(p in summary.lower() for p in ("readme", "docs/", "documentation")):
            return MaterialType.OFFICIAL_DOC, True
        return MaterialType.MODEL_SUGGESTED_REFERENCE, False

    prompt = (
        "Classify this research material. Respond JSON only:\n"
        '{"material_type": "official_repo_paper|official_doc|background_reference|'
        'model_suggested_reference|unverified_reference", "relationship_clear": true|false}\n\n'
        f"source_uri: {source_uri}\n"
        f"repo_urls: {', '.join(repo_urls)}\n"
        f"summary: {summary[:500]}\n"
        "If repo-paper relationship is unclear, set relationship_clear=false."
    )
    raw = await ctx.model_gateway.complete_recipe(
        "paper.classify_material",
        [{"role": "user", "content": prompt}],
    )
    return _parse_classification(raw)


def _build_deep_research_questions(
    goal: str,
    repo_names: list[str],
    *,
    directives: dict | None = None,
) -> list[str]:
    """构建深度研究多问题集（PRD F-006）。

    Questions target what a reader comparing paper and code needs: method,
    reported numbers with their conditions, implementation knobs, limits.
    The goal question comes first when a goal exists.
    """
    from ...services.research_directives import focus_question

    directives = directives or {}
    paper_only = directives.get("research_mode") == "paper_only"
    repos = "、".join(repo_names) if repo_names else "相关代码仓库"
    questions = [
        "论文提出的核心方法是什么？按步骤说明关键机制（结构、算法流程、关键公式），以及它要解决的问题。",
        "论文报告了哪些关键实验结果？给出数据集、评价指标、对比基线和具体数值，并说明这些结果成立的实验条件。",
        (
            "这些论文之间是什么关系（继承、改进、竞争、互补）？各自的适用条件有什么不同？"
            if paper_only
            else f"如果要在 {repos} 的代码里对照论文实现，论文中哪些组件、超参数或默认设置最值得关注？它们各自控制什么权衡？"
        ),
        "论文自己指出了哪些局限、失效场景或适用前提？",
    ]
    # Clarification answers take effect here: the user's focus is asked right after the goal.
    focus = focus_question(directives)
    if focus:
        questions = [focus] + [q for q in questions if q[:6] != focus[:6]]
    for item in directives.get("must_cover") or []:
        questions.append(f"关于「{str(item)[:80]}」，论文给出了哪些证据？")
    target = (directives.get("research_question") or goal or "").strip()
    if target:
        questions.insert(0, f"围绕「{target[:200]}」，论文提供了哪些直接相关的结论和证据？")
    return questions[:7]


_PAPERQA_CONCURRENCY = 3


def _evidence_text(context) -> str:
    summary = (getattr(context, "summary", "") or "").strip()
    quote = (getattr(context, "quote", "") or "").strip()
    if summary and quote:
        return f"{summary}\n> {quote}"[:2000]
    return (summary or quote or context.text)[:2000]


async def _query_paperqa_answers(
    ctx,
    *,
    doc_paths: list[str],
    questions: list[str],
    task_id: str,
    repo_urls: list[str],
    paper_urls: list[str],
    repo_cards: list,
    papers: list | None = None,
) -> tuple[list[PaperQAAnswerRecord], list[PaperMaterial], list[str]]:
    """多问题查询 PaperQA，返回 answer records、materials 和 evidence ids（PRD F-006 / F-009）。

    Questions run concurrently (the adapter embeds the papers once). One
    evidence row per retrieved chunk, deduplicated across questions, carrying
    the Chinese summary, a verbatim quote and a page/section locator. Each
    paper is classified once, not once per context.
    """
    answer_records: list[PaperQAAnswerRecord] = []
    materials: list[PaperMaterial] = []
    evidence_ids: list[str] = []
    own_repos: dict[str, str | None] = {}
    paper_meta = {
        getattr(p, "source_url", ""): {"arxiv_id": getattr(p, "arxiv_id", None), "title": getattr(p, "title", None)}
        for p in (papers or [])
    }
    paper_docs = None
    if papers:
        from ...adapters.paper_research.paperqa_adapter import PaperDoc

        paper_docs = [
            PaperDoc(
                path=p.path,
                docname=p.docname,
                citation=p.citation,
                source_url=p.source_url,
                kind=p.kind,
                content_hash=p.content_hash,
            )
            for p in papers
        ]
    titles = {p.source_url: (p.title or p.docname) for p in (papers or [])}

    gate = asyncio.Semaphore(_PAPERQA_CONCURRENCY)

    async def ask(question: str):
        async with gate:
            try:
                kwargs = {"task_id": task_id}
                if paper_docs is not None:
                    kwargs["papers"] = paper_docs
                return await ctx.paper_adapter.query_papers(doc_paths, question=question, **kwargs)
            except PaperResearchError as exc:
                return exc

    results = await asyncio.gather(*(ask(q) for q in questions))

    classified: dict[str, tuple[MaterialType, bool]] = {}
    chunk_eids: dict[str, str] = {}
    for question, answer in zip(questions, results, strict=True):
        if isinstance(answer, PaperResearchError):
            answer_records.append(
                PaperQAAnswerRecord(question=question, failed=True, warning=str(answer)[:300])
            )
            continue

        context_eids: list[str] = []
        source_names: list[str] = []
        citations: dict[str, str] = {}
        for c in answer.contexts or []:
            chunk_key = f"{c.source_name}#{getattr(c, 'chunk_name', '') or c.locator or c.text[:80]}"
            eid = chunk_eids.get(chunk_key)
            if eid is None:
                if c.source_name not in classified:
                    # The relationship is a property of the paper, not of one excerpt.
                    mt, rel_clear = await _classify_material(
                        ctx,
                        source_uri=c.source_name,
                        summary=f"{titles.get(c.source_name, '')}\n{c.summary or c.text}".strip(),
                        repo_urls=repo_urls,
                        is_user_paper=c.source_name in paper_urls,
                        from_web=False,
                    )
                    if not rel_clear:
                        # a paper the user supplied is at least background reading for the task;
                        # "unverified" hid the survey's YOLOv8x row from the table (ultra4)
                        mt = (
                            MaterialType.BACKGROUND_REFERENCE
                            if c.source_name in paper_urls and mt != MaterialType.OFFICIAL_REPO_PAPER
                            else MaterialType.UNVERIFIED_REFERENCE
                        )
                    own_repo = None
                    if mt == MaterialType.OFFICIAL_REPO_PAPER:
                        # "official" needs the repo to cite this paper as its own (README/CITATION
                        # citation block); the model alone calls YOLOv1 ultralytics' paper.
                        verdict = _cited_as_own(ctx, task_id, repo_urls, paper_meta.get(c.source_name))
                        if verdict is False:
                            mt = MaterialType.BACKGROUND_REFERENCE
                        elif isinstance(verdict, str):
                            own_repo = verdict
                    classified[c.source_name] = (mt, rel_clear)
                    own_repos[c.source_name] = own_repo
                mt, rel_clear = classified[c.source_name]
                related_repo = None
                for card in repo_cards:
                    if card.repo_url in c.source_name or c.source_name in card.repo_url:
                        related_repo = card.repo_url
                        break
                if own_repos.get(c.source_name):
                    related_repo = own_repos[c.source_name]
                if related_repo is None and mt == MaterialType.OFFICIAL_REPO_PAPER and len(repo_urls) == 1:
                    related_repo = repo_urls[0]
                title = titles.get(c.source_name)
                item = EvidenceItem(
                    id=uuid.uuid4().hex,
                    task_id=task_id,
                    source_type=SourceType.PAPER,
                    source_uri=c.source_name,
                    locator=c.locator,
                    quote_or_summary=_evidence_text(c),
                    strength=(
                        EvidenceStrength.MEDIUM
                        if ((getattr(c, "quote", "") or not titles) and not getattr(c, "mixed_row_claims", None))
                        else EvidenceStrength.WEAK
                    ),
                    material_type=mt,
                    created_at=datetime.now(timezone.utc),
                    paper_scoped=bool(title),
                    paper_title=title or None,
                    paper_role=(
                        ("original" if mt == MaterialType.OFFICIAL_REPO_PAPER else "related")
                        if title
                        else None
                    ),
                    repo_url=related_repo if (title and mt == MaterialType.OFFICIAL_REPO_PAPER) else None,
                    **_measurement_fields(c),
                )
                eid = ctx.evidence_service.add(item)
                chunk_eids[chunk_key] = eid
                evidence_ids.append(eid)
                materials.append(
                    PaperMaterial(
                        source_uri=c.source_name,
                        material_type=mt,
                        evidence_id=eid,
                        related_repo_url=related_repo,
                        relationship_clear=rel_clear,
                        summary=(getattr(c, "summary", "") or c.text)[:300],
                    )
                )
            context_eids.append(eid)
            source_names.append(c.source_name)
            if c.locator:
                citations.setdefault(c.locator, eid)

        warning = None
        if getattr(answer, "cannot_answer", False):
            warning = "论文摘录不足以回答这个问题"
        elif getattr(answer, "unsupported_numbers", None):
            warning = "回答中的数字未在摘录中找到：" + "、".join(answer.unsupported_numbers[:8])
        answer_records.append(
            PaperQAAnswerRecord(
                question=question,
                answer=(answer.answer or "")[:4000],
                context_evidence_ids=context_eids,
                source_names=source_names,
                failed=False,
                warning=warning,
                citations=citations,
                unsupported_numbers=list(getattr(answer, "unsupported_numbers", []) or []),
            )
        )

    return answer_records, materials, evidence_ids


async def _read_scout_original(ctx, task_id: str, goal: str, result, paper_urls: list[str]) -> None:
    """Read the repo's own paper found by the scout (not supplied by the user) with PaperQA.

    The scout cards a paper from ~9k chars; the results table that holds the repo's own
    numbers (YOLO26: 40.9–57.5 mAP on COCO) is usually further in. One full read of the
    top original paper gives the comparison table checkable, page-cited paper numbers.
    """
    from ...config import get_settings
    from ...services.papers.deep_read import deep_read_gap

    settings = get_settings()
    if not getattr(settings, "paperqa_scout_original_read", True) or not getattr(result, "cards", None):
        return
    question = (
        f"{goal}\n这篇论文报告了哪些主要实验结果？给出模型/变体、数据集、指标、具体数值和实验条件（输入尺寸、硬件）。"
    )
    try:
        out = await deep_read_gap(
            task_id=task_id, gap_query=question, cards=result.cards, picks=result.picks,
            evidence_service=ctx.evidence_service, settings=settings,
            roles=("original",), top_n=1, skip_urls=tuple(paper_urls),
        )
        await publish_node_event(
            ctx, NODE_ID, NodeStatus.RUNNING,
            logs=[f"own paper read {out.status} +{len(out.evidence_ids)} {out.reason}".strip()],
        )
    except Exception:  # noqa: BLE001 - an extra read never fails the node
        logger.warning("SCOUT_ORIGINAL_READ_FAILED task=%s", task_id, exc_info=True)


def _cited_as_own(ctx, task_id: str, repo_urls: list[str], paper: dict | None) -> str | bool | None:
    """Which repo cites this paper as its own primary citation.

    Returns the repo url, False when every repo snapshot was readable and none cites
    it, or None when that cannot be checked (no snapshot / no arXiv id or title).
    """
    if not paper or not (paper.get("arxiv_id") or paper.get("title")):
        return None
    from mo_api.models.paper import normalize_arxiv_id
    from mo_api.services.mechanism.source import load_source
    from mo_api.services.papers.repo_citations import extract_repo_citations

    want_id = normalize_arxiv_id(paper.get("arxiv_id")) if paper.get("arxiv_id") else None
    want_title = re.sub(r"[^a-z0-9]+", "", (paper.get("title") or "").lower())
    checked = 0
    for url in repo_urls:
        try:
            source = load_source(task_id, getattr(ctx, "plan_version", None), url)
        except Exception:  # noqa: BLE001 - a missing snapshot only means "cannot check"
            source = None
        if source is None:
            continue
        checked += 1
        for cite in extract_repo_citations(source, max_seeds=40):
            if not cite.primary:
                continue
            ids = cite.ids
            if want_id and ids is not None and (
                ids.arxiv_id == want_id or (ids.doi or "").lower().endswith(f"arxiv.{want_id}".lower())
            ):
                return url
            title = re.sub(r"[^a-z0-9]+", "", (cite.title or "").lower())
            if want_title and title and (title.startswith(want_title[:40]) or want_title.startswith(title[:40])):
                return url
    return False if checked and checked == len(repo_urls) else None


def _measurement_fields(context) -> dict:
    """Structured (model, dataset, metric, setting) for a checked paper number."""
    m = getattr(context, "measurement", None) or {}
    if not m:
        return {}
    return {
        "model": m.get("model") or None,
        "dataset": m.get("dataset") or None,
        "metric": m.get("metric") or None,
        "setting": m.get("setting") or None,
    }


def _pending_paper_evidence(
    ctx, task_id: str, url: str, reason: str, *, locator: str = "paper_url"
) -> tuple[str, PaperMaterial]:
    item = EvidenceItem(
        id=uuid.uuid4().hex,
        task_id=task_id,
        source_type=SourceType.PAPER,
        source_uri=url,
        locator=locator,
        quote_or_summary=reason,
        strength=EvidenceStrength.MISSING,
        material_type=MaterialType.UNVERIFIED_REFERENCE,
        created_at=datetime.now(timezone.utc),
    )
    eid = ctx.evidence_service.add(item)
    return eid, PaperMaterial(
        source_uri=url,
        material_type=MaterialType.UNVERIFIED_REFERENCE,
        evidence_id=eid,
        relationship_clear=False,
        summary=url,
    )


async def paper_research(state: MOState) -> MOState:
    task_id = state.get("task_id", "")
    goal = state.get("goal", "")
    ctx = get_context(task_id)
    permissions = state.get("permissions") or {}
    allow_web = bool(permissions.get("allow_web_search", False))
    paper_urls = list(state.get("paper_urls") or [])
    repo_urls = list(state.get("repo_urls") or [])

    if await maybe_skip_node(state, NODE_ID, ctx):
        return {}

    await publish_node_event(
        ctx,
        NODE_ID,
        NodeStatus.RUNNING,
        input_summary="论文与资料调研",
        logs=["paper research started"],
    )

    # RepoCard.docs_paths are source-repository locators, not materialized local
    # files. Passing values such as "README.md" to PaperQA can accidentally
    # ingest an unrelated file from MO's own working directory. Repository
    # documentation is already represented by RepoIngest evidence; PaperQA
    # receives only user-declared paper/document sources until a future adapter
    # provides a typed, materialized document reference.
    with Session(db.get_engine()) as session:
        repo_cards = RepoCardRepository(session).list_by_task(task_id)
    materials: list[PaperMaterial] = []
    evidence_ids: list[str] = []
    paperqa_answers: list[PaperQAAnswerRecord] = []
    web_report: str = ""
    web_sources: list[dict] = []
    web_research_status: str | None = None
    web_diagnostic_codes: list[str] = []
    web_bounded = False
    papers: list = []

    # PaperQA reads local files. Declared papers are downloaded first through
    # the SSRF-guarded fetcher (size/time capped, cached across tasks); only
    # http(s) URLs and arXiv ids are accepted, so task input can never make the
    # server read one of its own files. Injected test adapters keep receiving
    # the raw URLs.
    from ...adapters.paper_research.paperqa_adapter import PaperQAAdapter

    doc_paths: list[str] = []
    if paper_urls and isinstance(ctx.paper_adapter, PaperQAAdapter):
        from ...config import get_settings as _get_settings
        from ...services.papers.materialize import materialize_papers

        await publish_node_event(ctx, NODE_ID, NodeStatus.RUNNING, logs=["downloading papers"])
        papers, paper_failures = await materialize_papers(
            paper_urls, cache_dir=_get_settings().paper_index_dir
        )
        for failure in paper_failures:
            eid, material = _pending_paper_evidence(
                ctx,
                task_id,
                failure.source_url,
                f"{failure.message}（{failure.source_url}）",
                locator="paper_download_failed",
            )
            evidence_ids.append(eid)
            materials.append(material)
        doc_paths = [p.path for p in papers]
        await publish_node_event(
            ctx, NODE_ID, NodeStatus.RUNNING, logs=[f"papers ready {len(papers)}/{len(paper_urls)}"]
        )
    elif paper_urls:
        doc_paths = list(paper_urls)
    ready_urls = [p.source_url for p in papers] if papers else list(doc_paths)

    # PaperQA 多问题深度查询（PRD F-006 / F-009）
    if doc_paths:
        repo_names = [c.repo_name for c in repo_cards]
        questions = _build_deep_research_questions(
            goal, repo_names, directives=state.get("research_directives") or {}
        )
        try:
            paperqa_answers, qa_materials, qa_evidence_ids = await _query_paperqa_answers(
                ctx,
                doc_paths=doc_paths,
                questions=questions,
                task_id=task_id,
                repo_urls=repo_urls,
                paper_urls=paper_urls,
                repo_cards=repo_cards,
                papers=papers or None,
            )
            materials.extend(qa_materials)
            evidence_ids.extend(qa_evidence_ids)
            if paperqa_answers and all(a.failed for a in paperqa_answers):
                # Nothing was answered: keep each paper visible as a pending item.
                reason = (paperqa_answers[0].warning or "")[:120]
                for url in ready_urls:
                    eid, material = _pending_paper_evidence(
                        ctx, task_id, url, f"Paper URL pending deep research: {url} ({reason})"
                    )
                    evidence_ids.append(eid)
                    materials.append(material)
        except PaperResearchError:
            # PaperQA 完全不可用：对每个 paper URL 登记降级 evidence
            for url in ready_urls:
                eid, material = _pending_paper_evidence(
                    ctx, task_id, url, f"Paper URL pending deep research: {url}"
                )
                evidence_ids.append(eid)
                materials.append(material)
            paperqa_answers.append(
                PaperQAAnswerRecord(
                    question="(全部查询失败)",
                    failed=True,
                    warning="PaperQA adapter 不可用",
                )
            )

    from ...adapters.paper_research.gpt_researcher_adapter import GPTResearcherAdapter

    if allow_web and goal and len(repo_urls) >= 2 and isinstance(ctx.web_adapter, GPTResearcherAdapter):
        # only with the real web adapter (tests inject fakes and must stay offline)
        from ...adapters.paper_research.benchmark_search import benchmark_sources, method_names_from_repos

        try:
            bench = await benchmark_sources(method_names_from_repos(repo_urls))
        except Exception:  # noqa: BLE001 - best effort
            bench = []
        for src in bench:
            item = EvidenceItem(
                id=uuid.uuid4().hex,
                task_id=task_id,
                source_type=SourceType.WEB,
                source_uri=src.url,
                locator="benchmark_search",
                quote_or_summary=src.summary[:2000],
                strength=EvidenceStrength.MEDIUM,
                material_type=MaterialType.BACKGROUND_REFERENCE,
                created_at=datetime.now(timezone.utc),
            )
            eid = ctx.evidence_service.add(item)
            evidence_ids.append(eid)
            materials.append(
                PaperMaterial(
                    source_uri=src.url,
                    material_type=MaterialType.BACKGROUND_REFERENCE,
                    evidence_id=eid,
                    relationship_clear=False,
                    summary=src.summary[:300],
                )
            )
            web_sources.append({"url": src.url, "summary": src.summary})

    if allow_web and goal:
        try:
            web_result = await ctx.web_adapter.research(
                str((state.get("research_directives") or {}).get("research_question") or goal)
            )
            web_research_status = web_result.status
            web_diagnostic_codes = list(web_result.diagnostic_codes)
            fetched_pages = web_result.citable_page_count
            if not web_result.sources:
                item = EvidenceItem(
                    id=uuid.uuid4().hex,
                    task_id=task_id,
                    source_type=SourceType.WEB,
                    source_uri="web_research_gap",
                    locator="fetched_pages",
                    quote_or_summary=(
                        "调研调用已完成，但没有抓到可引用页面。"
                        "结论上限是证据不足。"
                    ),
                    strength=EvidenceStrength.MISSING,
                    material_type=MaterialType.UNVERIFIED_REFERENCE,
                    created_at=datetime.now(timezone.utc),
                )
                eid = ctx.evidence_service.add(item)
                evidence_ids.append(eid)
                materials.append(
                    PaperMaterial(
                        source_uri="web_research_gap",
                        material_type=MaterialType.UNVERIFIED_REFERENCE,
                        evidence_id=eid,
                        relationship_clear=False,
                        summary="没有可引用页面",
                    )
                )
                web_sources.append(
                    {
                        "url": "web_research_gap",
                        "summary": "fetched_pages=0",
                        "conclusion_ceiling": "insufficient",
                    }
                )
            else:
                # Partial keeps the pages already returned. The report text is
                # not a conclusion beyond that coverage.
                web_bounded = web_result.status != "complete"
                for src in web_result.sources:
                    item = EvidenceItem(
                        id=uuid.uuid4().hex,
                        task_id=task_id,
                        source_type=SourceType.WEB,
                        source_uri=src.url,
                        locator="web_research",
                        quote_or_summary=src.summary[:2000],
                        strength=EvidenceStrength.MEDIUM,
                        material_type=MaterialType.BACKGROUND_REFERENCE,
                        created_at=datetime.now(timezone.utc),
                    )
                    eid = ctx.evidence_service.add(item)
                    evidence_ids.append(eid)
                    materials.append(
                        PaperMaterial(
                            source_uri=src.url,
                            material_type=MaterialType.BACKGROUND_REFERENCE,
                            evidence_id=eid,
                            relationship_clear=False,
                            summary=src.summary[:300],
                        )
                    )
                    source_row = {"url": src.url, "summary": src.summary}
                    if web_bounded:
                        source_row["conclusion_ceiling"] = "returned_sources_only"
                    web_sources.append(source_row)
                if web_bounded:
                    embedding_failed = "EMBEDDING_REQUEST_FAILED" in web_diagnostic_codes
                    if embedding_failed:
                        partial_locator = "web_research_embedding_failed"
                        partial_summary = (
                            "已保留返回的来源，但嵌入未完成，结论不能超过这些来源。"
                        )
                    else:
                        partial_locator = "web_research_context_unverified"
                        partial_summary = (
                            "已返回来源，但检索正文未能核实。结论不能超过这些已返回来源。"
                        )
                    item = EvidenceItem(
                        id=uuid.uuid4().hex,
                        task_id=task_id,
                        source_type=SourceType.WEB,
                        source_uri="web_research_partial",
                        locator=partial_locator,
                        quote_or_summary=partial_summary,
                        strength=EvidenceStrength.MISSING,
                        material_type=MaterialType.UNVERIFIED_REFERENCE,
                        created_at=datetime.now(timezone.utc),
                    )
                    eid = ctx.evidence_service.add(item)
                    evidence_ids.append(eid)
                    materials.append(
                        PaperMaterial(
                            source_uri="web_research_partial",
                            material_type=MaterialType.UNVERIFIED_REFERENCE,
                            evidence_id=eid,
                            relationship_clear=False,
                            summary="结论不能超过这些已返回来源",
                        )
                    )
                elif web_result.report and fetched_pages > 0:
                    web_report = web_result.report[:6000]
                    item = EvidenceItem(
                        id=uuid.uuid4().hex,
                        task_id=task_id,
                        source_type=SourceType.WEB,
                        source_uri="web_research_report",
                        locator="summary",
                        quote_or_summary=web_result.report[:2000],
                        strength=EvidenceStrength.MEDIUM,
                        material_type=MaterialType.BACKGROUND_REFERENCE,
                        created_at=datetime.now(timezone.utc),
                    )
                    eid = ctx.evidence_service.add(item)
                    evidence_ids.append(eid)
        except PaperResearchError:
            await publish_node_event(
                ctx,
                NODE_ID,
                NodeStatus.RUNNING,
                logs=["web research skipped: adapter unavailable"],
            )

    try:
        official = [
            material
            for material in materials
            if material.material_type.value in {"official_repo_paper", "official_doc"}
        ]
        pending = [
            material for material in materials if not material.relationship_clear
        ]

        # 构建解释型 narrative（PRD F-006 / F-009）
        narrative_lines: list[str] = []
        successful_answers = [a for a in paperqa_answers if a.answer and not a.failed]
        if successful_answers:
            narrative_lines.append("PaperQA 对资料的综合回答：")
            for a in successful_answers[:4]:
                narrative_lines.append(f"- {a.question}")
                narrative_lines.append(f"  {a.answer[:800]}")
        else:
            narrative_lines.append("PaperQA 未能生成有效综合回答，本节仅保留资料证据和待核实项。")

        if web_bounded:
            narrative_lines.append("")
            if "EMBEDDING_REQUEST_FAILED" in web_diagnostic_codes:
                narrative_lines.append(
                    "已保留返回的来源，但嵌入未完成。结论不能超过这些已返回来源。"
                )
            else:
                narrative_lines.append(
                    "联网调研返回了来源，但检索正文未能核实。结论不能超过这些已返回来源。"
                )
        elif web_report:
            narrative_lines.append("")
            narrative_lines.append("联网调研摘要：")
            narrative_lines.append(web_report[:1200])

        # 统计信息作为补充
        narrative_lines.append("")
        narrative_lines.append(f"本次资料调研收集 {len(materials)} 项资料。")
        if official:
            narrative_lines.append(
                f"其中 {len(official)} 项被识别为官方论文或官方文档。"
            )
        if pending:
            narrative_lines.append(
                f"有 {len(pending)} 项资料与仓库关系尚不明确，需要后续确认。"
            )

        warnings_list = []
        if pending:
            warnings_list.append("存在资料关系不明项")
        if paperqa_answers and all(a.failed for a in paperqa_answers):
            warnings_list.append("所有 PaperQA 查询均失败")
        if "EMBEDDING_REQUEST_FAILED" in web_diagnostic_codes:
            warnings_list.append("嵌入请求失败，结论受已返回来源限制")

        with Session(db.get_engine()) as session:
            ReportSeedService(session).upsert_seed(
                task_id=task_id,
                section_key="paper_supplement",
                node=NODE_ID,
                narrative_seed="\n".join(narrative_lines),
                structured_data={
                    "materials": [m.model_dump(mode="json") for m in materials],
                    "paperqa_answers": [a.model_dump(mode="json") for a in paperqa_answers],
                    "web_report": web_report,
                    "web_sources": web_sources,
                    "web_research_status": web_research_status,
                    "web_diagnostic_codes": web_diagnostic_codes,
                },
                evidence_ids=evidence_ids,
                warnings=warnings_list,
            )
    except Exception as exc:
        logger.warning("paper_supplement seed write failed: %s", exc)

    from ...config import get_settings

    if get_settings().paper_scout:
        try:
            from ...services.papers.run import run_paper_scout

            await publish_node_event(ctx, NODE_ID, NodeStatus.RUNNING, logs=["paper scout started"])
            result = await run_paper_scout(
                task_id=task_id,
                plan_version=ctx.plan_version,
                repo_urls=repo_urls,
                goal=goal,
                gateway=ctx.model_gateway,
                evidence_service=ctx.evidence_service,
            )
            await publish_node_event(ctx, NODE_ID, NodeStatus.RUNNING, logs=[f"paper scout {result.status}"])
            await _read_scout_original(ctx, task_id, goal, result, paper_urls)
        except Exception:  # noqa: BLE001
            logger.warning("PAPER_SCOUT_FAILED task=%s", task_id)

    evidence_items = [
        item.model_dump(mode="json")
        for item in ctx.evidence_service.list_by_task(task_id)
    ]
    return {
        "paper_materials": [m.model_dump(mode="json") for m in materials],
        "evidence_items": evidence_items,
    }
