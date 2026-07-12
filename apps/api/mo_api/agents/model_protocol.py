"""Agent-specific model protocol layered on the unified ModelGateway."""

from __future__ import annotations

import json
from typing import Any, Protocol

from pydantic import BaseModel, Field, ValidationError

from ..adapters.model_gateway.gateway import ModelCallError, ModelGateway
from ..models.model import ModelAssistantTurn, ModelToolCall, ModelToolDefinition
from .policy import AgentResearchClaim
from .skills.catalog import SkillDefinition
from .tools.contracts import AgentToolDefinition


class AgentModelTurn(BaseModel):
    content: str | None = None
    tool_calls: list[ModelToolCall] = Field(default_factory=list)
    claims: list[AgentResearchClaim] = Field(default_factory=list)


class AgentModelClient(Protocol):
    async def select_skill(
        self,
        messages: list[dict[str, Any]],
        skills: list[SkillDefinition],
    ) -> tuple[str, str]: ...

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[AgentToolDefinition[Any, Any]],
        *,
        need_reasoning: bool,
        long_context: bool,
    ) -> AgentModelTurn | ModelAssistantTurn: ...


class GatewayAgentModelClient:
    """Capability-bundle router; it never names a provider or profile."""

    def __init__(self, gateway: ModelGateway) -> None:
        self.gateway = gateway

    async def select_skill(
        self,
        messages: list[dict[str, Any]],
        skills: list[SkillDefinition],
    ) -> tuple[str, str]:
        profile = self.gateway.select(need_reasoning=True, need_json=True)
        choices = [
            {"id": skill.id, "version": skill.version, "purpose": skill.purpose}
            for skill in skills
        ]
        content = await self.gateway.complete(
            profile,
            [
                {
                    "role": "system",
                    "content": (
                        "Select exactly one MO skill for the user turn. Return JSON "
                        'with keys "skill_id" and "skill_version". Available skills: '
                        + json.dumps(choices, ensure_ascii=False)
                    ),
                },
                *messages,
            ],
            max_tokens=128,
            json_mode=True,
        )
        try:
            parsed = json.loads(content)
            return str(parsed["skill_id"]), str(parsed["skill_version"])
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            raise ModelCallError(
                "model returned an invalid skill selection; ask the user to clarify"
            ) from None

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[AgentToolDefinition[Any, Any]],
        *,
        need_reasoning: bool,
        long_context: bool,
    ) -> AgentModelTurn:
        profile = self.gateway.select(
            need_tool_calling=True,
            need_reasoning=need_reasoning,
            long_context=long_context,
        )
        provider_tools = [
            ModelToolDefinition(
                name=tool.name,
                description=tool.description,
                parameters=tool.args_model.model_json_schema(),
            )
            for tool in tools
        ]
        turn = await self.gateway.complete_with_tools(
            profile,
            messages,
            tools=provider_tools,
        )
        if not turn.content:
            return AgentModelTurn(tool_calls=turn.tool_calls)
        try:
            payload = json.loads(turn.content)
            if isinstance(payload, dict) and "content" in payload:
                return AgentModelTurn(
                    content=str(payload["content"]),
                    tool_calls=turn.tool_calls,
                    claims=payload.get("claims", []),
                )
        except (json.JSONDecodeError, ValidationError, TypeError, ValueError):
            pass
        return AgentModelTurn(content=turn.content, tool_calls=turn.tool_calls)
