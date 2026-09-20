"""LiteLLM 请求按供应商翻译（PRD F-012 / GW-007）。"""

from __future__ import annotations

from typing import Any

from ...models.model import ModelProfile, ThinkingLevel

_KIMI_K26_PREFIX = "kimi-k2.6"
_KIMI_K26_TEMPERATURE = 1.0

# DeepSeek must send extra_body.thinking AND reasoning_effort together (GW-007).
_DEEPSEEK_THINKING: dict[ThinkingLevel, tuple[str, str]] = {
    ThinkingLevel.OFF: ("disabled", "none"),
    ThinkingLevel.LOW: ("enabled", "low"),
    ThinkingLevel.HIGH: ("enabled", "high"),
    ThinkingLevel.MAX: ("enabled", "max"),
}


def build_completion_kwargs(
    profile: ModelProfile,
    *,
    messages: list[dict[str, Any]],
    thinking: ThinkingLevel,
    json_mode: bool,
    max_tokens: int,
    timeout: float,
    api_key: str,
    base_url: str | None,
    temperature: float | None,
    tools: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Return LiteLLM acompletion kwargs. Never include secrets in logs."""
    kwargs: dict[str, Any] = {
        "model": f"{profile.provider}/{profile.model_name}",
        "messages": messages,
        "api_key": api_key,
        "max_tokens": max_tokens,
        "timeout": timeout,
        "num_retries": 0,
    }
    if base_url:
        kwargs["api_base"] = base_url

    resolved_temperature = _resolve_temperature(profile, temperature)
    if resolved_temperature is not None:
        kwargs["temperature"] = resolved_temperature

    if profile.provider == "deepseek":
        thinking_type, effort = _DEEPSEEK_THINKING[ThinkingLevel(thinking)]
        kwargs["extra_body"] = {"thinking": {"type": thinking_type}}
        kwargs["reasoning_effort"] = effort

    if json_mode and profile.capabilities.json_mode:
        kwargs["response_format"] = {"type": "json_object"}

    if tools is not None:
        kwargs["tools"] = tools

    return kwargs


def _resolve_temperature(
    profile: ModelProfile, temperature: float | None
) -> float | None:
    if profile.provider == "moonshot" and profile.model_name.startswith(
        _KIMI_K26_PREFIX
    ):
        return _KIMI_K26_TEMPERATURE
    if temperature is not None:
        return temperature
    return profile.default_temperature
