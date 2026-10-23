"""GPTResearcherAdapter unit tests (PRD F-007, F-012 / GW-006)."""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import os
import sys
import types

import httpx
import pytest
from langchain_classic.retrievers.document_compressors import EmbeddingsFilter
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings

from mo_api.adapters.paper_research import GPTResearcherAdapter, PaperResearchError
from mo_api.adapters.paper_research.base import WebResearchResult, WebSource
from mo_api.adapters.paper_research.gpt_researcher_adapter import _EmbeddingCallObserver
from mo_api.models.model import ModelRole


def _fingerprint(value: str | None) -> str:
    if value is None:
        return "absent"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class _RoleProfile:
    def __init__(
        self,
        provider: str,
        model_name: str,
        api_key_env: str | None = None,
        base_url: str | None = None,
        base_url_env: str | None = None,
    ) -> None:
        self.provider = provider
        self.model_name = model_name
        self.api_key_env = api_key_env
        self.base_url = base_url
        self.base_url_env = base_url_env


class _RoleGateway:
    def __init__(
        self,
        *,
        fast: _RoleProfile,
        thinking: _RoleProfile,
        embedding: _RoleProfile | None = None,
    ) -> None:
        self.fast = fast
        self.thinking = thinking
        self.embedding = embedding or _RoleProfile("openai", "embed-slot")
        self.roles: list[object] = []

    def resolve_role(self, role):
        self.roles.append(role)
        if role == ModelRole.FAST:
            return self.fast
        if role == ModelRole.THINKING:
            return self.thinking
        if role == ModelRole.EMBEDDING:
            return self.embedding
        raise AssertionError(f"unexpected role {role!r}")


def _install_fake_researcher(monkeypatch, *, captured: dict, report: str = "web report", urls=None):
    class _FakeResearcher:
        def __init__(self, query, report_type="research_report"):
            captured["query"] = query
            captured["report_type"] = report_type
            captured["FAST_LLM"] = os.environ.get("FAST_LLM")
            captured["SMART_LLM"] = os.environ.get("SMART_LLM")
            captured["STRATEGIC_LLM"] = os.environ.get("STRATEGIC_LLM")

        async def conduct_research(self):
            return None

        async def write_report(self):
            return report

        def get_source_urls(self):
            return list(urls or [])

    fake_mod = types.ModuleType("gpt_researcher")
    fake_mod.GPTResearcher = _FakeResearcher
    memory_mod = types.ModuleType("gpt_researcher.memory")
    embeddings_mod = types.ModuleType("gpt_researcher.memory.embeddings")
    embeddings_mod._SUPPORTED_PROVIDERS = {
        "openai",
        "azure_openai",
        "dashscope",
        "custom",
        "ollama",
    }
    memory_mod.embeddings = embeddings_mod
    fake_mod.memory = memory_mod
    monkeypatch.setitem(sys.modules, "gpt_researcher", fake_mod)
    monkeypatch.setitem(sys.modules, "gpt_researcher.memory", memory_mod)
    monkeypatch.setitem(
        sys.modules, "gpt_researcher.memory.embeddings", embeddings_mod
    )
    return _FakeResearcher


@pytest.mark.asyncio
async def test_gpt_researcher_sets_llm_env_from_role_slots(monkeypatch) -> None:
    captured: dict = {}
    _install_fake_researcher(
        monkeypatch,
        captured=captured,
        urls=["https://example.com/ref"],
    )
    gateway = _RoleGateway(
        fast=_RoleProfile("deepseek", "deepseek-flash"),
        thinking=_RoleProfile("deepseek", "deepseek-v4-pro"),
    )
    adapter = GPTResearcherAdapter(model_gateway=gateway)

    result = await adapter.research("compare rag frameworks")

    assert captured["FAST_LLM"] == "deepseek:deepseek-flash"
    assert captured["SMART_LLM"] == "deepseek:deepseek-v4-pro"
    assert captured["STRATEGIC_LLM"] == "deepseek:deepseek-v4-pro"
    assert gateway.roles == [
        ModelRole.FAST,
        ModelRole.THINKING,
        ModelRole.EMBEDDING,
    ]
    assert "deepseek-v4-flash" not in captured.values()
    assert result.report == "web report"
    assert result.sources[0].url == "https://example.com/ref"


@pytest.mark.asyncio
async def test_gpt_researcher_env_strings_follow_role_slots(monkeypatch) -> None:
    captured: dict = {}
    _install_fake_researcher(monkeypatch, captured=captured)
    adapter = GPTResearcherAdapter(
        model_gateway=_RoleGateway(
            fast=_RoleProfile("moonshot", "kimi-k2.6"),
            thinking=_RoleProfile("openai", "gpt-test"),
        )
    )

    await adapter.research("q")

    assert captured["FAST_LLM"] == "moonshot:kimi-k2.6"
    assert captured["SMART_LLM"] == "openai:gpt-test"
    assert captured["STRATEGIC_LLM"] == "openai:gpt-test"


@pytest.mark.asyncio
async def test_gpt_researcher_restores_previous_llm_env(monkeypatch) -> None:
    captured: dict = {}
    _install_fake_researcher(monkeypatch, captured=captured)
    monkeypatch.setenv("FAST_LLM", "openai:gpt-4.1")
    monkeypatch.setenv("SMART_LLM", "openai:gpt-4.1")
    monkeypatch.delenv("STRATEGIC_LLM", raising=False)
    adapter = GPTResearcherAdapter(
        model_gateway=_RoleGateway(
            fast=_RoleProfile("deepseek", "deepseek-flash"),
            thinking=_RoleProfile("deepseek", "deepseek-v4-pro"),
        )
    )

    await adapter.research("q")

    assert os.environ["FAST_LLM"] == "openai:gpt-4.1"
    assert os.environ["SMART_LLM"] == "openai:gpt-4.1"
    assert "STRATEGIC_LLM" not in os.environ


@pytest.mark.asyncio
async def test_gpt_researcher_not_installed(monkeypatch) -> None:
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "gpt_researcher":
            raise ImportError("no gpt-researcher")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    adapter = GPTResearcherAdapter(
        model_gateway=_RoleGateway(
            fast=_RoleProfile("deepseek", "deepseek-flash"),
            thinking=_RoleProfile("deepseek", "deepseek-v4-pro"),
        )
    )

    with pytest.raises(PaperResearchError, match="not installed"):
        await adapter.research("q")


@pytest.mark.asyncio
async def test_gpt_researcher_sanitizes_errors(monkeypatch) -> None:
    class _BoomResearcher:
        def __init__(self, query, report_type="research_report"):
            pass

        async def conduct_research(self):
            raise RuntimeError("api_key=secret123 token=ghp_ABCDEFGH")

        async def write_report(self):
            return "unused"

    fake_mod = types.ModuleType("gpt_researcher")
    fake_mod.GPTResearcher = _BoomResearcher
    monkeypatch.setitem(sys.modules, "gpt_researcher", fake_mod)

    adapter = GPTResearcherAdapter(
        model_gateway=_RoleGateway(
            fast=_RoleProfile("deepseek", "deepseek-flash"),
            thinking=_RoleProfile("deepseek", "deepseek-v4-pro"),
        )
    )
    with pytest.raises(PaperResearchError) as exc:
        await adapter.research("q")
    assert "secret123" not in str(exc.value)
    assert "ghp_" not in str(exc.value)
    assert "[REDACTED]" in str(exc.value)


class _AsciiStdout:
    def write(self, text: str) -> int:
        str(text).encode("ascii")
        return len(text)

    def flush(self) -> None:
        return None


@pytest.mark.asyncio
async def test_unicode_log_failure_does_not_resend_a_completed_research(monkeypatch) -> None:
    calls = {"n": 0}

    class _Researcher:
        def __init__(self, query, report_type="research_report"):
            self.query = query

        async def conduct_research(self):
            calls["n"] += 1
            sys.stdout.write("研究结果：中文页面\n")
            return None

        async def write_report(self):
            return "已经返回的报告"

        def get_source_urls(self):
            return ["https://example.com/paper"]

    fake_mod = types.ModuleType("gpt_researcher")
    fake_mod.GPTResearcher = _Researcher
    monkeypatch.setitem(sys.modules, "gpt_researcher", fake_mod)
    monkeypatch.setattr(sys, "stdout", _AsciiStdout())
    adapter = GPTResearcherAdapter(
        model_gateway=_RoleGateway(
            fast=_RoleProfile("deepseek", "deepseek-flash"),
            thinking=_RoleProfile("deepseek", "deepseek-v4-pro"),
        )
    )

    result = await adapter.research("compare image models")

    assert calls["n"] == 1
    assert result.report == "已经返回的报告"
    assert result.sources[0].url == "https://example.com/paper"


@pytest.mark.asyncio
async def test_research_failure_is_not_reported_as_a_completed_call(monkeypatch) -> None:
    calls = {"n": 0}

    class _Researcher:
        def __init__(self, query, report_type="research_report"):
            pass

        async def conduct_research(self):
            calls["n"] += 1
            raise RuntimeError("provider unavailable")

        async def write_report(self):
            return "should not be kept"

        def get_source_urls(self):
            return []

    fake_mod = types.ModuleType("gpt_researcher")
    fake_mod.GPTResearcher = _Researcher
    monkeypatch.setitem(sys.modules, "gpt_researcher", fake_mod)
    adapter = GPTResearcherAdapter(
        model_gateway=_RoleGateway(
            fast=_RoleProfile("deepseek", "deepseek-flash"),
            thinking=_RoleProfile("deepseek", "deepseek-v4-pro"),
        )
    )

    with pytest.raises(PaperResearchError):
        await adapter.research("q")
    assert calls["n"] == 1


@pytest.mark.asyncio
async def test_zero_fetched_pages_stay_an_evidence_gap(engine) -> None:
    from sqlmodel import Session

    from mo_api.adapters.paper_research.base import WebResearchResult
    from mo_api.models.enums import EvidenceStrength
    from mo_api.services.evidence_service import EvidenceService
    from mo_api.workflows.execute_context import ExecuteContext, clear_context, register_context
    from mo_api.workflows.nodes.paper_research import paper_research

    class _Bus:
        async def publish(self, event):
            return event

    class _Web:
        def __init__(self) -> None:
            self.calls = 0

        async def research(self, query: str, report_type: str = "research_report"):
            self.calls += 1
            return WebResearchResult(report="一段没有来源的摘要", sources=[])

    web = _Web()
    with Session(engine) as session:
        ctx = ExecuteContext(
            task_id="paper-gap",
            event_bus=_Bus(),
            evidence_service=EvidenceService(session),
            repo_adapter=object(),  # type: ignore[arg-type]
            paper_adapter=object(),  # type: ignore[arg-type]
            web_adapter=web,  # type: ignore[arg-type]
            model_gateway=object(),  # type: ignore[arg-type]
            vector_store_factory=lambda _task: object(),  # type: ignore[arg-type]
            sandbox_runner=object(),  # type: ignore[arg-type]
        )
        register_context("paper-gap", ctx)
        try:
            await paper_research(
                {
                    "task_id": "paper-gap",
                    "goal": "比较三个图像仓库",
                    "permissions": {"allow_web_search": True},
                    "paper_urls": [],
                    "repo_urls": [],
                }
            )
            items = ctx.evidence_service.list_by_task("paper-gap")
        finally:
            clear_context("paper-gap")

    assert web.calls == 1
    assert items
    assert all(item.strength is EvidenceStrength.MISSING for item in items)
    text = " ".join(item.quote_or_summary for item in items)
    assert "可引用" in text
    assert "充分" not in text


@pytest.mark.asyncio
async def test_fetched_pages_remain_citable_evidence(engine) -> None:
    from sqlmodel import Session

    from mo_api.adapters.paper_research.base import WebResearchResult, WebSource
    from mo_api.models.enums import EvidenceStrength
    from mo_api.services.evidence_service import EvidenceService
    from mo_api.workflows.execute_context import ExecuteContext, clear_context, register_context
    from mo_api.workflows.nodes.paper_research import paper_research

    class _Bus:
        async def publish(self, event):
            return event

    class _Web:
        async def research(self, query: str, report_type: str = "research_report"):
            return WebResearchResult(
                report="有来源的摘要",
                sources=[WebSource(url="https://example.com/paper", summary="一页论文")],
            )

    with Session(engine) as session:
        ctx = ExecuteContext(
            task_id="paper-page",
            event_bus=_Bus(),
            evidence_service=EvidenceService(session),
            repo_adapter=object(),  # type: ignore[arg-type]
            paper_adapter=object(),  # type: ignore[arg-type]
            web_adapter=_Web(),  # type: ignore[arg-type]
            model_gateway=object(),  # type: ignore[arg-type]
            vector_store_factory=lambda _task: object(),  # type: ignore[arg-type]
            sandbox_runner=object(),  # type: ignore[arg-type]
        )
        register_context("paper-page", ctx)
        try:
            await paper_research(
                {
                    "task_id": "paper-page",
                    "goal": "比较三个图像仓库",
                    "permissions": {"allow_web_search": True},
                    "paper_urls": [],
                    "repo_urls": [],
                }
            )
            items = ctx.evidence_service.list_by_task("paper-page")
        finally:
            clear_context("paper-page")

    assert any(item.strength is EvidenceStrength.MEDIUM for item in items)
    assert any(item.source_uri == "https://example.com/paper" for item in items)


def test_gpt_researcher_request_path_has_no_hardcoded_flash_alias() -> None:
    src = inspect.getsource(GPTResearcherAdapter)
    assert "deepseek-v4-flash" not in src
    assert "deepseek:deepseek-v4" not in src
    assert "text-embedding-3-small" not in src
    assert "text-embedding-3-large" not in src
    assert "text-embedding-v1" not in src


def _install_embedding_module(monkeypatch, researcher_cls) -> None:
    fake_mod = types.ModuleType("gpt_researcher")
    fake_mod.GPTResearcher = researcher_cls
    memory_mod = types.ModuleType("gpt_researcher.memory")
    embeddings_mod = types.ModuleType("gpt_researcher.memory.embeddings")
    embeddings_mod._SUPPORTED_PROVIDERS = {
        "openai",
        "azure_openai",
        "dashscope",
        "custom",
        "ollama",
    }
    memory_mod.embeddings = embeddings_mod
    fake_mod.memory = memory_mod
    monkeypatch.setitem(sys.modules, "gpt_researcher", fake_mod)
    monkeypatch.setitem(sys.modules, "gpt_researcher.memory", memory_mod)
    monkeypatch.setitem(sys.modules, "gpt_researcher.memory.embeddings", embeddings_mod)


def _llm_gateway(embedding: _RoleProfile) -> _RoleGateway:
    gateway = _RoleGateway(
        fast=_RoleProfile("deepseek", "deepseek-flash"),
        thinking=_RoleProfile("deepseek", "deepseek-v4-pro"),
    )
    gateway.embedding = embedding

    def resolve_role(role):
        gateway.roles.append(role)
        if role == ModelRole.FAST:
            return gateway.fast
        if role == ModelRole.THINKING:
            return gateway.thinking
        if role == ModelRole.EMBEDDING:
            return gateway.embedding
        raise AssertionError(f"unexpected role {role!r}")

    gateway.resolve_role = resolve_role
    return gateway


def test_empty_web_result_is_not_complete() -> None:
    empty = WebResearchResult(report="一段没有来源的摘要", sources=[])
    assert empty.status == "failed"
    coerced = WebResearchResult(report="x", sources=[], status="partial")
    assert coerced.status == "failed"
    kept = WebResearchResult(
        report="",
        sources=[WebSource(url="https://example.com/a", summary="kept")],
        status="partial",
        diagnostic_codes=["EMBEDDING_REQUEST_FAILED"],
    )
    assert kept.status == "partial"
    assert kept.sources[0].url == "https://example.com/a"


@pytest.mark.asyncio
async def test_embedding_profile_is_mapped_without_a_default_model(monkeypatch) -> None:
    captured: dict = {}

    class _Researcher:
        def __init__(self, query, report_type="research_report"):
            captured["embedding_mapped"] = (
                os.environ.get("EMBEDDING") == "dashscope:slot-model"
            )
            captured["key_mapped"] = os.environ.get("DASHSCOPE_API_KEY") == "unit-test-key"
            captured["base_left_alone"] = "OPENAI_BASE_URL" not in os.environ

        async def conduct_research(self):
            return "context"

        async def write_report(self):
            return "web report"

        def get_source_urls(self):
            return ["https://example.com/ref"]

    _install_embedding_module(monkeypatch, _Researcher)
    monkeypatch.setenv("QWEN_API_KEY", "unit-test-key")
    monkeypatch.delenv("EMBEDDING", raising=False)
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    adapter = GPTResearcherAdapter(
        model_gateway=_llm_gateway(
            _RoleProfile(
                "dashscope",
                "slot-model",
                api_key_env="QWEN_API_KEY",
                base_url_env="QWEN_BASE_URL",
            )
        )
    )

    result = await adapter.research("compare image models")

    assert captured["embedding_mapped"] is True
    assert captured["key_mapped"] is True
    assert captured["base_left_alone"] is True
    assert _fingerprint(os.environ.get("DASHSCOPE_API_KEY")) == "absent"
    assert _fingerprint(os.environ.get("EMBEDDING")) == "absent"
    assert result.status == "complete"
    assert "unit-test-key" not in result.model_dump_json()
    assert "EMBEDDING_REQUEST_FAILED" not in result.diagnostic_codes


@pytest.mark.asyncio
async def test_unsupported_embedding_protocol_fails_before_research(monkeypatch) -> None:
    calls = {"n": 0}
    before_embedding = _fingerprint(os.environ.get("EMBEDDING"))

    class _Researcher:
        def __init__(self, query, report_type="research_report"):
            calls["n"] += 1

        async def conduct_research(self):
            calls["n"] += 1
            return None

        async def write_report(self):
            return "unused"

        def get_source_urls(self):
            return []

    _install_embedding_module(monkeypatch, _Researcher)
    adapter = GPTResearcherAdapter(
        model_gateway=_llm_gateway(_RoleProfile("deepseek", "deepseek-embed"))
    )

    with pytest.raises(PaperResearchError, match="EMBEDDING_PROTOCOL_UNSUPPORTED"):
        await adapter.research("q")

    assert calls["n"] == 0
    assert _fingerprint(os.environ.get("EMBEDDING")) == before_embedding


@pytest.mark.asyncio
async def test_custom_embedding_without_endpoint_fails_before_research(monkeypatch) -> None:
    calls = {"n": 0}

    class _Researcher:
        def __init__(self, query, report_type="research_report"):
            calls["n"] += 1

        async def conduct_research(self):
            calls["n"] += 1
            return None

        async def write_report(self):
            return "unused"

    _install_embedding_module(monkeypatch, _Researcher)
    adapter = GPTResearcherAdapter(
        model_gateway=_llm_gateway(_RoleProfile("custom", "local-embed"))
    )

    with pytest.raises(PaperResearchError, match="EMBEDDING_PROTOCOL_UNSUPPORTED"):
        await adapter.research("q")
    assert calls["n"] == 0


def _http_404() -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://embedding.invalid/v1/embeddings")
    response = httpx.Response(404, request=request)
    return httpx.HTTPStatusError("missing", request=request, response=response)


class _EmbeddingMemory:
    def __init__(self) -> None:
        self._embeddings = self._Client()

    class _Client:
        def embed_documents(self, texts):
            raise _http_404()

        def embed_query(self, text):
            raise _http_404()

    def get_embeddings(self):
        return self._embeddings


@pytest.mark.asyncio
async def test_embedding_404_keeps_partial_sources_without_resend(monkeypatch) -> None:
    calls = {"research": 0, "write": 0}
    usable_urls = ["https://example.com/a", "https://example.com/b"]
    usable_sources = [
        WebSource(url=url, summary=f"Web source: {url}") for url in usable_urls
    ]

    class _Researcher:
        def __init__(self, query, report_type="research_report"):
            self.memory = _EmbeddingMemory()
            self._urls: list[str] = []

        async def conduct_research(self):
            calls["research"] += 1
            self._urls = list(usable_urls)
            try:
                self.memory.get_embeddings().embed_documents(["page"])
            except Exception:
                return []
            return ["context"]

        async def write_report(self):
            calls["write"] += 1
            return "这是一份完整结论"

        def get_source_urls(self):
            return list(self._urls)

        def get_research_context(self):
            return []

    _install_embedding_module(monkeypatch, _Researcher)
    adapter = GPTResearcherAdapter(
        model_gateway=_llm_gateway(_RoleProfile("dashscope", "slot-model"))
    )

    result = await adapter.research("compare image models")

    assert calls["research"] == 1
    assert calls["write"] == 0
    assert result.status == "partial"
    assert result.sources == usable_sources
    assert "EMBEDDING_REQUEST_FAILED" in result.diagnostic_codes
    assert "这是一份完整结论" not in result.report


@pytest.mark.asyncio
async def test_embedding_404_with_zero_sources_stays_failed(monkeypatch) -> None:
    calls = {"research": 0, "write": 0}

    class _Researcher:
        def __init__(self, query, report_type="research_report"):
            self.memory = _EmbeddingMemory()

        async def conduct_research(self):
            calls["research"] += 1
            try:
                self.memory.get_embeddings().embed_documents(["page"])
            except Exception:
                return []
            return []

        async def write_report(self):
            calls["write"] += 1
            return "不应保留的摘要"

        def get_source_urls(self):
            return []

        def get_research_context(self):
            return []

    _install_embedding_module(monkeypatch, _Researcher)
    adapter = GPTResearcherAdapter(
        model_gateway=_llm_gateway(_RoleProfile("dashscope", "slot-model"))
    )

    result = await adapter.research("q")

    assert calls["research"] == 1
    assert calls["write"] == 0
    assert result.status == "failed"
    assert result.sources == []
    assert "EMBEDDING_REQUEST_FAILED" in result.diagnostic_codes


@pytest.mark.asyncio
async def test_log_encoding_failure_keeps_one_completed_result(monkeypatch) -> None:
    calls = {"n": 0}

    class _Researcher:
        def __init__(self, query, report_type="research_report"):
            self.query = query

        async def conduct_research(self):
            calls["n"] += 1
            sys.stdout.write("研究结果：中文页面\n")
            return "context"

        async def write_report(self):
            return "已经返回的报告"

        def get_source_urls(self):
            return ["https://example.com/paper"]

    _install_embedding_module(monkeypatch, _Researcher)
    monkeypatch.setattr(sys, "stdout", _AsciiStdout())
    adapter = GPTResearcherAdapter(
        model_gateway=_llm_gateway(_RoleProfile("dashscope", "slot-model"))
    )

    result = await adapter.research("compare image models")

    assert calls["n"] == 1
    assert result.status == "complete"
    assert result.sources[0].url == "https://example.com/paper"
    assert "LOG_ENCODING_FAILED" in result.diagnostic_codes
    assert "EMBEDDING_REQUEST_FAILED" not in result.diagnostic_codes


class _FailingEmbeddings(Embeddings):
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        raise _http_404()

    def embed_query(self, text: str) -> list[float]:
        raise _http_404()


def test_installed_embeddings_filter_accepts_observer() -> None:
    observer = _EmbeddingCallObserver(_FailingEmbeddings())
    assert isinstance(observer, Embeddings)
    compressor = EmbeddingsFilter(embeddings=observer, similarity_threshold=0.8)
    with pytest.raises(httpx.HTTPStatusError):
        compressor.compress_documents([Document(page_content="page text")], "query")
    assert observer.failed is True


@pytest.mark.asyncio
async def test_filter_failure_inside_conduct_research_is_embedding_partial(
    monkeypatch,
) -> None:
    calls = {"research": 0, "write": 0}
    usable_urls = ["https://example.com/a", "https://example.com/b"]
    usable_sources = [
        WebSource(url=url, summary=f"Web source: {url}") for url in usable_urls
    ]

    class _Memory:
        def __init__(self) -> None:
            self._embeddings = _FailingEmbeddings()

        def get_embeddings(self):
            return self._embeddings

    class _Researcher:
        def __init__(self, query, report_type="research_report"):
            self.memory = _Memory()
            self._urls: list[str] = []

        async def conduct_research(self):
            calls["research"] += 1
            self._urls = list(usable_urls)
            try:
                EmbeddingsFilter(
                    embeddings=self.memory.get_embeddings(),
                    similarity_threshold=0.8,
                ).compress_documents([Document(page_content="page text")], "query")
            except Exception:
                return
            return ["context"]

        async def write_report(self):
            calls["write"] += 1
            return "这是一份完整结论"

        def get_source_urls(self):
            return list(self._urls)

        def get_research_context(self):
            return ""

    _install_embedding_module(monkeypatch, _Researcher)
    adapter = GPTResearcherAdapter(
        model_gateway=_llm_gateway(_RoleProfile("dashscope", "slot-model"))
    )

    result = await adapter.research("compare image models")

    assert calls["research"] == 1
    assert calls["write"] == 0
    assert result.status == "partial"
    assert result.sources == usable_sources
    assert "EMBEDDING_REQUEST_FAILED" in result.diagnostic_codes
    assert "WEB_RESEARCH_CONTEXT_UNVERIFIED" not in result.diagnostic_codes


@pytest.mark.asyncio
async def test_overlapping_research_serializes_env_swap(monkeypatch) -> None:
    import mo_api.adapters.paper_research.gpt_researcher_adapter as adapter_module

    order: list[str] = []
    started = asyncio.Event()
    release = asyncio.Event()
    before = dict(os.environ)
    real_swap = adapter_module._swap_env
    real_restore = adapter_module._restore_env

    def _tracking_swap(updates):
        order.append("swap")
        return real_swap(updates)

    def _tracking_restore(previous, applied=None):
        order.append("restore")
        return real_restore(previous, applied)

    monkeypatch.setattr(adapter_module, "_swap_env", _tracking_swap)
    monkeypatch.setattr(adapter_module, "_restore_env", _tracking_restore)

    class _Researcher:
        def __init__(self, query, report_type="research_report"):
            self.query = query

        async def conduct_research(self):
            if not started.is_set():
                started.set()
                await release.wait()
            return "context"

        async def write_report(self):
            return "report"

        def get_source_urls(self):
            return ["https://example.com/a"]

        def get_research_context(self):
            return "context"

    _install_embedding_module(monkeypatch, _Researcher)
    adapter = GPTResearcherAdapter(
        model_gateway=_llm_gateway(_RoleProfile("dashscope", "slot-model"))
    )
    first = asyncio.create_task(adapter.research("first"))
    second = None
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        second = asyncio.create_task(adapter.research("second"))
        for _ in range(50):
            await asyncio.sleep(0)
        assert order == ["swap"]
        assert not second.done()
    finally:
        release.set()
    if second is None:
        await first
        raise AssertionError("second research did not start")
    await asyncio.gather(first, second)

    assert order == ["swap", "restore", "swap", "restore"]
    assert dict(os.environ) == before


@pytest.mark.asyncio
async def test_dashscope_api_key_is_restored(monkeypatch) -> None:
    module = types.SimpleNamespace(api_key="before-sentinel")
    monkeypatch.setitem(sys.modules, "dashscope", module)

    class _Researcher:
        def __init__(self, query, report_type="research_report"):
            pass

        async def conduct_research(self):
            sys.modules["dashscope"].api_key = "during-sentinel"
            return "context"

        async def write_report(self):
            return "report"

        def get_source_urls(self):
            return ["https://example.com/a"]

        def get_research_context(self):
            return "context"

    _install_embedding_module(monkeypatch, _Researcher)
    adapter = GPTResearcherAdapter(
        model_gateway=_llm_gateway(_RoleProfile("dashscope", "slot-model"))
    )

    await adapter.research("q")

    assert sys.modules["dashscope"] is module
    assert module.api_key == "before-sentinel"


@pytest.mark.asyncio
async def test_dashscope_imported_during_research_clears_api_key(monkeypatch) -> None:
    saved = sys.modules.pop("dashscope", None)
    inserted: dict[str, types.SimpleNamespace] = {}

    class _Researcher:
        def __init__(self, query, report_type="research_report"):
            pass

        async def conduct_research(self):
            module = types.SimpleNamespace(api_key="during-sentinel")
            sys.modules["dashscope"] = module
            inserted["module"] = module
            return "context"

        async def write_report(self):
            return "report"

        def get_source_urls(self):
            return ["https://example.com/a"]

        def get_research_context(self):
            return "context"

    try:
        _install_embedding_module(monkeypatch, _Researcher)
        adapter = GPTResearcherAdapter(
            model_gateway=_llm_gateway(_RoleProfile("dashscope", "slot-model"))
        )
        await adapter.research("q")
        assert inserted["module"].api_key is None
    finally:
        sys.modules.pop("dashscope", None)
        if saved is not None:
            sys.modules["dashscope"] = saved


def _private_url_settings(enabled: bool):
    return types.SimpleNamespace(web_research_allow_private_urls=enabled)


async def _research_while_recording_private_urls(monkeypatch, seen: dict) -> None:
    class _Researcher:
        def __init__(self, query, report_type="research_report"):
            del query, report_type

        async def conduct_research(self):
            seen["during"] = os.environ.get("ALLOW_PRIVATE_URLS")
            return "context"

        async def write_report(self):
            return "web report"

        def get_source_urls(self):
            return ["https://example.com/ref"]

        def get_research_context(self):
            return "context"

    _install_fake_researcher(monkeypatch, captured={})
    fake_mod = sys.modules["gpt_researcher"]
    fake_mod.GPTResearcher = _Researcher
    adapter = GPTResearcherAdapter(
        model_gateway=_RoleGateway(
            fast=_RoleProfile("deepseek", "deepseek-flash"),
            thinking=_RoleProfile("deepseek", "deepseek-v4-pro"),
        )
    )
    await adapter.research("compare rag frameworks")


@pytest.mark.asyncio
async def test_private_urls_flag_is_set_only_during_research(monkeypatch) -> None:
    monkeypatch.delenv("ALLOW_PRIVATE_URLS", raising=False)
    monkeypatch.setattr(
        "mo_api.config.get_settings", lambda: _private_url_settings(True)
    )
    seen: dict = {}
    await _research_while_recording_private_urls(monkeypatch, seen)
    assert seen["during"] == "true"
    assert os.environ.get("ALLOW_PRIVATE_URLS") is None


@pytest.mark.asyncio
async def test_private_urls_flag_is_not_written_when_disabled(monkeypatch) -> None:
    monkeypatch.setenv("ALLOW_PRIVATE_URLS", "keep-me")
    monkeypatch.setattr(
        "mo_api.config.get_settings", lambda: _private_url_settings(False)
    )
    seen: dict = {}
    await _research_while_recording_private_urls(monkeypatch, seen)
    assert seen["during"] == "keep-me"
    assert os.environ.get("ALLOW_PRIVATE_URLS") == "keep-me"


def _retriever_settings(value: str):
    return types.SimpleNamespace(
        web_search_retriever=value,
        web_research_allow_private_urls=False,
    )


async def _research_while_recording_retriever(monkeypatch, seen: dict) -> None:
    class _Researcher:
        def __init__(self, query, report_type="research_report"):
            del query, report_type

        async def conduct_research(self):
            seen["during"] = os.environ.get("RETRIEVER")
            return "context"

        async def write_report(self):
            return "web report"

        def get_source_urls(self):
            return ["https://example.com/ref"]

        def get_research_context(self):
            return "context"

    _install_fake_researcher(monkeypatch, captured={})
    fake_mod = sys.modules["gpt_researcher"]
    fake_mod.GPTResearcher = _Researcher
    adapter = GPTResearcherAdapter(
        model_gateway=_RoleGateway(
            fast=_RoleProfile("deepseek", "deepseek-flash"),
            thinking=_RoleProfile("deepseek", "deepseek-v4-pro"),
        )
    )
    await adapter.research("compare rag frameworks")


@pytest.mark.asyncio
async def test_configured_retriever_is_set_only_during_research(monkeypatch) -> None:
    monkeypatch.delenv("RETRIEVER", raising=False)
    monkeypatch.setattr(
        "mo_api.config.get_settings", lambda: _retriever_settings("duckduckgo")
    )
    seen: dict = {}
    await _research_while_recording_retriever(monkeypatch, seen)
    assert seen["during"] == "duckduckgo"
    assert os.environ.get("RETRIEVER") is None


@pytest.mark.asyncio
async def test_empty_retriever_does_not_overwrite_process_env(monkeypatch) -> None:
    monkeypatch.setenv("RETRIEVER", "keep-me")
    monkeypatch.setattr(
        "mo_api.config.get_settings", lambda: _retriever_settings("")
    )
    seen: dict = {}
    await _research_while_recording_retriever(monkeypatch, seen)
    assert seen["during"] == "keep-me"
    assert os.environ.get("RETRIEVER") == "keep-me"


@pytest.mark.asyncio
async def test_key_saved_during_research_is_not_overwritten_on_restore(monkeypatch) -> None:
    """Saving a key in Settings while a web search runs must survive the env restore."""
    import mo_api.adapters.paper_research.gpt_researcher_adapter as adapter_module

    monkeypatch.setenv("OPENAI_API_KEY", "sk-old-baseline")
    monkeypatch.setenv("EMBEDDING", "openai:old")
    previous = adapter_module._swap_env({"OPENAI_API_KEY": "sk-swapped-embed", "EMBEDDING": "openai:text-embedding-v4"})
    applied = {"OPENAI_API_KEY": "sk-swapped-embed", "EMBEDDING": "openai:text-embedding-v4"}
    # ApiKeyStore.set() lands mid-search
    os.environ["OPENAI_API_KEY"] = "sk-new-from-settings"
    await asyncio.sleep(0)
    adapter_module._restore_env(previous, applied)
    assert os.environ["OPENAI_API_KEY"] == "sk-new-from-settings"
    assert os.environ["EMBEDDING"] == "openai:old"


def test_restore_without_concurrent_change_restores_everything(monkeypatch) -> None:
    import mo_api.adapters.paper_research.gpt_researcher_adapter as adapter_module

    monkeypatch.delenv("DASHSCOPE_EMBED_X", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-base")
    updates = {"OPENAI_API_KEY": "sk-tmp", "DASHSCOPE_EMBED_X": "v"}
    previous = adapter_module._swap_env(updates)
    adapter_module._restore_env(previous, updates)
    assert os.environ["OPENAI_API_KEY"] == "sk-base"
    assert "DASHSCOPE_EMBED_X" not in os.environ
