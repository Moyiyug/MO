"""Agent-specific model protocol layered on the unified ModelGateway."""

from __future__ import annotations

import json
from typing import Any, Literal, Protocol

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
    response_kind: Literal[
        "research", "navigation", "clarification", "action_receipt", "unstructured"
    ] = "unstructured"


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
    """Recipe router; it never names a provider or profile."""

    def __init__(self, gateway: ModelGateway) -> None:
        self.gateway = gateway

    async def select_skill(
        self,
        messages: list[dict[str, Any]],
        skills: list[SkillDefinition],
    ) -> tuple[str, str]:
        choices = [
            {"id": skill.id, "version": skill.version, "purpose": skill.purpose}
            for skill in skills
        ]
        content = await self.gateway.complete_recipe(
            "agent.select_skill",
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
            retry_ambiguous=False,
        )
        try:
            parsed = json.loads(content)
            skill_id = parsed["skill_id"]
            skill_version = parsed["skill_version"]
            if not isinstance(skill_id, str) or not isinstance(skill_version, str):
                raise TypeError("skill selection fields must be strings")
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            raise ModelCallError(
                "model returned an invalid skill selection; ask the user to clarify",
                code="MODEL_RESPONSE_INVALID",
            ) from None
        if (skill_id, skill_version) not in {
            (skill.id, skill.version) for skill in skills
        }:
            raise ModelCallError(
                "model returned an unknown skill selection; ask the user to clarify",
                code="MODEL_RESPONSE_INVALID",
            ) from None
        return skill_id, skill_version

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[AgentToolDefinition[Any, Any]],
        *,
        need_reasoning: bool,
        long_context: bool,  # kept for AgentModelClient; recipe budget replaces it
    ) -> AgentModelTurn:
        recipe_id = "agent.turn_thinking" if need_reasoning else "agent.turn_fast"
        provider_tools = [
            ModelToolDefinition(
                name=tool.name,
                description=tool.description,
                parameters=tool.args_model.model_json_schema(),
            )
            for tool in tools
        ]
        turn = await self.gateway.complete_recipe_with_tools(
            recipe_id,
            [
                {
                    "role": "system",
                    "content": (
                        "When returning a final answer without a tool call, return one "
                        "JSON object with keys content, response_kind, and claims. "
                        "Return raw JSON only (no markdown fence). "
                        "response_kind must be research, navigation, clarification, or "
                        "action_receipt. claims must be a list "
                        "of {task_id,label,text,evidence_ids,claims_reproduction_success}. "
                        "Use label fact, inference, recommendation, or pending. Every "
                        "non-pending research claim must cite task-local evidence_ids; "
                        "use pending when evidence is insufficient. Navigation or action "
                        "receipts may use an empty claims list. Do not hide research "
                        "assertions in content without matching claim metadata. "
                        "Never write a repository URL or owner/name pair that no tool "
                        "result in this conversation returned; use "
                        "research_read.search_repositories when available, otherwise say "
                        "the repository location is unknown."
                    ),
                },
                *messages,
            ],
            tools=provider_tools,
            retry_ambiguous=False,
        )
        if not turn.content:
            return AgentModelTurn(tool_calls=turn.tool_calls)
        raw = turn.content.strip()
        # Tolerate fenced JSON or leading prose before a JSON object.
        candidates = [raw]
        if raw.startswith("```"):
            fenced = raw.strip("`")
            if fenced.startswith("json"):
                fenced = fenced[4:]
            candidates.append(fenced.strip())
        brace = raw.find("{")
        if brace >= 0:
            candidates.append(raw[brace:])
        def _unwrap_content(value: str) -> str:
            current = value.strip()
            for _ in range(2):
                if not (current.startswith("{") and '"content"' in current):
                    break
                try:
                    inner = json.loads(current)
                except (json.JSONDecodeError, TypeError, ValueError):
                    break
                if isinstance(inner, dict) and "content" in inner:
                    current = str(inner["content"]).strip()
                    continue
                break
            return current

        for candidate in candidates:
            try:
                payload = json.loads(candidate)
                if isinstance(payload, dict) and "content" in payload:
                    return AgentModelTurn(
                        content=_unwrap_content(str(payload["content"])),
                        tool_calls=turn.tool_calls,
                        claims=payload.get("claims", []),
                        response_kind=payload.get("response_kind", "unstructured"),
                    )
            except (json.JSONDecodeError, ValidationError, TypeError, ValueError):
                continue
        if turn.tool_calls:
            return AgentModelTurn(content=turn.content, tool_calls=turn.tool_calls)
        # Accept long structured research drafts (critiques / evidence notes) that
        # the model forgot to wrap in JSON. Still blank short assertive free-text.
        markers = (
            "section_key",
            "method_comparison",
            "改写",
            "证据不足",
            "「推断」",
            "[E0",
            "canonical",
            "原句",
            "gaps_and_contradictions",
            "research_landscape",
        )
        if len(raw) >= 80 and any(marker in raw for marker in markers):
            return AgentModelTurn(
                content=_unwrap_content(raw),
                tool_calls=turn.tool_calls,
                claims=[
                    {
                        "task_id": "",
                        "label": "pending",
                        "text": "Unstructured critique draft; verify before treating as fact.",
                        "evidence_ids": [],
                        "claims_reproduction_success": False,
                    }
                ],
                response_kind="research",
            )
        return AgentModelTurn(
            content=(
                "The model response could not be safely classified. "
                "Please clarify the requested conclusion or retry this turn."
            ),
            response_kind="clarification",
        )
