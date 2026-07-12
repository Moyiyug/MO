"""Opt-in, bounded verification against the configured real ModelGateway."""

from __future__ import annotations

import os

import pytest
from sqlmodel import Session

from mo_api.adapters.model_gateway.gateway import ModelCallError, get_model_gateway
from mo_api.adapters.model_gateway.profiles import ModelConfigError
from mo_api.agents.model_protocol import GatewayAgentModelClient
from mo_api.agents.tools.domain_tools import build_agent_tool_registry
from mo_api.services.agent_research_facade import AgentDomainServiceFacade


pytestmark = [
    pytest.mark.live_model,
    pytest.mark.skipif(
        os.getenv("MO_RUN_AGENT_LIVE_MODEL_TESTS") != "1",
        reason="set MO_RUN_AGENT_LIVE_MODEL_TESTS=1 for approved Agent live tests",
    ),
]


@pytest.mark.asyncio
async def test_live_agent_feature_matrix_uses_typed_tools(engine) -> None:
    """Exercise every production tool group without executing its side effects."""
    scenarios = [
        ("task_manage.get_task", "Read task fixture-task using the available tool."),
        (
            "task_manage.create_task",
            "Create a task with goal 'fixture research' and no repositories using the available tool.",
        ),
        (
            "research_read.list_evidence",
            "List evidence for task fixture-task using the available tool.",
        ),
        (
            "report_manage.get_report",
            "Read the report for task fixture-task using the available tool.",
        ),
        (
            "execution_manage.start_execution",
            "Propose starting execution for task fixture-task using the available tool.",
        ),
    ]
    with Session(engine) as session:
        registry = build_agent_tool_registry(
            AgentDomainServiceFacade(session=session, execution_service=None)
        )
        client = GatewayAgentModelClient(get_model_gateway())
        try:
            for tool_name, prompt in scenarios:
                definition = registry.get(tool_name, "1")
                turn = await client.complete(
                    [{"role": "user", "content": prompt}],
                    [definition],
                    need_reasoning=False,
                    long_context=False,
                )
                assert len(turn.tool_calls) == 1
                assert turn.tool_calls[0].name == tool_name

            final = await client.complete(
                [{"role": "user", "content": "Reply with a short acknowledgement."}],
                [],
                need_reasoning=False,
                long_context=False,
            )
        except (ModelConfigError, ModelCallError) as exc:
            pytest.fail(f"live Agent ModelGateway call failed safely: {exc}")

    assert final.content
    assert len(scenarios) + 1 <= 12
