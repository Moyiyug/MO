"""Near-term Agent scenarios: skill pins, scout tool, create_task approval."""

from __future__ import annotations

import pytest
from pydantic import BaseModel

from mo_api.agents.policy import AgentPolicyGuard, PolicyContext
from mo_api.agents.skills.catalog import build_skill_catalog
from mo_api.agents.tools.contracts import AgentToolDefinition
from mo_api.agents.tools.domain_tools import build_agent_tool_registry
from mo_api.models.agent import AgentToolResult


class _Facade:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    async def invoke(self, action, arguments, *, mutation_id=None):
        self.calls.append((action, arguments))
        return AgentToolResult[dict](
            ok=True,
            data={"summary": "ok", "status": "ok"},
            task_id=arguments.get("task_id"),
            evidence_ids=["ev-1"],
        )


@pytest.mark.asyncio
async def test_scout_papers_tool_is_registered_and_high_risk() -> None:
    registry = build_agent_tool_registry(_Facade())
    tool = registry.get("research_read.scout_papers", "1")
    assert tool.risk == "high"
    assert tool.mutating is True
    assert "idempotency_key" in tool.args_model.model_fields


def test_create_task_requires_approval() -> None:
    catalog = build_skill_catalog()
    skill = catalog.get("task-workflow", "1")
    registry = build_agent_tool_registry(_Facade())
    tool = registry.get("task_manage.create_task", "1")
    assert tool.risk == "high"
    decision = AgentPolicyGuard().evaluate(
        skill,
        tool,
        tool.args_model.model_validate(
            {
                "goal": "调研对比",
                "idempotency_key": "k1",
            }
        ),
        PolicyContext(proposed_call_count=0),
    )
    assert decision.execute is False
    assert decision.requires_approval is True


def test_report_critic_may_request_regeneration() -> None:
    skill = build_skill_catalog().get("report-critic", "1")
    assert "report_manage.request_regeneration@1" in skill.allowed_tools
    assert "report_manage.rewrite_sentence@1" in skill.allowed_tools


def test_literature_scout_may_scout_papers() -> None:
    skill = build_skill_catalog().get("literature-scout", "1")
    assert "research_read.scout_papers@1" in skill.allowed_tools
