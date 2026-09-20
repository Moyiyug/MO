"""Vendor request translation tests (PRD F-012 / GW-007)."""

from __future__ import annotations

from typing import Any

from mo_api.adapters.model_gateway.vendor import build_completion_kwargs
from mo_api.models.model import ModelCapability, ModelProfile, ThinkingLevel

_MESSAGES = [{"role": "user", "content": "hi"}]
_API_KEY = "test-key"


def _flash() -> ModelProfile:
    return ModelProfile(
        id="deepseek-flash",
        provider="deepseek",
        model_name="deepseek-flash",
        api_key_env="DEEPSEEK_API_KEY",
        capabilities=ModelCapability(
            text=True, json_mode=True, tool_calling=True, long_context=True
        ),
        default_temperature=0.1,
    )


def _pro() -> ModelProfile:
    return ModelProfile(
        id="deepseek-reasoning",
        provider="deepseek",
        model_name="deepseek-v4-pro",
        api_key_env="DEEPSEEK_API_KEY",
        capabilities=ModelCapability(
            text=True,
            reasoning=True,
            json_mode=True,
            tool_calling=True,
            long_context=True,
        ),
        default_temperature=0.3,
        reasoning_effort="high",
    )


def _kimi(*, model_name: str = "kimi-k2.6") -> ModelProfile:
    return ModelProfile(
        id="kimi-vision",
        provider="moonshot",
        model_name=model_name,
        api_key_env="KIMI_API_KEY",
        capabilities=ModelCapability(
            text=True,
            vision=True,
            video=True,
            tool_calling=True,
            json_mode=False,
            long_context=True,
        ),
        default_temperature=1.0,
    )


def _other() -> ModelProfile:
    return ModelProfile(
        id="qwen-embedding-vision-flash",
        provider="dashscope",
        model_name="tongyi-embedding-vision-flash",
        api_key_env="QWEN_API_KEY",
        capabilities=ModelCapability(text=True, json_mode=True),
        default_temperature=0.2,
    )


def _kwargs(
    profile: ModelProfile,
    *,
    thinking: ThinkingLevel = ThinkingLevel.OFF,
    json_mode: bool = False,
    max_tokens: int = 16,
    timeout: float = 30.0,
    api_key: str = _API_KEY,
    base_url: str | None = None,
    temperature: float | None = None,
    tools: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return build_completion_kwargs(
        profile,
        messages=_MESSAGES,
        thinking=thinking,
        json_mode=json_mode,
        max_tokens=max_tokens,
        timeout=timeout,
        api_key=api_key,
        base_url=base_url,
        temperature=temperature,
        tools=tools,
    )


def test_flash_off_sends_disabled_thinking_and_none_effort() -> None:
    kwargs = _kwargs(_flash(), thinking=ThinkingLevel.OFF)
    assert kwargs["model"] == "deepseek/deepseek-flash"
    assert kwargs["extra_body"]["thinking"]["type"] == "disabled"
    assert kwargs["reasoning_effort"] == "none"
    assert kwargs["num_retries"] == 0
    assert kwargs["messages"] == _MESSAGES
    assert kwargs["api_key"] == _API_KEY
    assert kwargs["max_tokens"] == 16
    assert kwargs["timeout"] == 30.0


def test_pro_high_sends_enabled_thinking_and_high_effort() -> None:
    kwargs = _kwargs(_pro(), thinking=ThinkingLevel.HIGH)
    assert kwargs["model"] == "deepseek/deepseek-v4-pro"
    assert kwargs["extra_body"]["thinking"]["type"] == "enabled"
    assert kwargs["reasoning_effort"] == "high"


def test_deepseek_low_and_max_send_enabled_with_matching_effort() -> None:
    low = _kwargs(_flash(), thinking=ThinkingLevel.LOW)
    assert low["extra_body"]["thinking"]["type"] == "enabled"
    assert low["reasoning_effort"] == "low"

    maximum = _kwargs(_pro(), thinking=ThinkingLevel.MAX)
    assert maximum["extra_body"]["thinking"]["type"] == "enabled"
    assert maximum["reasoning_effort"] == "max"


def test_deepseek_off_overrides_profile_reasoning_effort() -> None:
    kwargs = _kwargs(_pro(), thinking=ThinkingLevel.OFF)
    assert kwargs["extra_body"]["thinking"]["type"] == "disabled"
    assert kwargs["reasoning_effort"] == "none"


def test_kimi_forces_temperature_1_and_omits_thinking() -> None:
    kwargs = _kwargs(_kimi(), thinking=ThinkingLevel.HIGH, temperature=0.2)
    assert kwargs["model"] == "moonshot/kimi-k2.6"
    assert kwargs["temperature"] == 1
    extra_body = kwargs.get("extra_body")
    assert extra_body is None or "thinking" not in extra_body
    assert "reasoning_effort" not in kwargs


def test_kimi_k26_prefix_forces_temperature_1() -> None:
    kwargs = _kwargs(_kimi(model_name="kimi-k2.6-preview"), temperature=0.7)
    assert kwargs["temperature"] == 1


def test_kimi_default_temperature_is_1_when_caller_omits_it() -> None:
    kwargs = _kwargs(_kimi(), temperature=None)
    assert kwargs["temperature"] == 1


def test_json_mode_adds_response_format_only_when_capable() -> None:
    flash = _kwargs(_flash(), json_mode=True)
    assert flash["response_format"] == {"type": "json_object"}
    assert flash["extra_body"]["thinking"]["type"] == "disabled"

    kimi = _kwargs(_kimi(), json_mode=True)
    assert "response_format" not in kimi

    other = _kwargs(_other(), json_mode=True)
    assert other["response_format"] == {"type": "json_object"}
    extra_body = other.get("extra_body")
    assert extra_body is None or "thinking" not in extra_body
    assert "reasoning_effort" not in other


def test_api_base_and_tools_passthrough() -> None:
    tools = [
        {
            "type": "function",
            "function": {"name": "lookup", "parameters": {"type": "object"}},
        }
    ]
    kwargs = _kwargs(
        _flash(),
        base_url="https://api.example.test/v1",
        tools=tools,
        temperature=0.5,
    )
    assert kwargs["api_base"] == "https://api.example.test/v1"
    assert kwargs["tools"] == tools
    assert kwargs["temperature"] == 0.5
    assert "api_base" not in _kwargs(_flash(), base_url=None)
    assert "tools" not in _kwargs(_flash(), tools=None)
