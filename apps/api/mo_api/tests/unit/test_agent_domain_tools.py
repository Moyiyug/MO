"""Service-only Agent domain tool tests (PRD F-016/F-017)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import Session

from mo_api.models.agent import AgentToolError, AgentToolResult


class _FakeDomainFacade:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def invoke(
        self,
        action: str,
        arguments: dict[str, Any],
        *,
        mutation_id: str | None = None,
    ):
        self.calls.append((action, {**arguments, "_mutation_id": mutation_id}))
        if action == "task_manage.create_task":
            return AgentToolResult[dict](
                ok=True,
                data={"task_id": "task-1", "status": "PLANNING"},
                task_id="task-1",
                evidence_ids=[],
            )
        if action == "execution_manage.start_execution":
            return AgentToolResult[dict](
                ok=False,
                task_id=arguments["task_id"],
                evidence_ids=[],
                error=AgentToolError(
                    code="TASK_STATE_CONFLICT",
                    message="Execution cannot start",
                    resolution="Approve the current plan before execution",
                    retryable=False,
                ),
            )
        return AgentToolResult[dict](
            ok=True,
            data={"action": action},
            task_id=arguments.get("task_id"),
            evidence_ids=[],
        )


@pytest.mark.asyncio
async def test_registry_contains_all_initial_domain_actions() -> None:
    from mo_api.agents.skills.catalog import build_skill_catalog
    from mo_api.agents.tools.contracts import AgentToolContext
    from mo_api.agents.tools.domain_tools import build_agent_tool_registry

    facade = _FakeDomainFacade()
    registry = build_agent_tool_registry(facade)

    assert {tool.qualified_name for tool in registry.all()} == {
        "repro.prepare@1", "repro.list_runs@1", "repro.inspect@1", "repro.start@1", "repro.recover@1",
        "task_manage.create_task@1",
        "task_manage.get_task@1",
        "task_manage.list_tasks@1",
        "task_manage.find_tasks@1",
        "source_read.search_sources@1",
        "source_read.ask_papers@1",
        "learning.get_state@1",
        "learning.plan@1",
        "learning.record_answer@1",
        "learning.update_mastery@1",
        "learning.advance@1",
        "proposal.get_state@1",
        "proposal.record_intake@1",
        "proposal.ask_frontier@1",
        "proposal.record_answers@1",
        "proposal.scan_landscape@1",
        "proposal.add_landscape_items@1",
        "proposal.flag_background_gap@1",
        "proposal.build_knowledge_map@1",
        "proposal.propose_directions@1",
        "proposal.critique_direction@1",
        "proposal.choose_direction@1",
        "proposal.draft_contract@1",
        "proposal.propose_tasks@1",
        "proposal.advance@1",
        "proposal.go_back@1",
        # guided-learning tools (5e5a5ed feat(proposal): domain tools, skill catalog)
        "proposal.propose_guided_learning@1",
        "proposal.teach_concept@1",
        "proposal.give_analogy@1",
        "proposal.label_landscape@1",
        "proposal.sync_research@1",
        "proposal.suggest_experiment@1",
        "proposal.research_results@1",
        "proposal.record_learning@1",
        "plan_manage.get_plan@1",
        "plan_manage.submit_clarifications@1",
        "plan_manage.approve_plan@1",
        "plan_manage.request_replan@1",
        "execution_manage.start_execution@1",
        "execution_manage.get_execution_status@1",
        "execution_manage.resolve_step_approval@1",
        "research_read.list_evidence@1",
        "research_read.search_repositories@1",
        "research_read.get_artifacts@1",
        "research_read.get_artifact_version@1",
        "research_read.compare_artifact_versions@1",
        "research_read.scout_papers@1",
        "report_manage.get_report@1",
        "report_manage.get_quality@1",
        "report_manage.request_regeneration@1",
        "report_manage.rewrite_sentence@1",
        "report_manage.confirm_report@1",
    }
    skill = build_skill_catalog().get("research-discussion", "1")
    context = AgentToolContext("conversation-1", "turn-1", "call-1")
    for action, arguments in (
        ("proposal.sync_research", {"values": {"constraints": "只用 CPU"}}),
        ("proposal.suggest_experiment", {"domain": "bandit", "title": "比较窗口", "question": "突变后窗口是否有用？"}),
        ("proposal.record_learning", {"kind": "preference", "quote": "请先用例子讲"}),
    ):
        result = await registry.invoke(
            skill_id=skill.id,
            skill_version=skill.version,
            allowed_tools=skill.allowed_tools,
            tool_name=action,
            tool_version="1",
            context=context,
            arguments=arguments,
        )
        assert result.ok is True
        called, payload = facade.calls[-1]
        assert called == action
        assert payload["notebook_id"] == context.conversation_id
        assert payload["research_turn_id"] == context.turn_id
        assert payload["_mutation_id"] == context.call_id
        assert "idempotency_key" not in payload


@pytest.mark.asyncio
async def test_create_task_tool_preserves_plan_mode() -> None:
    from mo_api.agents.skills.catalog import build_skill_catalog
    from mo_api.agents.tools.contracts import AgentToolContext
    from mo_api.agents.tools.domain_tools import build_agent_tool_registry

    facade = _FakeDomainFacade()
    registry = build_agent_tool_registry(facade)
    skill = build_skill_catalog().get("task-workflow", "1")
    result = await registry.invoke(
        skill_id=skill.id,
        skill_version=skill.version,
        allowed_tools=skill.allowed_tools,
        tool_name="task_manage.create_task",
        tool_version="1",
        context=AgentToolContext("conversation-1", "turn-1", "call-1"),
        arguments={
            "goal": "Compare RAG systems",
            "repo_urls": [],
            "idempotency_key": "create-1",
        },
    )

    assert result.ok is True
    assert result.data.root["status"] == "PLANNING"
    assert facade.calls[0][0] == "task_manage.create_task"
    assert facade.calls[0][1]["_mutation_id"] == "call-1"


@pytest.mark.asyncio
async def test_start_execution_returns_actionable_state_conflict() -> None:
    from mo_api.agents.skills.catalog import build_skill_catalog
    from mo_api.agents.tools.contracts import AgentToolContext
    from mo_api.agents.tools.domain_tools import build_agent_tool_registry

    registry = build_agent_tool_registry(_FakeDomainFacade())
    skill = build_skill_catalog().get("task-workflow", "1")
    result = await registry.invoke(
        skill_id=skill.id,
        skill_version=skill.version,
        allowed_tools=skill.allowed_tools,
        tool_name="execution_manage.start_execution",
        tool_version="1",
        context=AgentToolContext("conversation-1", "turn-1", "call-1"),
        arguments={"task_id": "task-1", "idempotency_key": "execute-1"},
    )

    assert result.error is not None
    assert result.error.code == "TASK_STATE_CONFLICT"
    assert "Approve" in result.error.resolution


@pytest.mark.asyncio
async def test_real_facade_creates_task_in_planning(engine) -> None:
    from mo_api.services.agent_research_facade import AgentDomainServiceFacade

    with Session(engine) as session:
        facade = AgentDomainServiceFacade(session=session, execution_service=None)
        result = await facade.invoke(
            "task_manage.create_task",
            {
                "goal": "Compare RAG systems",
                "repo_urls": [],
                "idempotency_key": "create-1",
            },
        )

    assert result.ok is True
    assert result.data["status"] == "PLANNING"


async def test_search_repositories_returns_only_github_results(monkeypatch):
    from mo_api.adapters.repo_discovery import github_search_adapter
    from mo_api.models.repo_discovery import RepoCandidate
    from mo_api.services.agent_research_facade import AgentDomainServiceFacade as AgentResearchFacade

    async def fake_search(self, queries, *, per_query=5, limit=15):
        assert queries == ["hnswlib"]
        return [RepoCandidate(repo_url="https://github.com/nmslib/hnswlib", repo_name="nmslib/hnswlib", stars=5000)]

    monkeypatch.setattr(github_search_adapter.GitHubSearchAdapter, "search", fake_search)
    facade = AgentResearchFacade.__new__(AgentResearchFacade)
    result = await facade.invoke("research_read.search_repositories", {"query": "hnswlib", "limit": 3})
    assert result.data["repositories"][0]["repo_url"] == "https://github.com/nmslib/hnswlib"
