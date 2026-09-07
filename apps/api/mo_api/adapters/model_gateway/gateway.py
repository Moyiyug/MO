"""ModelGateway：按 capability 路由 + litellm 调用（PRD F-012）。"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from functools import lru_cache
from typing import Any

from ...config import get_settings
from ...models.model import (
    ModelAssistantTurn,
    ModelProfile,
    ModelToolCall,
    ModelToolDefinition,
)
from .profiles import ModelConfigError, ProfileStore, get_profile_store

logger = logging.getLogger("mo_api.model_gateway")


class ModelCallError(Exception):
    """模型调用失败（脱敏，不含 key/堆栈）。"""

    def __init__(
        self,
        message: str = "model request failed",
        *,
        code: str = "MODEL_CALL_FAILED",
    ) -> None:
        super().__init__(message)
        self.code = code


def _provider_failure(exc: Exception) -> tuple[str, bool]:
    """Return a safe code and whether the provider request may be retried."""
    if isinstance(exc, TimeoutError):
        return "MODEL_TIMEOUT", True

    try:
        from litellm import exceptions as litellm_exc
    except ImportError:
        return "MODEL_CALL_FAILED", True

    def exception_types(*names: str) -> tuple[type[BaseException], ...]:
        return tuple(
            error_type
            for name in names
            if isinstance((error_type := getattr(litellm_exc, name, None)), type)
        )

    rules: tuple[tuple[tuple[type[BaseException], ...], str, bool], ...] = (
        (
            exception_types("AuthenticationError", "PermissionDeniedError"),
            "MODEL_AUTH_FAILED",
            False,
        ),
        (
            exception_types(
                "BadRequestError",
                "InvalidRequestError",
                "ContentPolicyViolationError",
            ),
            "MODEL_REQUEST_INVALID",
            False,
        ),
        (exception_types("NotFoundError"), "MODEL_NOT_FOUND", False),
        (exception_types("Timeout"), "MODEL_TIMEOUT", True),
        (
            exception_types(
                "RateLimitError",
                "ServiceUnavailableError",
                "InternalServerError",
                "APIConnectionError",
            ),
            "MODEL_UPSTREAM_UNAVAILABLE",
            True,
        ),
    )
    for error_types, code, retryable in rules:
        if error_types and isinstance(exc, error_types):
            return code, retryable
    return "MODEL_CALL_FAILED", True


_CAPABILITY_CHECKS: list[tuple[str, str]] = [
    ("need_reasoning", "reasoning"),
    ("need_vision", "vision"),
    ("need_json", "json_mode"),
    ("long_context", "long_context"),
    ("need_tool_calling", "tool_calling"),
]


class ModelGateway:
    def __init__(self, store: ProfileStore) -> None:
        self.store = store
        settings = get_settings()
        self.timeout_seconds = settings.model_call_timeout_seconds
        self.max_retries = settings.model_call_max_retries

    def select(
        self,
        *,
        need_reasoning: bool = False,
        need_vision: bool = False,
        need_json: bool = False,
        long_context: bool = False,
        need_tool_calling: bool = False,
        profile_id: str | None = None,
    ) -> ModelProfile:
        if profile_id:
            profile = self.store.by_id(profile_id)
            if profile is None:
                raise ModelConfigError(f"unknown model profile: {profile_id}")
            self._ensure_capabilities(
                profile,
                need_reasoning=need_reasoning,
                need_vision=need_vision,
                need_json=need_json,
                long_context=long_context,
                need_tool_calling=need_tool_calling,
            )
            return profile

        requirements = {
            "need_reasoning": need_reasoning,
            "need_vision": need_vision,
            "need_json": need_json,
            "long_context": long_context,
            "need_tool_calling": need_tool_calling,
        }

        preferred_ids = self._preferred_profile_ids(requirements)
        for pid in preferred_ids:
            profile = self.store.by_id(pid)
            if profile and self._matches_requirements(profile, requirements):
                return profile

        for profile in self.store.all():
            if self._matches_requirements(profile, requirements):
                return profile

        missing = self._missing_capability_message(requirements)
        raise ModelConfigError(
            f"no model profile satisfies required capabilities ({missing}); "
            "add a matching profile in model_profiles.json"
        )

    def _preferred_profile_ids(self, requirements: dict[str, bool]) -> list[str]:
        """返回 default_routes 中按 key 出现顺序归约出引用到的所有 profile ID（去重）。

        调用方 select() 会对每个候选执行 _matches_requirements 过滤，
        因此该方法只需返回有优先级的候选 ID 列表——能力匹配由调用方负责。
        """
        seen: set[str] = set()
        result: list[str] = []
        for pid in self.store.default_routes.values():
            if pid not in seen:
                seen.add(pid)
                result.append(pid)
        return result

    def _matches_requirements(
        self, profile: ModelProfile, requirements: dict[str, bool]
    ) -> bool:
        caps = profile.capabilities
        if requirements.get("need_reasoning") and not caps.reasoning:
            return False
        if requirements.get("need_vision") and not caps.vision:
            return False
        if requirements.get("need_json") and not caps.json_mode:
            return False
        if requirements.get("long_context") and not caps.long_context:
            return False
        if requirements.get("need_tool_calling") and not caps.tool_calling:
            return False
        return True

    def _ensure_capabilities(
        self,
        profile: ModelProfile,
        *,
        need_reasoning: bool,
        need_vision: bool,
        need_json: bool,
        long_context: bool,
        need_tool_calling: bool = False,
    ) -> None:
        requirements = {
            "need_reasoning": need_reasoning,
            "need_vision": need_vision,
            "need_json": need_json,
            "long_context": long_context,
            "need_tool_calling": need_tool_calling,
        }
        if not self._matches_requirements(profile, requirements):
            missing = self._missing_capability_message(requirements)
            raise ModelConfigError(
                f"profile {profile.id} does not satisfy required capabilities ({missing})"
            )

    @staticmethod
    def _missing_capability_message(requirements: dict[str, bool]) -> str:
        parts: list[str] = []
        for req_key, cap_attr in _CAPABILITY_CHECKS:
            if requirements.get(req_key):
                parts.append(cap_attr)
        return ", ".join(parts) if parts else "none"

    async def complete(
        self,
        profile: ModelProfile,
        messages: list[dict[str, Any]],
        *,
        max_tokens: int = 16,
        temperature: float | None = None,
        timeout: float | None = None,
        json_mode: bool = False,
        retry_ambiguous: bool = True,
    ) -> str:
        api_key = self.store.resolve_api_key(profile)
        base_url = self.store.resolve_base_url(profile)
        temp = temperature if temperature is not None else profile.default_temperature

        try:
            litellm = self._import_litellm()
        except ModelConfigError:
            raise
        except Exception as exc:
            raise ModelConfigError(
                "litellm is not available; install litellm to enable model calls"
            ) from exc

        call_timeout = timeout if timeout is not None else float(self.timeout_seconds)
        retry_count = self.max_retries if retry_ambiguous else 0
        last_code = "MODEL_CALL_FAILED"
        for attempt in range(retry_count + 1):
            try:
                kwargs: dict[str, Any] = {
                    "model": f"{profile.provider}/{profile.model_name}",
                    "messages": messages,
                    "api_key": api_key,
                    "max_tokens": max_tokens,
                    "timeout": call_timeout,
                }
                if base_url:
                    kwargs["api_base"] = base_url
                if temp is not None:
                    kwargs["temperature"] = temp
                if profile.reasoning_effort is not None:
                    kwargs["reasoning_effort"] = profile.reasoning_effort
                if json_mode and profile.capabilities.json_mode:
                    kwargs["response_format"] = {"type": "json_object"}

                response = await asyncio.to_thread(litellm.completion, **kwargs)
                return self._normalize_text_response(response)
            except ModelCallError:
                raise
            except Exception as exc:
                # 认证/参数/资源不存在等永久性错误不重试，直接抛出
                code, retryable = _provider_failure(exc)
                last_code = code
                logger.warning(
                    "model call failed code=%s attempt=%s profile_id=%s",
                    code,
                    attempt + 1,
                    profile.id,
                )
                if not retryable or attempt >= retry_count:
                    raise ModelCallError(code=code) from None
                await asyncio.sleep(0.5 * (2**attempt))

        raise ModelCallError(code=last_code) from None

    async def complete_with_tools(
        self,
        profile: ModelProfile,
        messages: list[dict[str, Any]],
        *,
        tools: list[ModelToolDefinition],
        max_tokens: int = 1024,
        temperature: float | None = None,
        timeout: float | None = None,
        retry_ambiguous: bool = True,
    ) -> ModelAssistantTurn:
        """Run one provider-neutral tool-calling turn through LiteLLM."""
        self._ensure_capabilities(
            profile,
            need_reasoning=False,
            need_vision=False,
            need_json=False,
            long_context=False,
            need_tool_calling=True,
        )
        api_key = self.store.resolve_api_key(profile)
        base_url = self.store.resolve_base_url(profile)
        temp = temperature if temperature is not None else profile.default_temperature
        litellm = self._import_litellm()
        call_timeout = timeout if timeout is not None else float(self.timeout_seconds)
        provider_tools = [tool.to_provider_schema() for tool in tools]

        retry_count = self.max_retries if retry_ambiguous else 0
        last_code = "MODEL_CALL_FAILED"
        for attempt in range(retry_count + 1):
            try:
                kwargs: dict[str, Any] = {
                    "model": f"{profile.provider}/{profile.model_name}",
                    "messages": messages,
                    "api_key": api_key,
                    "max_tokens": max_tokens,
                    "timeout": call_timeout,
                    "tools": provider_tools,
                    "tool_choice": "auto",
                }
                if base_url:
                    kwargs["api_base"] = base_url
                if temp is not None:
                    kwargs["temperature"] = temp
                if profile.reasoning_effort is not None:
                    kwargs["reasoning_effort"] = profile.reasoning_effort
                response = await asyncio.to_thread(litellm.completion, **kwargs)
                return self._normalize_tool_response(response)
            except ModelCallError:
                raise
            except Exception as exc:
                code, retryable = _provider_failure(exc)
                last_code = code
                logger.warning(
                    "tool model call failed code=%s attempt=%s profile_id=%s",
                    code,
                    attempt + 1,
                    profile.id,
                )
                if not retryable or attempt >= retry_count:
                    raise ModelCallError(code=code) from None
                await asyncio.sleep(0.5 * (2**attempt))

        raise ModelCallError(code=last_code) from None

    @staticmethod
    def _normalize_tool_response(response: Any) -> ModelAssistantTurn:
        try:
            message = response.choices[0].message
        except (AttributeError, IndexError, KeyError, TypeError):
            raise ModelCallError(
                "model returned an invalid response",
                code="MODEL_RESPONSE_INVALID",
            ) from None
        return ModelGateway._normalize_tool_turn(message)

    @staticmethod
    def _normalize_text_response(response: Any) -> str:
        try:
            content = response.choices[0].message.content
        except (AttributeError, IndexError, KeyError, TypeError):
            raise ModelCallError(
                "model returned an invalid response",
                code="MODEL_RESPONSE_INVALID",
            ) from None
        if content is None:
            return ""
        if not isinstance(content, str):
            raise ModelCallError(
                "model returned an invalid response",
                code="MODEL_RESPONSE_INVALID",
            )
        return content

    @staticmethod
    def _normalize_tool_turn(message: Any) -> ModelAssistantTurn:
        def field(value: Any, name: str, default: Any = None) -> Any:
            return value.get(name, default) if isinstance(value, dict) else getattr(value, name, default)

        calls: list[ModelToolCall] = []
        for raw_call in field(message, "tool_calls", []) or []:
            function = field(raw_call, "function")
            raw_arguments = field(function, "arguments", "{}")
            try:
                arguments = (
                    json.loads(raw_arguments)
                    if isinstance(raw_arguments, str)
                    else dict(raw_arguments)
                )
            except (json.JSONDecodeError, TypeError, ValueError):
                raise ModelCallError(
                    "model returned invalid tool arguments; retry with a valid registered schema",
                    code="MODEL_RESPONSE_INVALID",
                ) from None
            if not isinstance(arguments, dict):
                raise ModelCallError(
                    "model returned invalid tool arguments; retry with a JSON object",
                    code="MODEL_RESPONSE_INVALID",
                )
            try:
                calls.append(
                    ModelToolCall(
                        id=str(field(raw_call, "id", "")),
                        name=str(field(function, "name", "")),
                        arguments=arguments,
                    )
                )
            except Exception:
                raise ModelCallError(
                    "model returned an invalid tool call",
                    code="MODEL_RESPONSE_INVALID",
                ) from None
        try:
            return ModelAssistantTurn(content=field(message, "content"), tool_calls=calls)
        except Exception:
            raise ModelCallError(
                "model returned an invalid response",
                code="MODEL_RESPONSE_INVALID",
            ) from None

    @staticmethod
    def _import_litellm() -> Any:
        try:
            import litellm
        except ImportError as exc:
            raise ModelConfigError(
                "litellm is not installed; run pip install litellm"
            ) from exc
        litellm.suppress_debug_info = True
        return litellm

    async def test_profile(self, profile: ModelProfile) -> tuple[bool, str, int]:
        """最小真实请求验证连通性。"""
        started = time.perf_counter()
        try:
            content = await self.complete(
                profile,
                [{"role": "user", "content": "ping"}],
                max_tokens=1,
            )
            latency_ms = int((time.perf_counter() - started) * 1000)
            preview = (content or "").strip()[:32]
            return True, f"ok: {preview or 'empty response'}", latency_ms
        except ModelConfigError:
            raise
        except ModelCallError as exc:
            latency_ms = int((time.perf_counter() - started) * 1000)
            return False, str(exc), latency_ms


@lru_cache
def get_model_gateway() -> ModelGateway:
    return ModelGateway(get_profile_store())


def reset_model_gateway_cache() -> None:
    if hasattr(get_model_gateway, "cache_clear"):
        get_model_gateway.cache_clear()
