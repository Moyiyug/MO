"""paper_research 节点单元测试（PRD F-006 / F-009）。

覆盖：
- _build_deep_research_questions 返回 4 个深度问题
- _query_paperqa_answers 多问题查询、answer records、context evidence ids
- 单问题失败不阻塞其他问题
- paper_research 节点写 paperqa_answers 到 seed
- web_report 写入 seed structured_data
- narrative_seed 包含 PaperQA 回答摘要
- 所有问题均失败时的降级行为
- 无 doc_paths 时创建 pending evidence
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlmodel import Session

from mo_api.adapters.paper_research.base import (
    PaperAnswer,
    PaperContext,
    PaperResearchError,
    WebResearchResult,
    WebSource,
)
from mo_api.models.enums import MaterialType, SourceType, TaskStatus
from mo_api.models.evidence import EvidenceItem
from mo_api.models.repo import RepoCard
from mo_api.models.reproducibility import PaperMaterial
from mo_api.models.research_synthesis import PaperQAAnswerRecord
from mo_api.services.evidence_service import EvidenceService
from mo_api.storage.repositories import RepoCardRepository, ReportSectionSeedRepository
from mo_api.storage.tables import TaskTable
from mo_api.workflows.nodes.paper_research import (
    _build_deep_research_questions,
    _query_paperqa_answers,
    paper_research,
)
from mo_api.workflows.execute_context import (
    ExecuteContext,
    register_context,
    clear_context,
)


def _seed_task(session: Session, task_id: str) -> None:
    session.add(
        TaskTable(
            id=task_id,
            goal="对比 RAG 框架的可复现性",
            repo_urls=["https://github.com/owner/repo-a"],
            paper_urls=[],
            output_language="zh",
            template=None,
            permissions={"allow_repo_clone": True, "allow_web_search": False},
            status=TaskStatus.REPORT_DRAFT.value,
        )
    )
    session.commit()


def _make_paper_adapter(
    answers: list[PaperAnswer | Exception] | None = None,
) -> MagicMock:
    """构造返回指定 answers 的 paper_adapter mock。"""
    adapter = MagicMock()
    if answers is None:
        adapter.query_papers = AsyncMock(
            return_value=PaperAnswer(
                answer="综合回答",
                contexts=[
                    PaperContext(
                        text="context text",
                        source_name="paper.pdf",
                        locator="p1",
                    )
                ],
            )
        )
    else:
        async def _side_effect(doc_paths, question, *, task_id):
            if not answers:
                raise PaperResearchError("no answers")
            ans = answers.pop(0)
            if isinstance(ans, Exception):
                raise ans
            return ans

        adapter.query_papers = AsyncMock(side_effect=_side_effect)
    return adapter


class _FakeModelGateway:
    def __init__(
        self,
        raw: str = '{"material_type":"background_reference","relationship_clear":true}',
    ) -> None:
        self.raw = raw
        self.recipe_ids: list[str] = []
        self.complete_recipe_kwargs: dict | None = None

    async def complete_recipe(self, recipe_id, messages, **kwargs):
        self.recipe_ids.append(recipe_id)
        self.complete_recipe_kwargs = kwargs
        return self.raw


def _make_model_gateway() -> _FakeModelGateway:
    return _FakeModelGateway()


def _make_execute_context(
    session: Session,
    task_id: str,
    *,
    paper_adapter: MagicMock | None = None,
    model_gateway: _FakeModelGateway | None = None,
    web_adapter: MagicMock | None = None,
) -> ExecuteContext:
    event_bus = MagicMock()
    event_bus.publish = AsyncMock(return_value=MagicMock())
    ctx = ExecuteContext(
        task_id=task_id,
        event_bus=event_bus,
        evidence_service=EvidenceService(session),
        repo_adapter=MagicMock(),
        paper_adapter=paper_adapter or _make_paper_adapter(),
        web_adapter=web_adapter or MagicMock(),
        model_gateway=model_gateway or _make_model_gateway(),
        vector_store_factory=MagicMock(),
        sandbox_runner=MagicMock(),
    )
    register_context(task_id, ctx)
    return ctx


# ── _build_deep_research_questions ───────────────────────────────────────


def test_build_deep_research_questions_goal_first_then_paper_reading() -> None:
    questions = _build_deep_research_questions(
        "对比 RAG 框架", ["LangChain", "LlamaIndex"]
    )
    assert len(questions) == 5
    assert "对比 RAG 框架" in questions[0]
    assert any("核心方法" in q for q in questions)
    assert any("实验结果" in q and "数值" in q for q in questions)
    assert any("LangChain、LlamaIndex" in q and "超参数" in q for q in questions)
    assert any("局限" in q for q in questions)


def test_build_deep_research_questions_without_goal() -> None:
    questions = _build_deep_research_questions("", [])
    assert len(questions) == 4
    assert any("相关代码仓库" in q for q in questions)


# ── _query_paperqa_answers ──────────────────────────────────────────────


@pytest.mark.asyncio
async def test_query_paperqa_answers_writes_answer_records(engine) -> None:
    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_task(session, task_id)
        ctx = _make_execute_context(session, task_id)

    answers, materials, evidence_ids = await _query_paperqa_answers(
        ctx,
        doc_paths=["paper.pdf"],
        questions=["这些资料的核心结论是什么？"],
        task_id=task_id,
        repo_urls=["https://github.com/owner/repo-a"],
        paper_urls=[],
        repo_cards=[],
    )

    assert len(answers) == 1
    assert answers[0].question == "这些资料的核心结论是什么？"
    assert answers[0].answer == "综合回答"
    assert answers[0].failed is False
    assert len(answers[0].context_evidence_ids) >= 1
    assert answers[0].source_names == ["paper.pdf"]

    clear_context(task_id)


@pytest.mark.asyncio
async def test_query_paperqa_answers_multi_question(engine) -> None:
    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_task(session, task_id)
        ctx = _make_execute_context(session, task_id)

    answers, materials, evidence_ids = await _query_paperqa_answers(
        ctx,
        doc_paths=["paper.pdf"],
        questions=["Q1", "Q2", "Q3", "Q4"],
        task_id=task_id,
        repo_urls=["https://github.com/owner/repo-a"],
        paper_urls=[],
        repo_cards=[],
    )

    assert len(answers) == 4
    for a in answers:
        assert a.failed is False
        assert len(a.answer) > 0
        assert len(a.context_evidence_ids) >= 1

    clear_context(task_id)


@pytest.mark.asyncio
async def test_query_paperqa_answers_continues_on_single_failure(engine) -> None:
    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_task(session, task_id)

    paper_adapter = _make_paper_adapter(
        answers=[
            PaperResearchError("Q1 failed"),
            PaperAnswer(
                answer="Q2 answer",
                contexts=[PaperContext(text="t2", source_name="s2", locator="l2")],
            ),
        ]
    )
    ctx = _make_execute_context(session, task_id, paper_adapter=paper_adapter)

    answers, materials, evidence_ids = await _query_paperqa_answers(
        ctx,
        doc_paths=["paper.pdf"],
        questions=["Q1", "Q2"],
        task_id=task_id,
        repo_urls=["https://github.com/owner/repo-a"],
        paper_urls=[],
        repo_cards=[],
    )

    assert len(answers) == 2
    # Q1 失败
    assert answers[0].failed is True
    assert answers[0].warning == "Q1 failed"
    assert answers[0].answer == ""
    # Q2 成功
    assert answers[1].failed is False
    assert answers[1].answer == "Q2 answer"
    assert len(answers[1].context_evidence_ids) >= 1

    clear_context(task_id)


@pytest.mark.asyncio
async def test_query_paperqa_answers_all_failed(engine) -> None:
    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_task(session, task_id)

    paper_adapter = _make_paper_adapter(
        answers=[
            PaperResearchError("all failed"),
        ]
    )
    ctx = _make_execute_context(session, task_id, paper_adapter=paper_adapter)

    answers, materials, evidence_ids = await _query_paperqa_answers(
        ctx,
        doc_paths=["paper.pdf"],
        questions=["Q1"],
        task_id=task_id,
        repo_urls=[],
        paper_urls=[],
        repo_cards=[],
    )

    assert len(answers) == 1
    assert answers[0].failed is True
    assert answers[0].warning == "all failed"

    clear_context(task_id)


@pytest.mark.asyncio
async def test_query_paperqa_answers_creates_evidence_for_contexts(engine) -> None:
    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_task(session, task_id)
        ctx = _make_execute_context(session, task_id)

    _, materials, evidence_ids = await _query_paperqa_answers(
        ctx,
        doc_paths=["paper.pdf"],
        questions=["Q1"],
        task_id=task_id,
        repo_urls=["https://github.com/owner/repo-a"],
        paper_urls=["paper.pdf"],
        repo_cards=[],
    )

    # Evidence 被创建
    assert len(evidence_ids) >= 1
    # Materials 包含对应条目
    assert len(materials) >= 1
    assert materials[0].source_uri == "paper.pdf"
    assert materials[0].evidence_id in evidence_ids
    assert ctx.model_gateway.recipe_ids == ["paper.classify_material"]
    assert ctx.model_gateway.complete_recipe_kwargs == {}

    clear_context(task_id)


# ── paper_research 节点端到端（通过 engine + mock context） ─────────────


@pytest.mark.asyncio
async def test_paper_research_writes_paperqa_answers_to_seed(engine) -> None:
    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_task(session, task_id)
        ctx = _make_execute_context(session, task_id)

    state = {
        "task_id": task_id,
        "goal": "对比 RAG 框架",
        "repo_urls": ["https://github.com/owner/repo-a"],
        "paper_urls": ["https://arxiv.org/abs/9999.99999"],
        "permissions": {"allow_web_search": False},
    }

    await paper_research(state)

    with Session(engine) as session:
        seeds = ReportSectionSeedRepository(session).list_by_task_and_section(
            task_id, "paper_supplement"
        )
    assert seeds, "paper_supplement seed should exist"
    seed = seeds[0]
    sd = seed.structured_data or {}
    assert "paperqa_answers" in sd
    answers = sd["paperqa_answers"]
    assert len(answers) >= 1
    # 至少有一个 answer 不为空且非失败
    assert any(a.get("answer") and not a.get("failed") for a in answers)

    clear_context(task_id)


@pytest.mark.asyncio
async def test_paper_research_narrative_contains_answer_summary(engine) -> None:
    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_task(session, task_id)
        ctx = _make_execute_context(session, task_id)

    state = {
        "task_id": task_id,
        "goal": "对比 RAG 框架",
        "repo_urls": ["https://github.com/owner/repo-a"],
        "paper_urls": [],
        "permissions": {"allow_web_search": False},
    }

    await paper_research(state)

    with Session(engine) as session:
        seeds = ReportSectionSeedRepository(session).list_by_task_and_section(
            task_id, "paper_supplement"
        )
    assert seeds
    narrative = seeds[0].narrative_seed
    assert "PaperQA" in narrative
    assert "资料表明" in narrative or "综合回答" in narrative or "demo paper answer" in narrative

    clear_context(task_id)


@pytest.mark.asyncio
async def test_paper_research_does_not_treat_remote_repo_locator_as_local_file(
    engine,
) -> None:
    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_task(session, task_id)
        RepoCardRepository(session).create(
            RepoCard(
                id=uuid.uuid4().hex,
                task_id=task_id,
                repo_url="https://github.com/owner/repo-a",
                repo_name="owner/repo-a",
                summary="remote repository",
                project_type="library",
                docs_paths=["README.md", "docs/guide.md"],
            )
        )
        paper_adapter = _make_paper_adapter()
        ctx = _make_execute_context(
            session,
            task_id,
            paper_adapter=paper_adapter,
        )

    await paper_research(
        {
            "task_id": task_id,
            "goal": "研究任意科研软件方向",
            "repo_urls": ["https://github.com/owner/repo-a"],
            "paper_urls": [],
            "permissions": {"allow_web_search": False},
        }
    )

    paper_adapter.query_papers.assert_not_awaited()
    clear_context(task_id)


@pytest.mark.asyncio
async def test_paper_research_writes_web_report_to_seed(engine) -> None:
    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_task(session, task_id)

    # 构造带 web report 的 web_adapter
    web_adapter = MagicMock()
    web_adapter.research = AsyncMock(
        return_value=WebResearchResult(
            report="联网调研综合报告内容",
            sources=[WebSource(url="https://example.com", summary="ref")],
        )
    )
    ctx = _make_execute_context(session, task_id)
    ctx.web_adapter = web_adapter

    state = {
        "task_id": task_id,
        "goal": "对比 RAG 框架",
        "repo_urls": ["https://github.com/owner/repo-a"],
        "paper_urls": [],
        "permissions": {"allow_web_search": True},
    }

    await paper_research(state)

    with Session(engine) as session:
        seeds = ReportSectionSeedRepository(session).list_by_task_and_section(
            task_id, "paper_supplement"
        )
    assert seeds
    sd = seeds[0].structured_data or {}
    assert "web_report" in sd
    assert sd["web_report"] == "联网调研综合报告内容"
    assert "web_sources" in sd
    assert len(sd["web_sources"]) >= 1

    clear_context(task_id)


@pytest.mark.asyncio
async def test_paper_research_web_report_in_narrative(engine) -> None:
    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_task(session, task_id)

    web_adapter = MagicMock()
    web_adapter.research = AsyncMock(
        return_value=WebResearchResult(
            report="联网调研综合报告内容",
            sources=[WebSource(url="https://example.com", summary="ref")],
        )
    )
    ctx = _make_execute_context(session, task_id)
    ctx.web_adapter = web_adapter

    state = {
        "task_id": task_id,
        "goal": "对比 RAG 框架",
        "repo_urls": ["https://github.com/owner/repo-a"],
        "paper_urls": [],
        "permissions": {"allow_web_search": True},
    }

    await paper_research(state)

    with Session(engine) as session:
        seeds = ReportSectionSeedRepository(session).list_by_task_and_section(
            task_id, "paper_supplement"
        )
    assert seeds
    narrative = seeds[0].narrative_seed
    assert "联网调研摘要" in narrative
    assert "联网调研综合报告内容" in narrative

    clear_context(task_id)


@pytest.mark.asyncio
async def test_paper_research_no_doc_paths_creates_pending_evidence(engine) -> None:
    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_task(session, task_id)
        ctx = _make_execute_context(session, task_id)

    state = {
        "task_id": task_id,
        "goal": "对比 RAG 框架",
        "repo_urls": [],
        "paper_urls": ["https://arxiv.org/abs/9999.99999"],
        "permissions": {"allow_web_search": False},
    }

    await paper_research(state)

    with Session(engine) as session:
        seeds = ReportSectionSeedRepository(session).list_by_task_and_section(
            task_id, "paper_supplement"
        )
    assert seeds
    sd = seeds[0].structured_data or {}
    materials = sd.get("materials", [])
    # 应该至少有一个 pending material
    pending = [m for m in materials if m.get("material_type") == "unverified_reference"]
    assert len(pending) >= 1

    clear_context(task_id)


@pytest.mark.asyncio
async def test_paper_research_all_questions_failed_writes_warning(engine) -> None:
    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_task(session, task_id)

    # 构造一个所有 question 都抛异常的 paper_adapter
    paper_adapter = MagicMock()
    paper_adapter.query_papers = AsyncMock(side_effect=PaperResearchError("all down"))
    ctx = _make_execute_context(session, task_id, paper_adapter=paper_adapter)

    state = {
        "task_id": task_id,
        "goal": "对比 RAG 框架",
        "repo_urls": [],
        "paper_urls": ["https://arxiv.org/abs/9999.99999"],
        "permissions": {"allow_web_search": False},
    }

    await paper_research(state)

    with Session(engine) as session:
        seeds = ReportSectionSeedRepository(session).list_by_task_and_section(
            task_id, "paper_supplement"
        )
    assert seeds
    sd = seeds[0].structured_data or {}
    answers = sd.get("paperqa_answers", [])
    assert all(a.get("failed") for a in answers)
    assert seeds[0].warnings
    assert any("所有" in w and "失败" in w for w in seeds[0].warnings)

    clear_context(task_id)


def test_paper_research_node_does_not_select_embedding_endpoint() -> None:
    import inspect
    from pathlib import Path

    import mo_api.workflows.nodes.paper_research as paper_node

    text = Path(paper_node.__file__).read_text(encoding="utf-8")
    function_source = inspect.getsource(paper_node.paper_research)
    for src in (text, function_source):
        assert "base_url" not in src
        assert "text-embedding" not in src
        assert "openai:" not in src
        assert "dashscope:" not in src
        assert 'os.environ["EMBEDDING"]' not in src
        assert "EMBEDDING =" not in src
        assert "resolve_role" not in src


@pytest.mark.asyncio
async def test_partial_embedding_sources_bound_the_conclusion(engine) -> None:
    from mo_api.models.enums import EvidenceStrength
    from mo_api.services.report_progress import ReportProgressService

    task_id = uuid.uuid4().hex
    overclaim = "这是一份完整结论"
    usable_sources = [
        WebSource(url="https://example.com/a", summary="第一页"),
        WebSource(url="https://example.com/b", summary="第二页"),
    ]

    class _Web:
        def __init__(self) -> None:
            self.calls = 0

        async def research(self, query: str, report_type: str = "research_report"):
            self.calls += 1
            return WebResearchResult(
                report=overclaim,
                sources=usable_sources,
                fetched_pages=len(usable_sources),
                status="partial",
                diagnostic_codes=["EMBEDDING_REQUEST_FAILED"],
            )

    web = _Web()
    with Session(engine) as session:
        _seed_task(session, task_id)
        ctx = _make_execute_context(session, task_id, web_adapter=web)
        try:
            await paper_research(
                {
                    "task_id": task_id,
                    "goal": "比较三个图像仓库",
                    "permissions": {"allow_web_search": True},
                    "paper_urls": [],
                    "repo_urls": [],
                }
            )
            items = ctx.evidence_service.list_by_task(task_id)
            seeds = ReportSectionSeedRepository(session).list_by_task_and_section(
                task_id, "paper_supplement"
            )
            progress = ReportProgressService(session).get(task_id)
        finally:
            clear_context(task_id)

    assert web.calls == 1
    assert seeds
    data = seeds[0].structured_data or {}
    assert data.get("web_research_status") == "partial"
    assert "EMBEDDING_REQUEST_FAILED" in (data.get("web_diagnostic_codes") or [])
    assert data.get("web_report") in ("", None)
    narrative = seeds[0].narrative_seed or ""
    assert overclaim not in narrative
    assert "结论不能超过这些已返回来源" in narrative
    urls = {item.source_uri for item in items}
    assert "https://example.com/a" in urls
    assert "https://example.com/b" in urls
    assert any(item.strength is EvidenceStrength.MEDIUM for item in items)
    assert any(item.source_uri == "web_research_partial" for item in items)
    assert progress.literature_note == (
        "已保留返回的来源，但嵌入未完成，结论不能超过这些来源。"
    )


@pytest.mark.asyncio
async def test_unverified_context_partial_does_not_claim_embedding_failure(engine) -> None:
    from mo_api.models.enums import EvidenceStrength
    from mo_api.services.report_progress import ReportProgressService

    task_id = uuid.uuid4().hex
    usable_sources = [
        WebSource(url="https://example.com/a", summary="第一页"),
        WebSource(url="https://example.com/b", summary="第二页"),
    ]

    class _Web:
        async def research(self, query: str, report_type: str = "research_report"):
            return WebResearchResult(
                report="不应当成已核实正文",
                sources=usable_sources,
                fetched_pages=len(usable_sources),
                status="partial",
                diagnostic_codes=["WEB_RESEARCH_CONTEXT_UNVERIFIED"],
            )

    web = _Web()
    with Session(engine) as session:
        _seed_task(session, task_id)
        ctx = _make_execute_context(session, task_id, web_adapter=web)
        try:
            await paper_research(
                {
                    "task_id": task_id,
                    "goal": "比较三个图像仓库",
                    "permissions": {"allow_web_search": True},
                    "paper_urls": [],
                    "repo_urls": [],
                }
            )
            items = ctx.evidence_service.list_by_task(task_id)
            seeds = ReportSectionSeedRepository(session).list_by_task_and_section(
                task_id, "paper_supplement"
            )
            progress = ReportProgressService(session).get(task_id)
        finally:
            clear_context(task_id)

    assert seeds
    data = seeds[0].structured_data or {}
    assert data.get("web_diagnostic_codes") == ["WEB_RESEARCH_CONTEXT_UNVERIFIED"]
    narrative = seeds[0].narrative_seed or ""
    assert "联网调研返回了来源，但检索正文未能核实。结论不能超过这些已返回来源。" in narrative
    assert "嵌入未完成" not in narrative
    partial = [item for item in items if item.source_uri == "web_research_partial"]
    assert len(partial) == 1
    assert partial[0].locator == "web_research_context_unverified"
    assert any(item.strength is EvidenceStrength.MEDIUM for item in items)
    assert progress.literature_note == (
        "已返回来源，但检索正文未能核实。结论不能超过这些已返回来源。"
    )


@pytest.mark.asyncio
async def test_paper_scout_not_called_when_disabled(engine, monkeypatch) -> None:
    from mo_api.config import Settings

    calls: list[dict] = []

    async def _scout(**kwargs):
        calls.append(kwargs)
        raise AssertionError("run_paper_scout should stay idle when paper scout is off")

    monkeypatch.setattr("mo_api.services.papers.run.run_paper_scout", _scout)
    monkeypatch.setattr(
        "mo_api.config.get_settings",
        lambda: Settings(_env_file=None, paper_scout=False),
    )
    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_task(session, task_id)
        _make_execute_context(session, task_id)

    result = await paper_research(
        {
            "task_id": task_id,
            "goal": "对比 RAG 框架",
            "repo_urls": ["https://github.com/owner/repo-a"],
            "paper_urls": [],
            "permissions": {"allow_web_search": False},
        }
    )
    assert calls == []
    assert isinstance(result["evidence_items"], list)
    clear_context(task_id)


# ── 真实 PaperQAAdapter 路径：先下载论文，再按页引用登记证据 ─────────────


@pytest.mark.asyncio
async def test_real_adapter_materializes_papers_and_records_cited_evidence(engine, monkeypatch, tmp_path) -> None:
    from mo_api.adapters.paper_research.paperqa_adapter import PaperQAAdapter
    from mo_api.services.papers import materialize as mat

    paper_url = "https://arxiv.org/abs/1603.09320"
    bad_url = "https://example.org/paywalled"
    pdf = tmp_path / "hnsw.pdf"
    pdf.write_bytes(b"%PDF-1.4 demo")

    async def fake_materialize(urls, *, cache_dir, fetch=None):
        assert urls == [paper_url, bad_url]
        return (
            [
                mat.MaterializedPaper(
                    source_url=paper_url,
                    path=str(pdf),
                    docname="Malkov2016",
                    citation="Malkov & Yashunin 2016",
                    title="HNSW",
                    content_hash="h1",
                )
            ],
            [mat.MaterializeFailure(bad_url, "PAPER_NOT_FULLTEXT", "该链接没有返回论文 PDF")],
        )

    monkeypatch.setattr(mat, "materialize_papers", fake_materialize)
    seen_papers: list = []

    class _Adapter(PaperQAAdapter):
        async def query_papers(self, doc_paths, question, *, task_id, papers=None):
            seen_papers.append(papers)
            return PaperAnswer(
                answer="M 的合理范围是 5–48（Malkov2016 第6页）。",
                contexts=[
                    PaperContext(
                        text="A reasonable range of M is from 5 to 48.",
                        source_name=paper_url,
                        locator="Malkov2016 · 第 6 页",
                        summary="M 的合理范围是 5 到 48。",
                        quote="A reasonable range of M is from 5 to 48.",
                        pages="6",
                        docname="Malkov2016",
                        chunk_name="Malkov2016 pages 6-6",
                    )
                ],
            )

    task_id = uuid.uuid4().hex
    with Session(engine) as session:
        _seed_task(session, task_id)
        gateway = _FakeModelGateway('{"material_type":"official_repo_paper","relationship_clear":true}')
        _make_execute_context(session, task_id, paper_adapter=_Adapter(model_gateway=object()), model_gateway=gateway)

    await paper_research(
        {
            "task_id": task_id,
            "goal": "理解 hnswlib",
            "repo_urls": ["https://github.com/nmslib/hnswlib"],
            "paper_urls": [paper_url, bad_url],
            "permissions": {"allow_web_search": False},
        }
    )

    assert seen_papers and all(p and p[0].docname == "Malkov2016" for p in seen_papers)
    # One classification per paper, not one per context and question.
    assert gateway.recipe_ids.count("paper.classify_material") == 1
    with Session(engine) as session:
        items = EvidenceService(session).list_by_task(task_id)
        seed = ReportSectionSeedRepository(session).list_by_task_and_section(task_id, "paper_supplement")[0]
    cited = [i for i in items if i.locator == "Malkov2016 · 第 6 页"]
    assert len(cited) == 1  # the same chunk across questions is one evidence row
    assert cited[0].paper_scoped and cited[0].paper_role == "original"
    assert cited[0].repo_url == "https://github.com/nmslib/hnswlib"
    assert "> A reasonable range of M" in cited[0].quote_or_summary
    failed = [i for i in items if i.locator == "paper_download_failed"]
    assert len(failed) == 1 and failed[0].source_uri == bad_url
    answers = seed.structured_data["paperqa_answers"]
    assert answers and all(a["citations"] == {"Malkov2016 · 第 6 页": cited[0].id} for a in answers)
    clear_context(task_id)
