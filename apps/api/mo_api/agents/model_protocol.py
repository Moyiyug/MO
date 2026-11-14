"""Agent-specific model protocol layered on the unified ModelGateway."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Literal, Protocol, get_args

from pydantic import BaseModel, Field, ValidationError

from ..adapters.model_gateway.gateway import ModelCallError, ModelGateway
from ..models.model import ModelAssistantTurn, ModelToolCall, ModelToolDefinition, ThinkingLevel
from ..services.experiment_expression import LengthException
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
    reasoning_content: str | None = None
    length_exception: LengthException | None = None
    unwrapped_research: bool = False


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
        tool_choice: str = "auto",
        thinking_level: str | None = None,
    ) -> AgentModelTurn | ModelAssistantTurn: ...


_ASK_PHRASES = ("请选择", "请选", "选一个", "请告诉我", "请确认", "你想", "您想", "哪一个", "哪个", "哪一份")
_LEGAL_RESPONSE_KINDS = {"research", "navigation", "clarification", "action_receipt", "unstructured"}
_WRAPPER_TEXT = re.compile(r"[\s`]*?(?:json)?[\s`]*", re.IGNORECASE)
_PROTOCOL_FRAGMENT = re.compile(r'\{\s*"content"\s*:')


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



_NO_REASONING = " "  # DeepSeek's minimum accepted value; litellm would inject it with a warning


def _history_for_mode(messages: list[dict[str, Any]], *, thinking: bool) -> list[dict[str, Any]]:
    """Fast calls drop reasoning; thinking calls keep every saved reasoning_content.

    DeepSeek thinking mode needs reasoning_content on every assistant message.
    Messages from fast steps or earlier final answers never had one, so mark them
    explicitly instead of letting the provider adapter patch them (and warn).
    """
    if not thinking:
        return [{k: v for k, v in m.items() if k != "reasoning_content"} for m in messages]
    return [
        {**m, "reasoning_content": _NO_REASONING}
        if m.get("role") == "assistant" and not m.get("reasoning_content")
        else m
        for m in messages
    ]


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
        tool_choice: str = "auto",
        thinking_level: str | None = None,
    ) -> AgentModelTurn:
        # dsh reasoningEffort: an explicit level overrides the per-skill default.
        # off -> fast recipe (thinking disabled); low/high/max -> thinking recipe at that effort.
        level = ThinkingLevel(thinking_level) if thinking_level else None
        if level is not None:
            need_reasoning = level != ThinkingLevel.OFF
        recipe_id = "agent.turn_thinking" if need_reasoning else "agent.turn_fast"
        # dsh: tools are part of the cached prefix — keep registration order from the
        # runtime (already lexicographic) and never reshuffle here.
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
                *_history_for_mode(messages, thinking=need_reasoning),
            ],
            tools=provider_tools,
            tool_choice=tool_choice,
            retry_ambiguous=False,
            **({"thinking": level} if level is not None and need_reasoning else {}),
        )
        # Display-only copy of this step's chain of thought (the UI folds it into the
        # "thinking/process" block); history replay still keeps it only on tool steps.
        self.last_reasoning = getattr(turn, "reasoning_content", None) or None
        reasoning = getattr(turn, "reasoning_content", None) if turn.tool_calls else None
        if not turn.content:
            return AgentModelTurn(tool_calls=turn.tool_calls, reasoning_content=reasoning)
        raw = turn.content.strip()
        # One unique envelope, including a nested or fenced envelope, restores that
        # envelope's content and claims together. A conflict becomes the safe
        # clarification instead of a long-text pass. Tool calls stay on the provider
        # turn; a tool list inside the body is not executed.
        found = _extract_final_envelope(raw)
        if found is not None:
            return found.model_copy(update={"tool_calls": list(turn.tool_calls)})
        salvaged = _salvage_truncated_envelope(raw)
        if salvaged is None and raw.startswith("```"):
            salvaged = _salvage_truncated_envelope(_fence_body(raw))
        if salvaged is not None:
            content, claims = salvaged
            return AgentModelTurn(
                content=content,
                tool_calls=turn.tool_calls,
                claims=claims,
                response_kind="research" if claims else "unstructured",
            )
        if turn.tool_calls:
            return AgentModelTurn(content=turn.content, tool_calls=turn.tool_calls, reasoning_content=reasoning)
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
            return AgentModelTurn(content=raw, response_kind="navigation")
        structured = "\n- " in raw or "\n\n" in raw
        if len(raw) >= 80 and (cites_sources or structured or any(marker in raw for marker in markers)):
            return AgentModelTurn(
                content=raw,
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
                unwrapped_research=True,
            )
        # A plain-text question back to the user (e.g. "which of these tasks?") makes
        # no factual claim, so it can be shown as a clarification as-is.
        if _is_clarifying_question(raw):
            return AgentModelTurn(content=raw, response_kind="clarification")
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


def _fence_body(text: str) -> str:
    stripped = text.strip()
    if not stripped.startswith("```"):
        return stripped
    newline = stripped.find("\n")
    if newline < 0:
        return stripped.strip("`")
    body = stripped[newline + 1 :]
    closing = body.rfind("```")
    if closing >= 0:
        body = body[:closing]
    return body.strip()


def _parse_json_value(text: str) -> Any | None:
    stripped = text.strip()
    if not stripped or stripped[0] not in "{[":
        return None
    try:
        value, end = json.JSONDecoder(strict=False).raw_decode(stripped)
    except json.JSONDecodeError:
        return None
    if stripped[end:].strip():
        return None
    return value


def _whole_json_payload(raw: str) -> Any | None:
    text = raw.strip()
    if text.startswith("```"):
        text = _fence_body(text)
    return _parse_json_value(text)


def _claims_ok(claims: Any) -> bool:
    if claims is None:
        return True
    if not isinstance(claims, list):
        return False
    for item in claims:
        try:
            AgentResearchClaim.model_validate(item)
        except ValidationError:
            return False
    return True


def _is_protocol_object(obj: Any) -> bool:
    """A response envelope, or a shell whose content is itself that envelope."""
    if not isinstance(obj, dict) or not isinstance(obj.get("content"), str):
        return False
    if "response_kind" in obj or "claims" in obj:
        return True
    nested = _parse_json_value(obj["content"])
    return isinstance(nested, dict) and ("response_kind" in nested or "claims" in nested)


def _turn_from_object(obj: dict[str, Any]) -> tuple[str, AgentModelTurn | None]:
    kind = obj.get("response_kind", "unstructured")
    claims = obj.get("claims", [])
    if claims is None:
        claims = []
    if kind not in _LEGAL_RESPONSE_KINDS or not _claims_ok(claims):
        return "damaged", None
    reason = obj.get("length_exception")
    try:
        return "ok", AgentModelTurn(
            content=str(obj["content"]).strip(),
            response_kind=kind,
            claims=claims,
            length_exception=reason if reason in get_args(LengthException) else None,
        )
    except ValidationError:
        return "damaged", None


def _metadata_disagrees(outer: dict[str, Any], inner: AgentModelTurn) -> bool:
    if "response_kind" in outer and outer.get("response_kind") != inner.response_kind:
        return True
    if "claims" not in outer:
        return False
    claims = outer.get("claims")
    if claims is None:
        claims = []
    if not _claims_ok(claims):
        return True
    parsed = [AgentResearchClaim.model_validate(item).model_dump(mode="json") for item in claims]
    current = [item.model_dump(mode="json") for item in inner.claims]
    return parsed != current


def _resolve_payload(obj: dict[str, Any], depth: int = 0) -> tuple[str, AgentModelTurn | None]:
    """Restore at most two envelope layers. Disagreeing layers are a conflict."""
    content = obj.get("content")
    if not isinstance(content, str):
        return "damaged", None
    if depth < 1:
        nested = _parse_json_value(content)
        if _is_protocol_object(nested):
            status, inner = _resolve_payload(nested, depth + 1)
            if status != "ok" or inner is None:
                return ("damaged" if status == "not" else status), None
            explicit = "response_kind" in obj or "claims" in obj
            if explicit and _metadata_disagrees(obj, inner):
                return "conflict", None
            if explicit:
                outer_status, _outer = _turn_from_object(obj)
                if outer_status != "ok":
                    return "damaged", None
            return "ok", inner
    return _turn_from_object(obj)


def _outside_class(before: str, after: str) -> str:
    if not _WRAPPER_TEXT.fullmatch(after):
        return "prose"
    core = re.sub(r"```(?:json)?", "", before, flags=re.IGNORECASE).strip("` \t\r\n")
    if not core:
        return "wrapper"
    if len(core) <= 40 and "\n\n" not in core and "[" not in core and "{" not in core:
        return "short"
    return "prose"


def _truncated_envelope(raw: str) -> bool:
    """True only when the content string survived but the object never closed.

    A second complete object after the first one is a conflict, not truncation.
    Salvage can read the first content either way, so closure decides.
    """
    body = _fence_body(raw) if raw.strip().startswith("```") else raw
    body = body.strip()
    if _salvage_truncated_envelope(body) is None:
        return False
    try:
        _value, _end = json.JSONDecoder(strict=False).raw_decode(body)
    except json.JSONDecodeError:
        return True
    return False


def _classify_mixed(raw: str) -> tuple[str, AgentModelTurn | None]:
    decoder = json.JSONDecoder(strict=False)
    pos = 0
    envelopes: list[AgentModelTurn] = []
    before: list[str] = []
    after: list[str] = []
    saw = False
    ordinary = False
    damaged = False
    while pos < len(raw):
        brace = raw.find("{", pos)
        if brace < 0:
            (after if saw else before).append(raw[pos:])
            break
        if brace > pos:
            (after if saw else before).append(raw[pos:brace])
        try:
            obj, end = decoder.raw_decode(raw, brace)
        except json.JSONDecodeError:
            (after if saw else before).append(raw[brace])
            pos = brace + 1
            continue
        if _is_protocol_object(obj):
            status, turn = _resolve_payload(obj)
            if status == "ok" and turn is not None:
                envelopes.append(turn)
            else:
                damaged = True
            saw = True
        else:
            ordinary = True
            (after if saw else before).append(raw[brace:end])
        pos = end
    if damaged or len(envelopes) > 1:
        return "refuse", None
    if not envelopes:
        if (
            not _truncated_envelope(raw)
            and _PROTOCOL_FRAGMENT.search(raw) is not None
            and ('"claims"' in raw or '"response_kind"' in raw)
        ):
            return "refuse", None
        return "none", None
    if len(envelopes) == 1 and _duplicates_envelope(
        "".join(before), "".join(after), envelopes[0].content or ""
    ):
        return "unique", envelopes[0]
    if ordinary or _outside_class("".join(before), "".join(after)) == "prose":
        return "refuse", None
    return "unique", envelopes[0]


def _flat_text(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _duplicates_envelope(before: str, after: str, content: str) -> bool:
    """The model repeated the same answer as prose and then as one envelope."""
    prose = re.sub(r"```json\s*$", "", before, flags=re.IGNORECASE).strip()
    trailing = after.strip()
    if trailing.startswith("```"):
        trailing = trailing[3:].strip()
    if trailing or not prose or not content:
        return False
    prose_flat = _flat_text(prose)
    inner_flat = _flat_text(content)
    if prose_flat == inner_flat:
        return True
    # A copied envelope often repeats the opening of the prose answer.
    opening = inner_flat[:40]
    return len(opening) >= 12 and opening in prose_flat


def _classify_final_envelope(raw: str) -> tuple[str, AgentModelTurn | None]:
    payload = _whole_json_payload(raw)
    if isinstance(payload, dict) and "content" in payload:
        if not isinstance(payload.get("content"), str):
            if "claims" in payload or "response_kind" in payload:
                return "refuse", None
            return "none", None
        status, turn = _resolve_payload(payload)
        if status == "ok" and turn is not None:
            return "unique", turn
        if status in {"damaged", "conflict"}:
            return "refuse", None
        return "none", None
    if _truncated_envelope(raw):
        return "none", None
    return _classify_mixed(raw)


def _extract_final_envelope(raw: str) -> AgentModelTurn | None:
    """Unique envelope, or the safe clarification when an envelope cannot be classified.

    None means the text is not an envelope. Callers then keep navigation, salvage,
    and the long research-draft paths.
    """
    status, turn = _classify_final_envelope(raw)
    if status == "unique" and turn is not None:
        return turn
    if status == "refuse":
        _LOG.warning("unclassified model reply (len=%d): %r", len(raw), raw[:400])
        return AgentModelTurn(
            content=UNCLASSIFIED_REPLY_TEXT,
            response_kind="clarification",
        )
    return None
