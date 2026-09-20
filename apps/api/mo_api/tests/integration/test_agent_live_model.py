"""Opt-in bounded application-level verification with the real ModelGateway."""

from __future__ import annotations

import asyncio
import os

import pytest
from pydantic import BaseModel
from sqlmodel import Session

from mo_api.adapters.model_gateway.gateway import ModelCallError, get_model_gateway
from mo_api.adapters.model_gateway.profiles import ModelConfigError
from mo_api.agents.model_protocol import GatewayAgentModelClient
from mo_api.agents.runtime import AgentTurnRuntime
from mo_api.agents.skills.catalog import SkillCatalog, SkillDefinition
from mo_api.agents.tools.contracts import AgentToolContext, AgentToolDefinition
from mo_api.agents.tools.registry import AgentToolRegistry
from mo_api.main import app
from mo_api.models.agent import AgentToolResult
from mo_api.routers.conversations import get_conversation_service_dependency
from mo_api.services.conversation_event_bus import ConversationEventBus
from mo_api.services.conversation_service import ConversationService
from mo_api.storage.agent_repository import AgentRepository


pytestmark = [
    pytest.mark.live_model,
    pytest.mark.skipif(
        os.getenv("MO_RUN_AGENT_LIVE_MODEL_TESTS") != "1",
        reason="set MO_RUN_AGENT_LIVE_MODEL_TESTS=1 for approved Agent live tests",
    ),
]


class _Args(BaseModel):
    item_id: str
    idempotency_key: str


class _Data(BaseModel):
    accepted: bool


async def _wait_status(client, conversation_id: str, status: str) -> None:
    for _ in range(200):
        response = await client.get(f"/api/conversations/{conversation_id}")
        if response.json()["status"] == status:
            return
        await asyncio.sleep(0.05)
    raise AssertionError(f"conversation did not reach {status}")


@pytest.mark.asyncio
async def test_live_agent_http_runtime_approval_and_event_flow(
    engine, client
) -> None:
    """Use real FastAPI/SQLite/runtime and three bounded synthetic model calls."""
    effects: list[str] = []
    model_calls = 0

    async def handler(context: AgentToolContext, args: _Args):
        effects.append(context.call_id)
        return AgentToolResult[_Data](
            ok=True, data=_Data(accepted=True), evidence_ids=[]
        )

    registry = AgentToolRegistry()
    registry.register(
        AgentToolDefinition(
            name="fixture_action",
            version="1",
            description="Perform one synthetic fixture action",
            args_model=_Args,
            data_model=_Data,
            risk="high",
            mutating=True,
            handler=handler,
        )
    )
    skills = SkillCatalog(
        [
            SkillDefinition(
                id="fixture-workflow",
                version="1",
                purpose="Operate only on synthetic fixture items",
                allowed_tools=frozenset({"fixture_action@1"}),
                stop_conditions=("approval required",),
                response_rules=("never claim an unexecuted action completed",),
            )
        ]
    )

    class _CountingGateway:
        def __init__(self, gateway):
            self.gateway = gateway

        def select(self, **kwargs):
            return self.gateway.select(**kwargs)

        def resolve_role(self, role):
            return self.gateway.resolve_role(role)

        async def complete_recipe(self, *args, **kwargs):
            nonlocal model_calls
            model_calls += 1
            return await self.gateway.complete_recipe(*args, **kwargs)

        async def complete_recipe_with_tools(self, *args, **kwargs):
            nonlocal model_calls
            model_calls += 1
            return await self.gateway.complete_recipe_with_tools(*args, **kwargs)

    live_model = GatewayAgentModelClient(_CountingGateway(get_model_gateway()))

    def runtime_factory(repo: AgentRepository):
        return AgentTurnRuntime(
            repository=repo,
            skills=skills,
            registry=registry,
            model=live_model,
            evidence_loader=lambda task_id: {},
        )

    service = ConversationService(engine=engine, runtime_factory=runtime_factory)
    app.dependency_overrides[get_conversation_service_dependency] = lambda: service
    try:
        created = await client.post("/api/conversations", json={})
        conversation_id = created.json()["id"]
        accepted = await client.post(
            f"/api/conversations/{conversation_id}/messages",
            json={
                "content": (
                    "You must call fixture_action exactly once for synthetic item alpha "
                    "with idempotency_key fixture-live-1. Do not answer before calling it."
                ),
                "idempotency_key": "message-live-1",
            },
        )
        assert accepted.status_code == 202
        await _wait_status(client, conversation_id, "waiting_user")
        with Session(engine) as session:
            approval = AgentRepository(session).list_pending_approvals(
                conversation_id
            )[0]

        decision = {
            "decision": "approve",
            "idempotency_key": "decision-live-1",
        }
        approved = await client.post(
            f"/api/conversations/{conversation_id}/approvals/{approval.id}",
            json=decision,
        )
        duplicate = await client.post(
            f"/api/conversations/{conversation_id}/approvals/{approval.id}",
            json=decision,
        )
        assert approved.status_code == duplicate.status_code == 200
        await _wait_status(client, conversation_id, "idle")

        messages = await client.get(
            f"/api/conversations/{conversation_id}/messages?limit=20"
        )
        events = ConversationEventBus(engine).list_since(conversation_id, 0)
    except (ModelConfigError, ModelCallError) as exc:
        pytest.fail(f"live Agent ModelGateway call failed safely: {exc}")
    finally:
        app.dependency_overrides.pop(get_conversation_service_dependency, None)

    assert effects and len(effects) == 1
    assert [item["role"] for item in messages.json()["items"]] == [
        "user",
        "tool",
        "assistant",
    ]
    assert any(event.event_type.value == "waiting_user" for event in events)
    assert any(event.event_type.value == "assistant.completed" for event in events)
    assert model_calls == 3
