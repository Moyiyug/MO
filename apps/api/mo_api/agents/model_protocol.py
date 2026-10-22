"""Agent-specific model protocol layered on the unified ModelGateway."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field, ValidationError

from ..adapters.model_gateway.gateway import ModelCallError, ModelGateway
from ..models.model import ModelAssistantTurn, ModelToolCall, ModelToolDefinition
from .policy import AgentResearchClaim
from .skills.catalog import SkillDefinition
from .tools.contracts import AgentToolDefinition


_LOG = logging.getLogger(__name__)
UNCLASSIFIED_REPLY_TEXT = "这次回复无法安全归类，请换个说法说明你想要的结论，或重试本轮。"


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


_ASK_PHRASES = ("请选择", "请选", "选一个", "请告诉我", "请确认", "你想", "您想", "哪一个", "哪个", "哪一份")


def _is_clarifying_question(raw: str) -> bool:
    text = (raw or "").strip()
    if not text or len(text) > 1500 or text.startswith("{"):
        return False
    asks = "？" in text or text.rstrip().endswith("?")
    return asks and any(phrase in text for phrase in _ASK_PHRASES)


def _json_object(content: str) -> str:
    """Tolerate code fences or a sentence around the JSON object."""
    text = (content or "").strip()
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if 0 <= start < end else text


def _routing_transcript(messages: list[dict[str, Any]], *, limit: int = 8) -> str:
    """Last few user/assistant text turns, newest last; tool traffic omitted."""
    lines: list[str] = []
    for message in messages:
        role = message.get("role")
        content = message.get("content")
        if role not in {"user", "assistant"} or not isinstance(content, str) or not content.strip():
            continue
        label = "用户" if role == "user" else "助手"
        lines.append(f"{label}：{content.strip()[:1200]}")
    # Slide the window in steps of limit/2 rather than one line per turn: consecutive routing
    # requests then extend each other (DeepSeek prefix cache) instead of all differing from
    # the first line on. Shows between ``limit`` and ``1.5 * limit - 1`` lines.
    step = max(1, limit // 2)
    start = (max(0, len(lines) - limit) // step) * step
    recent = lines[start:]
    if not recent:
        return "（没有可用的对话内容）"
    return "对话摘录（最后一条是需要路由的用户消息）：\n" + "\n\n".join(recent)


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
                        "Select exactly one MO skill for the latest user message. Return only JSON "
                        'with keys "skill_id" and "skill_version". Available skills: '
                        + json.dumps(choices, ensure_ascii=False)
                    ),
                },
                # Tool-call history confuses the router (it may return nothing): give it a
                # compact text transcript instead.
                {"role": "user", "content": _routing_transcript(messages)},
            ],
            retry_ambiguous=False,
        )
        try:
            parsed = json.loads(_json_object(content))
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
                        "non-pending research claim must cite task-local evidence_ids or notebook "
                        "source labels such as \"S2.3\" (task_id may be empty for source-only claims); "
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
                    inner = json.loads(current, strict=False)
                except (json.JSONDecodeError, TypeError, ValueError):
                    break
                if isinstance(inner, dict) and "content" in inner:
                    current = str(inner["content"]).strip()
                    continue
                break
            return current

        # prose followed by a fenced ```json envelope: decode the envelope, ignore the trailer
        envelope = re.search(r'\{\s*"content"\s*:', raw)
        if envelope is not None and envelope.start() != brace:
            candidates.append(raw[envelope.start():])

        def _loads(value: str) -> Any:
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                # Models often put literal newlines / tabs inside the "content" string
                # of long answers; strict=False accepts those control characters. A trailing
                # code fence / prose after the object is ignored (raw_decode).
                try:
                    return json.loads(value, strict=False)
                except json.JSONDecodeError:
                    return json.JSONDecoder(strict=False).raw_decode(value)[0]

        for candidate in candidates:
            try:
                payload = _loads(candidate)
                if isinstance(payload, dict) and "content" in payload:
                    return AgentModelTurn(
                        content=_unwrap_content(str(payload["content"])),
                        tool_calls=turn.tool_calls,
                        claims=payload.get("claims", []),
                        response_kind=payload.get("response_kind", "unstructured"),
                    )
            except (json.JSONDecodeError, ValidationError, TypeError, ValueError):
                continue
        salvaged = _salvage_truncated_envelope(raw)
        if salvaged is not None:
            content, claims = salvaged
            return AgentModelTurn(
                content=content,
                tool_calls=turn.tool_calls,
                claims=claims,
                response_kind="research" if claims else "unstructured",
            )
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
        cites_sources = re.search(r"\[S\d+(?:\.\d+)?\]", raw) is not None
        # A reply about what the assistant can/cannot do (off-topic, capability, "tell me
        # the topic") makes no research claim: show it as navigation instead of the
        # unclassified fallback (eval: weather / greetings / capability questions).
        if _NAVIGATION_REPLY.search(raw) and not re.search(r"\d+(?:\.\d+)?\s*(?:%|ms|mAP|倍)", raw):
            return AgentModelTurn(content=_unwrap_content(raw), response_kind="navigation")
        structured = "\n- " in raw or "\n\n" in raw
        if len(raw) >= 80 and (cites_sources or structured or any(marker in raw for marker in markers)):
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
        # A plain-text question back to the user (e.g. "which of these tasks?") makes
        # no factual claim, so it can be shown as a clarification as-is.
        if _is_clarifying_question(raw):
            return AgentModelTurn(content=_unwrap_content(raw), response_kind="clarification")
        _LOG.warning("unclassified model reply (len=%d): %r", len(raw), raw[:400])
        return AgentModelTurn(
            content=UNCLASSIFIED_REPLY_TEXT,
            response_kind="clarification",
        )


_NAVIGATION_REPLY = re.compile(
    r"查不到|没有[^。\n]{0,12}(?:工具|权限|数据|接口|能力|功能)|做不了|办不到|我(?:这边|这里)?(?:没法|无法|不能)|暂不支持|不支持|"
    r"我可以帮你|可以帮你|请告诉我|随时(?:说|找我|告诉|叫我)|不客气|有需要(?:再|的话)|先到这里|"
    r"你可以(?:说|告诉|直接|在|到|去)|想推进哪个|先(?:完成|回答)当前|"
    # short acknowledgements ("先别动报告，我再想想" → "好的，等你想好再说"; eval n04)
    r"^\s*(?:好的|好|嗯|没问题|收到|明白|行)[，,。！!～~]|等你(?:想好|决定|确认|消息)|想好了?(?:再|随时)"
)
_ENVELOPE_CONTENT = re.compile(r'^\s*\{\s*"content"\s*:\s*(?=")')
_CLAIMS_START = re.compile(r'"claims"\s*:\s*\[')


def _salvage_truncated_envelope(raw: str) -> tuple[str, list[dict[str, Any]]] | None:
    """Recover a JSON reply whose envelope was cut off (e.g. by max_tokens).

    The ``content`` string is usually complete even when the trailing claims
    list is truncated; keep the content and every claim object that parsed
    completely, instead of showing raw JSON or the unclassified fallback.
    """
    match = _ENVELOPE_CONTENT.match(raw)
    if match is None:
        return None
    decoder = json.JSONDecoder(strict=False)
    try:
        content, end = decoder.raw_decode(raw, match.end())
    except json.JSONDecodeError:
        return None
    if not isinstance(content, str) or not content.strip():
        return None
    claims: list[dict[str, Any]] = []
    claims_match = _CLAIMS_START.search(raw, end)
    if claims_match is not None:
        pos = claims_match.end()
        while True:
            while pos < len(raw) and raw[pos] in " \t\r\n,":
                pos += 1
            if pos >= len(raw) or raw[pos] != "{":
                break
            try:
                claim, pos = decoder.raw_decode(raw, pos)
            except json.JSONDecodeError:
                break
            if isinstance(claim, dict):
                claims.append(claim)
    return content.strip(), claims
