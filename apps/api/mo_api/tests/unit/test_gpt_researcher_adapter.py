"""GPTResearcherAdapter unit tests (PRD F-007, F-012 / GW-006)."""

from __future__ import annotations

import inspect
import os
import sys
import types

import pytest

from mo_api.adapters.paper_research import GPTResearcherAdapter, PaperResearchError
from mo_api.models.model import ModelRole


class _RoleProfile:
    def __init__(self, provider: str, model_name: str) -> None:
        self.provider = provider
        self.model_name = model_name


class _RoleGateway:
    def __init__(self, *, fast: _RoleProfile, thinking: _RoleProfile) -> None:
        self.fast = fast
        self.thinking = thinking
        self.roles: list[object] = []

    def resolve_role(self, role):
        self.roles.append(role)
        if role == ModelRole.FAST:
            return self.fast
        if role == ModelRole.THINKING:
            return self.thinking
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
    monkeypatch.setitem(sys.modules, "gpt_researcher", fake_mod)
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
    assert gateway.roles == [ModelRole.FAST, ModelRole.THINKING]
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
