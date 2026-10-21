"""Validation, dispatch, and sanitization for registered Agent tools."""

from __future__ import annotations

import asyncio

import re
from typing import Any

from pydantic import BaseModel, ValidationError

from ...models.agent import AgentToolError, AgentToolResult
from .contracts import AgentToolContext, AgentToolDefinition

_SENSITIVE_KEYS = {
    "api_key",
    "apikey",
    "authorization",
    "base_url",
    "credential",
    "password",
    "secret",
    "token",
    "access_token",
    "refresh_token",
    "private_key",
}
# Bare "key" / "path" are too broad (section.key, file path metadata). Keep
# value-level scrubbers below for credentials embedded in strings.
_WINDOWS_PATH = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/][^\s'\"]+")
_UNC_PATH = re.compile(r"\\\\[^\\\s]+\\[^\s'\"]+")
_FILE_URI = re.compile(r"\bfile:/+[^\s'\"]+", re.IGNORECASE)
_FORWARD_UNC_PATH = re.compile(r"(?<![:/])//[^/\s]+/[^\s'\"]+")
# A path segment starts with an ASCII name character and never contains CJK text, so
# prose such as 「复现难度/可复现性」 or 「0.50/0.44」 is not swallowed as a path.
# A path either starts at a token boundary (space, quote, bracket, line start), or — when glued to
# CJK prose — has at least two segments. "延迟/FPS" and "复现难度/可复现性" are prose, not paths.
_CJK = "\u3000-\u9fff\uff00-\uffef"
_UNIX_PATH = re.compile(
    rf"(?<![A-Za-z0-9:/{_CJK}])/(?!/)(?=[A-Za-z._~])[^\s'\"{_CJK}]+"
    rf"|(?<=[{_CJK}])/(?=[A-Za-z._~])[^\s'\"{_CJK}/]+/[^\s'\"{_CJK}]+"
)
_CREDENTIAL = re.compile(
    r"\b(?:bearer\s+[^\s,;]+|(?:credential|api[_ -]?key|token|secret|password|"
    r"authorization|auth|base[_ -]?url)\s*[:=]\s*[^\s,;]+)",
    re.IGNORECASE,
)
_URL_USERINFO = re.compile(
    r"https?://[^/\s@]+@[^\s'\"]+",
    re.IGNORECASE,
)
_KNOWN_TOKEN = re.compile(
    r"\b(?:sk-(?:proj-)?[A-Za-z0-9_-]{8,}|ghp_[A-Za-z0-9]{20,}|"
    r"github_pat_[A-Za-z0-9_]{20,}|xox[aboprs]-[A-Za-z0-9-]{10,}|"
    r"AKIA[0-9A-Z]{16}|eyJ[A-Za-z0-9_-]*\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)\b"
)
_TRACEBACK = re.compile(r"Traceback \(most recent call last\):.*", re.DOTALL)


# Long-running mutations (report regeneration runs a multi-call writer pipeline; a paper
# scout searches and writes the ledger) get a generous ceiling: cancelling them early would
# leave their effect ambiguous. Reads should be quick.
_LONG_RUNNING = frozenset({
    "report_manage.request_regeneration",
    "report_manage.rewrite_sentence",
    "research_read.scout_papers",
})
READ_TIMEOUT_S = 120.0
MUTATION_TIMEOUT_S = 300.0
LONG_RUNNING_TIMEOUT_S = 1200.0


def timeout_for(definition: Any) -> float:
    if getattr(definition, "timeout_s", None):
        return float(definition.timeout_s)
    if definition.name in _LONG_RUNNING:
        return LONG_RUNNING_TIMEOUT_S
    return MUTATION_TIMEOUT_S if definition.mutating else READ_TIMEOUT_S


def sanitize_summary(value: Any, *, max_chars: int = 1000) -> Any:
    def clean(item: Any, key: str | None = None) -> Any:
        if key and key.lower() in _SENSITIVE_KEYS:
            return "[redacted]"
        if isinstance(item, dict):
            return {str(k): clean(v, str(k)) for k, v in item.items()}
        if isinstance(item, list):
            return [clean(entry) for entry in item]
        if isinstance(item, tuple):
            return [clean(entry) for entry in item]
        if isinstance(item, str):
            text = _TRACEBACK.sub("[redacted]", item)
            text = _URL_USERINFO.sub("[redacted]", text)
            text = _FILE_URI.sub("[redacted]", text)
            text = _WINDOWS_PATH.sub("[redacted]", text)
            text = _UNC_PATH.sub("[redacted]", text)
            text = _FORWARD_UNC_PATH.sub("[redacted]", text)
            text = _UNIX_PATH.sub("[redacted]", text)
            text = _CREDENTIAL.sub("[redacted]", text)
            text = _KNOWN_TOKEN.sub("[redacted]", text)
            return text[:max_chars]
        if isinstance(item, (int, float, bool)) or item is None:
            return item
        return str(item)[:max_chars]

    return clean(value)


def _error(code: str, message: str, resolution: str, retryable: bool):
    return AgentToolResult[Any](
        ok=False,
        evidence_ids=[],
        requires_approval=False,
        error=AgentToolError(
            code=code,
            message=message,
            resolution=resolution,
            retryable=retryable,
        ),
    )


class AgentToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, AgentToolDefinition[Any, Any]] = {}

    def register(self, definition: AgentToolDefinition[Any, Any]) -> None:
        if definition.qualified_name in self._tools:
            raise ValueError(f"duplicate tool: {definition.qualified_name}")
        self._tools[definition.qualified_name] = definition

    def get(self, name: str, version: str) -> AgentToolDefinition[Any, Any]:
        try:
            return self._tools[f"{name}@{version}"]
        except KeyError as exc:
            raise LookupError(f"unknown tool: {name}@{version}") from exc

    def all(self) -> list[AgentToolDefinition[Any, Any]]:
        return list(self._tools.values())

    async def invoke(
        self,
        *,
        skill_id: str,
        skill_version: str,
        allowed_tools: frozenset[str],
        tool_name: str,
        tool_version: str,
        context: AgentToolContext,
        arguments: dict[str, Any],
    ) -> AgentToolResult[Any]:
        qualified = f"{tool_name}@{tool_version}"
        if qualified not in allowed_tools:
            return _error(
                "TOOL_NOT_ALLOWED",
                "The selected skill cannot call this tool",
                f"Select a tool allowed by {skill_id}@{skill_version}",
                False,
            )
        try:
            definition = self.get(tool_name, tool_version)
        except LookupError:
            return _error(
                "TOOL_NOT_FOUND",
                "The requested tool version is not registered",
                "Select a registered tool name and version",
                False,
            )
        try:
            parsed = definition.args_model.model_validate(arguments)
        except ValidationError:
            return _error(
                "INVALID_TOOL_ARGUMENTS",
                "Tool arguments did not match the registered schema",
                "Correct the arguments using the published JSON schema",
                True,
            )
        timeout = timeout_for(definition)
        try:
            result = await asyncio.wait_for(definition.handler(context, parsed), timeout)
        except asyncio.TimeoutError:
            return AgentToolResult[Any](
                ok=False,
                error=AgentToolError(
                    code="TOOL_TIMEOUT",
                    message=f"{tool_name} did not finish within {int(timeout)} s",
                    resolution=(
                        "Its effect is unknown: do not retry it now; tell the user it timed out "
                        "and suggest checking the task page"
                        if definition.mutating
                        else "Retry once with a narrower request, or answer from what you have"
                    ),
                    retryable=not definition.mutating,
                    user_message="这一步太久没有返回，已停止等待。",
                    user_next=(
                        "稍后到任务页确认是否已经生效，再决定要不要重试。"
                        if definition.mutating
                        else "稍后重试，或换个更具体的问法。"
                    ),
                ),
            )
        except Exception:
            return _error(
                "TOOL_EXECUTION_FAILED",
                "The tool could not complete",
                "Inspect the task state and retry only when safe",
                False,
            )
        if result.ok and result.data is not None:
            try:
                validated = definition.data_model.model_validate(result.data)
            except ValidationError:
                return _error(
                    "INVALID_TOOL_RESULT",
                    "Tool output did not match the registered schema",
                    "Fix the tool handler contract before retrying",
                    False,
                )
            result = result.model_copy(update={"data": validated})
        return result
