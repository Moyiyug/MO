"""共享测试 fixture。

为每个测试构造隔离的临时 SQLite，并覆盖 get_session 依赖，
避免污染 runtime/ 真实数据库；提供 httpx 异步 client。
"""

from __future__ import annotations

import json
import re
import sqlite3

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from langgraph.checkpoint.sqlite import SqliteSaver
from sqlmodel import Session, SQLModel, create_engine

from mo_api.main import app
from mo_api.storage import tables as _tables  # noqa: F401  确保表注册
from mo_api.storage.db import get_session
from mo_api.workflows.graph import build_plan_graph
from mo_api.workflows.execute_graph import build_execute_graph, reset_execute_graph_cache, set_execute_graph


def _reject_pure_unit_infrastructure(*_args, **_kwargs):
    pytest.fail("pure_unit tests cannot access databases or workflows", pytrace=False)


def _code_understanding_payload(content: str) -> str:
    """Legacy object schema, or one repositories array when the prompt is v2."""
    if '"repositories"' in content and "\n## repo " in content:
        urls = re.findall(r"(?m)^## repo (\S+)\s*$", content)
        return json.dumps(
            {
                "repositories": [
                    {
                        "repo_url": url,
                        "core_modules": ["main.py"],
                        "execution_path": "main -> run",
                    }
                    for url in urls
                ]
            }
        )
    return '{"core_modules":["main.py"], "execution_path":"main -> run"}'


@pytest.fixture
def engine(tmp_path):
    db_path = tmp_path / "test.db"
    eng = create_engine(
        f"sqlite:///{db_path}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(eng)
    try:
        yield eng
    finally:
        from mo_api.services.plan_generation import get_plan_generation_registry

        # a background plan run (Agent create_task) must not outlive its database
        get_plan_generation_registry().wait_all(30)
        eng.dispose()


@pytest.fixture
def plan_graph(tmp_path, monkeypatch):
    """隔离的 LangGraph checkpointer（临时 SQLite）。"""
    db_path = tmp_path / "checkpoints.db"
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    saver = SqliteSaver(conn)
    saver.setup()
    graph = build_plan_graph(saver)
    monkeypatch.setattr("mo_api.workflows.graph.get_plan_graph", lambda: graph)
    monkeypatch.setattr("mo_api.routers.plans.get_plan_graph", lambda: graph)
    # PlanService(session) without a graph (Agent facade) must not reach the runtime checkpoint DB.
    monkeypatch.setattr("mo_api.services.plan_service.get_plan_graph", lambda: graph)
    try:
        yield graph
    finally:
        from mo_api.services.plan_generation import get_plan_generation_registry

        get_plan_generation_registry().wait_all(30)
        conn.close()


@pytest.fixture
def execute_graph(tmp_path, monkeypatch):
    """隔离的 ExecuteMode LangGraph（MemorySaver，支持 ainvoke + async 节点）。"""
    from langgraph.checkpoint.memory import MemorySaver

    graph = build_execute_graph(MemorySaver())
    set_execute_graph(graph)

    async def _ensure():
        return graph

    monkeypatch.setattr(
        "mo_api.workflows.execute_graph.ensure_execute_graph",
        _ensure,
    )
    monkeypatch.setattr(
        "mo_api.services.execution_service.ensure_execute_graph",
        _ensure,
    )
    try:
        yield graph
    finally:
        reset_execute_graph_cache()


@pytest.fixture(autouse=True)
def _isolate_network_trust_env(monkeypatch):
    """Host env (e.g. a dev box exporting NOTEBOOK_URL_TRUST_FAKE_IP=true for a TUN proxy)
    must not change network-trust defaults inside tests."""
    from mo_api.config import get_settings

    for name in ("NOTEBOOK_URL_TRUST_FAKE_IP", "WEB_RESEARCH_ALLOW_PRIVATE_URLS"):
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def plan_generation_registry(tmp_path, monkeypatch, request):
    """Background plan runs (Agent create_task / plan page ensure) end inside their test, and
    a PlanService built without a graph never touches the runtime checkpoint DB."""
    from mo_api.services.plan_generation import get_plan_generation_registry

    registry = get_plan_generation_registry()
    registry.clear()
    built: dict[str, object] = {}
    conns: list[sqlite3.Connection] = []

    pure_unit = request.node.get_closest_marker("pure_unit") is not None

    def _isolated_plan_graph():
        if pure_unit:
            _reject_pure_unit_infrastructure()
        if "graph" not in built:
            conn = sqlite3.connect(str(tmp_path / "plan-checkpoints-auto.db"), check_same_thread=False)
            conns.append(conn)
            saver = SqliteSaver(conn)
            saver.setup()
            built["graph"] = build_plan_graph(saver)
        return built["graph"]

    monkeypatch.setattr("mo_api.services.plan_service.get_plan_graph", _isolated_plan_graph)
    if pure_unit:
        monkeypatch.setattr("mo_api.workflows.graph.get_plan_graph", _reject_pure_unit_infrastructure)
        monkeypatch.setattr("mo_api.routers.plans.get_plan_graph", _reject_pure_unit_infrastructure)
    yield registry
    registry.wait_all(30)
    registry.clear()
    for conn in conns:
        conn.close()


@pytest.fixture(autouse=True)
def execute_graph_patch(request, monkeypatch):
    """只在需要工作流的测试环境中建立隔离 ExecuteGraph。"""
    if request.node.get_closest_marker("pure_unit") is not None:
        monkeypatch.setattr("mo_api.workflows.execute_graph.get_execute_graph", _reject_pure_unit_infrastructure)
        monkeypatch.setattr("mo_api.workflows.execute_graph.ensure_execute_graph", _reject_pure_unit_infrastructure)
        monkeypatch.setattr("mo_api.services.execution_service.ensure_execute_graph", _reject_pure_unit_infrastructure)
        return
    return request.getfixturevalue("execute_graph")


@pytest.fixture(autouse=True)
def mock_execute_dependencies(monkeypatch, request, tmp_path):
    """Mock 仓库摄取与模型调用，避免真实联网/扣费。"""
    module = request.node.module.__name__
    live_model = request.node.get_closest_marker("live_model") is not None
    live_task_flow = module.endswith("test_task_to_report_live_model")
    if live_task_flow:
        # The explicitly enabled project-level acceptance lane must exercise
        # production adapters.  Keep only runtime indexes isolated so a live
        # run cannot pollute the developer's normal MO workspace.
        from mo_api.config import get_settings

        live_settings = get_settings().model_copy(
            update={
                "chroma_index_dir": str(tmp_path / "chroma"),
                "paper_index_dir": str(tmp_path / "paper_idx"),
                "repo_discovery_max_candidates": 8,
                "repo_discovery_per_query": 2,
                "repo_ingest_max_bytes": 12_000_000,
                "repo_ingest_include_patterns": (
                    "README.md,README.rst,pyproject.toml,"
                    "libs/core/langchain_core/**/*.py,"
                    "haystack/core/**/*.py,haystack/components/**/*.py"
                ),
            }
        )
        monkeypatch.setattr(
            "mo_api.storage.vector_store.get_settings",
            lambda: live_settings,
        )
        monkeypatch.setattr(
            "mo_api.services.execution_service.get_settings",
            lambda: live_settings,
        )
        monkeypatch.setattr(
            "mo_api.adapters.repo_ingest.gitingest_adapter.get_settings",
            lambda: live_settings,
        )
        monkeypatch.setattr(
            "mo_api.workflows.nodes.repo_discovery.get_settings",
            lambda: live_settings,
        )
        monkeypatch.setattr(
            "mo_api.adapters.repo_discovery.github_search_adapter.get_settings",
            lambda: live_settings,
        )
        yield
        return
    if module.endswith("test_repo_ingest_adapter") or module.endswith(
        "test_repo_ingest_failure"
    ) or module.endswith("test_model_gateway") or module.endswith(
        "test_paperqa_adapter"
    ) or module.endswith(
        "test_paperqa_real"
    ) or module.endswith("test_gpt_researcher_adapter"):
        yield
        return

    from mo_api.models.repo import RepoDigest

    class _FakeProfile:
        id = "fake"
        api_key_env = "FAKE_API_KEY"

    class _FakeGateway:
        allow_legacy_reader_fallback = True

        def __init__(self) -> None:
            self.recipe_ids: list[str] = []

        def select(self, **kwargs):
            return _FakeProfile()

        def resolve_role(self, role):
            return _FakeProfile()

        async def complete_recipe(self, recipe_id, messages, **kwargs):
            self.recipe_ids.append(recipe_id)
            return await self.complete(None, messages, **kwargs)

        async def complete(self, profile, messages, **kwargs):
            content = messages[0]["content"]
            if '"repositories"' in content and "\n## repo " in content:
                return _code_understanding_payload(content)
            if "core_modules" in content:
                return '{"core_modules":["main.py"], "execution_path":"main -> run"}'
            if "MO 报告章节编辑器" in content:
                return (
                    '{"summary":"摘要","reader_markdown":"润色后的正文","warnings":[]}'
                )
            if "MO 最终报告编辑器" in content:
                return (
                    "# MO 深度调研报告\n\n"
                    "## 结论先行\n\n"
                    "基于对候选仓库的深入分析、资料调研和对比矩阵的评估，本次研究的核心判断是："
                    "候选方案在技术路线、工程成熟度和适用场景上各有侧重，暂无可无脑推荐的单一最优方案。"
                    "用户需结合具体场景需求和资源条件做出最终选型判断，本报告仅提供基于当前证据的综合分析。\n\n"
                    "## 为什么是这个判断\n\n"
                    "此判断基于以下几个方面的证据和分析：首先，仓库分析与代码结构解读揭示了各方案的核心抽象和架构模式；"
                    "其次，PaperQA 资料调研提供了学术界和工程界对这些框架的定位与评价；"
                    "最后，多维度对比矩阵对复现性、文档完整度、研究价值、工程契合度和可扩展性进行了系统评估。"
                    "虽然静态评估提供了较为全面的分析基础，但由于缺少实际运行日志，复现相关的结论仅属于静态推断，"
                    "不应被理解为实测验证结果。\n\n"
                    "## 候选方案如何理解\n\n"
                    "各候选方案在核心抽象、技术栈选择和目标场景方面存在明显差异。"
                    "通过仓库档案分析，每个方案都有其独特的设计哲学和适用边界，"
                    "不存在放之四海皆准的统一方案。用户需要结合自身的技术栈偏好、团队经验和项目需求来理解这些差异。\n\n"
                    "## 关键权衡\n\n"
                    "在选择方案时需要重点关注以下权衡：工程成熟度与前沿创新的平衡、"
                    "文档完整度与社区活跃度的关系、复现难易度与技术复杂度的矛盾、"
                    "以及特定场景优化与通用性的取舍。没有完美的方案，只有更适合当前需求的方案。\n\n"
                    "## 不确定性与边界\n\n"
                    "本次研究存在以下不确定性和边界：复现评估均为静态分析，未经实际运行验证；"
                    "部分证据为弱证据或模型推断，需要人工审核确认；"
                    "对比矩阵的权重设置可能影响最终排名，建议用户根据自身场景调整权重后重新评估；"
                    "调研无法覆盖所有边缘场景和最新版本变化，结论具有时效性限制。\n\n"
                    "## 下一步验证路线\n\n"
                    "建议的后续验证步骤包括：对排名靠前的仓库进行实际安装和冒烟测试验证；"
                    "补充弱证据相关的文档和代码验证；结合具体业务场景进行概念验证开发；"
                    "持续关注相关仓库的版本更新和社区动态。\n"
                )
            if "研究综合" in content or "research synthesis" in content.lower():
                return (
                    '{"thesis":"初步判断目标仓库方案各有侧重。",'
                    '"key_insights":["洞察1"],'
                    '"repo_interpretations":{"owner/repo-a":"已采集证据"},'
                    '"tradeoffs":["权衡1"],'
                    '"uncertainty":["不确定性1"],'
                    '"next_questions":["下一步1"],'
                    '"evidence_ids":[]}'
                )
            if "执行摘要" in content or "execution summary" in content.lower():
                return "已完成 repo_ingest 与 code_understanding 节点执行。"
            if "技术路线" in content or "technical route" in content.lower():
                return "技术路线从 main.py 入口经核心模块执行。"
            if "Score repo on dimension" in content:
                return '{"score": 0.75, "rationale": "demo comparison score"}'
            if "Classify this research material" in content:
                return (
                    '{"material_type": "official_repo_paper", '
                    '"relationship_clear": true}'
                )
            if "Score reproducibility dimension" in content:
                return (
                    '{"score": 0.72, "reason": "demo repro score", '
                    '"missing_info": []}'
                )
            if "fill_in_queries" in content or "recalled" in content:
                return (
                    '{"intent":"other","domain":"software",'
                    '"named_in_user_text":[],"recalled":[],'
                    '"fill_in_queries":["software project","github library"]}'
                )
            if "relevance" in content.lower():
                return (
                    '[{"index":0,"keep":true,"score":0.9,'
                    '"label":"software_project","reason":"on-topic"}]'
                )
            return '{"project_type":"library","entrypoints":["main.py"],"risks":[]}'

    class _FakeProfileStore:
        def has_api_key(self, profile) -> bool:
            return True

        def profile_for_role(self, role):
            return _FakeProfile()

    async def fake_ingest(self, repo_url: str, *, token: str | None = None):
        return RepoDigest(
            summary="summary",
            tree="README.md",
            content={
                "README.md": "# demo",
                "requirements.txt": "requests>=2.0",
                "LICENSE": "MIT",
            },
            source_uri=repo_url,
        )

    chroma_dir = str(tmp_path / "chroma")
    settings_stub = type(
        "S",
        (),
        {
            "chroma_index_dir": chroma_dir,
            "repo_ingest_max_bytes": 50_000_000,
            "repo_ingest_exclude_patterns": ".git,.env",
            "paper_index_dir": str(tmp_path / "paper_idx"),
            "paperqa_use_doc_details": False,
            "web_search_retriever": "",
        },
    )()

    from mo_api.adapters.paper_research import GPTResearcherAdapter, PaperQAAdapter
    from mo_api.adapters.paper_research.base import (
        PaperAnswer,
        PaperContext,
        WebResearchResult,
        WebSource,
    )

    async def fake_query_papers(self, doc_paths, question, *, task_id):
        return PaperAnswer(
            answer="demo paper answer",
            contexts=[
                PaperContext(
                    text="demo paper context",
                    source_name="paper.pdf",
                    locator="p1",
                )
            ],
        )

    async def fake_web_research(self, query, *, report_type="research_report"):
        return WebResearchResult(
            report="demo web report",
            sources=[
                WebSource(url="https://example.com/ref", summary="background ref")
            ],
        )

    # RepoDiscovery（F-015）：PlanMode 节点不得真实访问 GitHub / 调模型
    from mo_api.adapters.repo_discovery.base import RepoDiscoveryAdapter

    class _FakeDiscoveryAdapter(RepoDiscoveryAdapter):
        async def search(self, queries, *, per_query=5, limit=15):
            return []

        async def resolve_repo(self, full_name: str):
            return None

        async def search_by_name(self, brand: str, *, limit: int = 3):
            return []

        async def inspect_structure(self, full_name: str):
            return None

    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_discovery.get_repo_discovery_adapter",
        lambda: _FakeDiscoveryAdapter(),
    )
    if not live_model:
        monkeypatch.setattr(
            "mo_api.workflows.nodes.repo_discovery.get_model_gateway",
            lambda: _FakeGateway(),
        )

    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter.GitingestAdapter.ingest",
        fake_ingest,
    )
    monkeypatch.setattr(PaperQAAdapter, "query_papers", fake_query_papers)
    monkeypatch.setattr(GPTResearcherAdapter, "research", fake_web_research)
    if not live_model:
        monkeypatch.setattr(
            "mo_api.services.execution_service.get_model_gateway",
            lambda: _FakeGateway(),
        )
        monkeypatch.setattr(
            "mo_api.services.report_service.get_model_gateway",
            lambda: _FakeGateway(),
        )
        monkeypatch.setattr(
            "mo_api.adapters.model_gateway.gateway.get_model_gateway",
            lambda: _FakeGateway(),
        )
        monkeypatch.setattr(
            "mo_api.adapters.model_gateway.profiles.get_profile_store",
            lambda: _FakeProfileStore(),
        )
    monkeypatch.setattr(
        "mo_api.storage.vector_store.get_settings",
        lambda: settings_stub,
    )
    monkeypatch.setattr(
        "mo_api.services.execution_service.get_settings",
        lambda: settings_stub,
    )
    yield


_REPO_VECTOR_TEST_MODULES = frozenset(
    {
        "test_evidence_store",
        "test_repo_ingest_metrics",
        "test_repo_vector_store",
    }
)


def _is_repo_vector_ordinary_test(module_name: str) -> bool:
    short = module_name.rsplit(".", 1)[-1]
    if short in _REPO_VECTOR_TEST_MODULES:
        return True
    return short.startswith("test_repo_ingest")


_REAL_ONNX_CACHE_MODULES = {
    # These exercise the real cache lookup/loader and patch paths themselves.
    "mo_api.tests.unit.test_local_repo_embedding",
    "mo_api.tests.unit.test_repo_ingest_metrics",
}


@pytest.fixture(scope="session")
def _fake_onnx_minilm_cache(tmp_path_factory):
    from mo_api.services.repo_ingest_metrics import ONNX_MINILM_REQUIRED_FILES

    root = tmp_path_factory.mktemp("fake-chroma-onnx") / "all-MiniLM-L6-v2"
    (root / "onnx").mkdir(parents=True)
    for name in ONNX_MINILM_REQUIRED_FILES:
        (root / "onnx" / name).write_text("{}", encoding="utf-8")
    return root


@pytest.fixture(autouse=True)
def isolate_onnx_minilm_cache(request, monkeypatch, _fake_onnx_minilm_cache):
    """Do not let offline results depend on ~/.cache/chroma of the dev machine.

    Ordinary tests embed with DeterministicFakeEmbeddingFunction; the repo
    ingest node only checks that the cache *exists*. Point the default cache
    dir at a synthetic one so a fresh machine and a provisioned one behave the
    same. Tests that need "missing" still monkeypatch it themselves.
    """
    module = request.node.module.__name__
    if (
        request.node.get_closest_marker("live_model") is not None
        or module in _REAL_ONNX_CACHE_MODULES
    ):
        yield
        return
    from mo_api.services import repo_ingest_metrics

    monkeypatch.setattr(
        repo_ingest_metrics,
        "default_onnx_minilm_cache_dir",
        lambda: _fake_onnx_minilm_cache,
    )
    yield


@pytest.fixture(autouse=True)
def fake_repo_vector_embedding(request, monkeypatch):
    """Ordinary repo/vector tests use real temp Chroma + deterministic 384-d vectors."""
    module = request.node.module.__name__
    live_model = request.node.get_closest_marker("live_model") is not None
    # Every offline test that builds a TaskVectorStore without an explicit
    # embedding gets the deterministic fake; otherwise execute-flow tests
    # (comparison/report generation) silently load the real ONNX MiniLM from
    # ~/.cache/chroma and fail on a fresh machine. Only the real-loader module
    # opts out.
    if live_model or (
        module == "mo_api.tests.unit.test_local_repo_embedding"
        and not _is_repo_vector_ordinary_test(module)
    ):
        yield
        return

    from mo_api.storage.vector_store import TaskVectorStore
    from mo_api.tests.helpers.repo_ingest import DeterministicFakeEmbeddingFunction

    fake = DeterministicFakeEmbeddingFunction()
    original_init = TaskVectorStore.__init__

    def _init(
        self,
        task_id,
        persist_dir=None,
        embedding_function=None,
        *,
        plan_version=None,
        _original=original_init,
        _fake=fake,
    ):
        _original(
            self,
            task_id,
            persist_dir=persist_dir,
            embedding_function=embedding_function or _fake,
            plan_version=plan_version,
        )

    monkeypatch.setattr(TaskVectorStore, "__init__", _init)
    yield


@pytest.fixture(autouse=True)
def patch_get_engine(request, monkeypatch):
    if request.node.get_closest_marker("pure_unit") is not None:
        monkeypatch.setattr("mo_api.storage.db.get_engine", _reject_pure_unit_infrastructure)
        monkeypatch.setattr("mo_api.storage.db.create_engine", _reject_pure_unit_infrastructure)
        monkeypatch.setattr("mo_api.services.event_bus.get_engine", _reject_pure_unit_infrastructure)
        monkeypatch.setattr("mo_api.services.execution_service.get_engine", _reject_pure_unit_infrastructure)
        monkeypatch.setattr(sqlite3, "connect", _reject_pure_unit_infrastructure)
        monkeypatch.setattr(sqlite3.dbapi2, "connect", _reject_pure_unit_infrastructure)
        yield
        return

    engine = request.getfixturevalue("engine")
    from mo_api.services.conversation_service import reset_conversation_service_cache
    from mo_api.services.event_bus import reset_event_bus_cache
    from mo_api.services.execution_service import reset_execution_service_cache

    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    monkeypatch.setattr("mo_api.services.event_bus.get_engine", lambda: engine)
    monkeypatch.setattr("mo_api.services.execution_service.get_engine", lambda: engine)
    reset_event_bus_cache()
    reset_conversation_service_cache()
    reset_execution_service_cache()
    reset_execute_graph_cache()
    yield
    reset_event_bus_cache()
    reset_conversation_service_cache()
    reset_execution_service_cache()
    reset_execute_graph_cache()


@pytest_asyncio.fixture
async def client(engine, plan_graph, execute_graph):
    def _override_get_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = _override_get_session
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def created_task_id(client, valid_task_payload):
    resp = await client.post("/api/tasks", json=valid_task_payload)
    assert resp.status_code == 201
    return resp.json()["task_id"]


@pytest.fixture
def valid_task_payload() -> dict:
    return {
        "goal": "对比两个 RAG 框架的可复现性",
        "repo_urls": [
            "https://github.com/owner/repo-a",
            "https://github.com/owner/repo-b",
        ],
        "permissions": {"allow_repo_clone": True},
    }


@pytest.fixture(autouse=True)
def _offline_ls_remote(monkeypatch):
    """Offline tests must not spawn git ls-remote."""

    async def _unknown(repo_url: str):
        del repo_url
        return None

    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter._ls_remote_exists",
        _unknown,
    )


# ── 测试分层自动标记 ─────────────────────────────────────────────
# unit / integration 按目录；slow 按 slow_tests.txt 维护清单。
# 不需要在测试文件里手写 @pytest.mark.unit / integration / slow。
_TESTS_ROOT = __import__("pathlib").Path(__file__).resolve().parent


def _load_slow_ids() -> set[str]:
    path = _TESTS_ROOT / "slow_tests.txt"
    ids: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        entry = line.split("#", 1)[0].strip()
        if entry:
            ids.add(entry)
    return ids


def pytest_collection_modifyitems(config, items):
    slow_ids = _load_slow_ids()
    for item in items:
        try:
            rel = item.path.resolve().relative_to(_TESTS_ROOT).as_posix()
        except ValueError:
            continue
        layer = rel.split("/", 1)[0]
        if layer in {"unit", "integration"}:
            item.add_marker(getattr(pytest.mark, layer))
        if item.get_closest_marker("pure_unit") is not None:
            heavy_fixtures = {"engine", "plan_graph", "execute_graph"}.intersection(item.fixturenames)
            if heavy_fixtures:
                names = ", ".join(sorted(heavy_fixtures))
                raise pytest.UsageError(f"{item.nodeid}: pure_unit cannot use {names}")
        node = f"{rel}::{item.name}"
        base = f"{rel}::{item.originalname}" if getattr(item, "originalname", None) else node
        if node in slow_ids or base in slow_ids:
            item.add_marker(pytest.mark.slow)


@pytest.fixture(autouse=True)
def _report_flow_for_test(request, monkeypatch):
    """Existing report tests exercise the legacy flow; ``@pytest.mark.write_first`` opts in
    to the 2026-10-12 default (write first, cite after)."""
    from mo_api.config import get_settings

    flow = "write_first" if request.node.get_closest_marker("write_first") else "legacy"
    monkeypatch.setenv("REPORT_FLOW", flow)
    monkeypatch.setattr(get_settings(), "report_flow", flow)
    yield


@pytest.fixture(autouse=True)
def _no_paper_embedder_download(monkeypatch, request):
    """Unit tests never download the local paper embedding model (tests that need it inject their own)."""
    if "paper_embedder" in request.node.nodeid:
        return
    monkeypatch.setattr(
        "mo_api.adapters.embeddings.paper_embedder.load_paper_embedder", lambda *a, **k: None, raising=False
    )


@pytest.fixture(autouse=True)
def isolate_network_settings(monkeypatch):
    """Settings → 网络 cache is process-wide: start each test from defaults, no real DNS probe."""
    from mo_api.services import network_config

    network_config.reset_cache()
    monkeypatch.setattr(network_config, "_load_from_db", lambda: network_config.NetworkPrefs())
    monkeypatch.setattr(network_config, "_auto_fake_ip", lambda: False)
    yield
    network_config.reset_cache()


@pytest.fixture(autouse=True)
def _kernel_memory_off_by_default(monkeypatch):
    """Conversation memory (snapshot + extraction model call) is opt-in per test: scripted
    fake models would otherwise be consumed by the extraction call."""
    import os

    if "MO_KERNEL_MEMORY" not in os.environ:
        monkeypatch.setenv("MO_KERNEL_MEMORY", "0")
