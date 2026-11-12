"""ModelGateway：按 capability 路由 + litellm 调用（PRD F-012）。"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable
from contextvars import ContextVar
from enum import StrEnum
from functools import lru_cache
from typing import Any

from ...config import get_settings
from ...models.model import (
    ModelAssistantTurn,
    ModelProfile,
    ModelRole,
    ModelToolCall,
    ModelToolDefinition,
    ThinkingLevel,
)
from .profiles import ModelConfigError, ProfileStore, get_profile_store
from .recipes import CallRecipe, get_recipe
from .tool_names import ToolNameMap
from .vendor import build_completion_kwargs
from . import cache_telemetry
from .cache_telemetry import call_site

logger = logging.getLogger("mo_api.model_gateway")


def _decode_tool_turn(turn: ModelAssistantTurn, name_map: ToolNameMap) -> ModelAssistantTurn:
    """Map provider-safe tool names back to MO's registered tool names."""
    if not turn.tool_calls:
        return turn
    return turn.model_copy(
        update={
            "tool_calls": [
                call.model_copy(update={"name": name_map.to_registered(call.name)})
                for call in turn.tool_calls
            ]
        }
    )

def _recipe_call_site(method):
    """Label every provider call of a recipe method with its recipe id (cache telemetry)."""
    import functools

    @functools.wraps(method)
    async def wrapper(self, recipe_id, *args, **kwargs):
        with call_site(recipe_id):
            return await method(self, recipe_id, *args, **kwargs)

    return wrapper


TransportObserver = Callable[[str, int], None]
TransportGuard = Callable[[int], None]
_transport_observer: ContextVar[TransportObserver | None] = ContextVar(
    "mo_transport_observer", default=None
)
_transport_guard: ContextVar[TransportGuard | None] = ContextVar(
    "mo_transport_guard", default=None
)
_transport_request: ContextVar[dict[str, str | int] | None] = ContextVar(
    "mo_transport_request", default=None
)
_timeout_cap: ContextVar[float | None] = ContextVar(
    "mo_report_timeout_cap", default=None
)
_SAFE_FINISH_REASONS = {"stop", "length", "max_tokens", "content_filter", "tool_calls", "function_call"}
_provider_response_meta: ContextVar[dict[str, object] | None] = ContextVar(
    "mo_provider_response_meta", default=None
)


def _append_usage_ledger(token_usage: dict[str, int], finish: str | None) -> None:
    """Opt-in local usage ledger (``MO_USAGE_LOG`` = JSONL path): tokens only, never content."""
    import json
    import os
    import time

    path = os.environ.get("MO_USAGE_LOG")
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({"ts": time.time(), "finish": finish, **token_usage}) + "\n")
    except OSError:
        pass


def note_provider_response(
    *,
    response_arrived: bool | None,
    finish_reason: object = None,
    token_usage: dict[str, int] | None = None,
    record_usage: bool = True,
) -> None:
    """Remember safe response metadata for the current task. The body is not kept."""
    finish = finish_reason if isinstance(finish_reason, str) and finish_reason in _SAFE_FINISH_REASONS else None
    sink = _usage_sink.get()
    if record_usage and sink is not None and token_usage:
        sink.append(dict(token_usage))
    if record_usage and token_usage:
        _append_usage_ledger(token_usage, finish)
    _provider_response_meta.set(
        {
            "response_arrived": response_arrived,
            "finish_reason": finish,
            "token_usage": dict(token_usage) if token_usage else None,
        }
    )


_usage_sink: ContextVar[list | None] = ContextVar("mo_usage_sink", default=None)


def push_usage_sink(sink: list) -> object:
    """Collect token usage of every provider response in this scope (child tasks share the list)."""
    return _usage_sink.set(sink)


def reset_usage_sink(token: object) -> None:
    _usage_sink.reset(token)  # type: ignore[arg-type]


def current_provider_meta() -> dict[str, object] | None:
    value = _provider_response_meta.get()
    return None if value is None else dict(value)


def _safe_token_usage(response: Any) -> dict[str, int] | None:
    usage = response.get("usage") if isinstance(response, dict) else getattr(response, "usage", None)
    if usage is None:
        return None
    cleaned: dict[str, int] = {}
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        raw = usage.get(key) if isinstance(usage, dict) else getattr(usage, key, None)
        if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
            continue
        cleaned[key] = raw
    if cleaned:
        for key in ("prompt_cache_hit_tokens", "prompt_cache_miss_tokens"):
            value = cache_telemetry.cache_usage(response).get(key)
            if value is not None:
                cleaned[key] = value
    return cleaned or None


def push_transport_observer(observer: TransportObserver) -> object:
    """Record each provider attempt for the current task. The token resets the scope."""
    return _transport_observer.set(observer)


def reset_transport_observer(token: object) -> None:
    _transport_observer.reset(token)  # type: ignore[arg-type]


def push_transport_guard(guard: TransportGuard | None) -> object:
    """Install one pre-send guard. An observer must not skip it."""
    return _transport_guard.set(guard)


def reset_transport_guard(token: object) -> None:
    _transport_guard.reset(token)  # type: ignore[arg-type]


def current_transport_request() -> dict[str, str | int] | None:
    """Expose a recipe send's profile and size to the current guard, without the request content."""
    value = _transport_request.get()
    return None if value is None else dict(value)


def push_report_timeout_cap(seconds: float | None) -> object:
    return _timeout_cap.set(seconds)


def reset_report_timeout_cap(token: object) -> None:
    _timeout_cap.reset(token)  # type: ignore[arg-type]


def set_report_timeout_cap(seconds: float | None) -> None:
    """Cap the next provider timeout at the grant's remaining wall time."""
    _timeout_cap.set(seconds)


def _bounded_timeout(call_timeout: float) -> float:
    cap = _timeout_cap.get()
    if cap is None:
        return float(call_timeout)
    return min(float(call_timeout), max(0.0, float(cap)))


class ModelCallFailureKind(StrEnum):
    """Safe provider-failure taxonomy; never includes provider payload text."""

    TIMEOUT = "timeout"
    RATE_LIMIT = "rate_limit"
    CONNECTION = "connection"
    REQUEST = "request"
    PROVIDER = "provider"
    OUTPUT_LIMIT = "output_limit"
    EMPTY_RESPONSE = "empty_response"
    UNKNOWN = "unknown"


_DEFAULT_CODE_BY_KIND: dict[ModelCallFailureKind, str] = {
    ModelCallFailureKind.TIMEOUT: "MODEL_TIMEOUT",
    ModelCallFailureKind.RATE_LIMIT: "MODEL_UPSTREAM_UNAVAILABLE",
    ModelCallFailureKind.CONNECTION: "MODEL_UPSTREAM_UNAVAILABLE",
    ModelCallFailureKind.REQUEST: "MODEL_REQUEST_INVALID",
    ModelCallFailureKind.PROVIDER: "MODEL_UPSTREAM_UNAVAILABLE",
    ModelCallFailureKind.OUTPUT_LIMIT: "MODEL_RESPONSE_INVALID",
    ModelCallFailureKind.EMPTY_RESPONSE: "MODEL_RESPONSE_INVALID",
    ModelCallFailureKind.UNKNOWN: "MODEL_CALL_FAILED",
}


class ModelCallError(Exception):
    """模型调用失败（脱敏，不含 key/堆栈）。"""

    def __init__(
        self,
        summary: str = "model request failed",
        *,
        kind: ModelCallFailureKind = ModelCallFailureKind.UNKNOWN,
        code: str | None = None,
    ) -> None:
        super().__init__(summary)
        self.kind = kind
        self.code = code or _DEFAULT_CODE_BY_KIND[kind]


# Account problems a retry cannot fix: the provider refuses every call until the user acts
# (tops up, fixes the key). They are never retried and are shown as their own message.
ACCOUNT_ERROR_CODES = frozenset({"MODEL_QUOTA_EXHAUSTED", "MODEL_AUTH_FAILED"})
ACCOUNT_ERROR_COPY: dict[str, tuple[str, str]] = {
    "MODEL_QUOTA_EXHAUSTED": (
        "模型账户余额不足，请充值后重试。",
        "到模型服务商控制台充值（或更换有余额的 API Key）后，再重新发起这一步。",
    ),
    "MODEL_AUTH_FAILED": (
        "模型服务认证失败（API Key 无效或无权限），请检查配置后重试。",
        "在设置里检查模型 API Key 与权限，修正后再重新发起这一步。",
    ),
}
# Matched case-insensitively against the provider message; the text itself is never stored.
_QUOTA_MARKERS = (
    "insufficient balance",
    "insufficient_balance",
    "insufficient_quota",
    "insufficient quota",
    "exceeded your current quota",
    "quota exceeded",
    "quota_exceeded",
    "billing",
    "payment required",
    "account balance",
    "arrears",
    "余额不足",
    "欠费",
)


def _status_code(exc: BaseException) -> int | None:
    for attr in ("status_code", "status", "http_status"):
        value = getattr(exc, attr, None)
        if isinstance(value, int):
            return value
    response = getattr(exc, "response", None)
    value = getattr(response, "status_code", None)
    return value if isinstance(value, int) else None


def _account_failure_code(exc: BaseException) -> str | None:
    status = _status_code(exc)
    if status == 402:
        return "MODEL_QUOTA_EXHAUSTED"
    try:
        text = str(exc).casefold()
    except Exception:  # noqa: BLE001
        text = ""
    if any(marker in text for marker in _QUOTA_MARKERS):
        return "MODEL_QUOTA_EXHAUSTED"
    if status in {401, 403}:
        return "MODEL_AUTH_FAILED"
    return None


def account_error_code(exc: BaseException | None) -> str | None:
    """The account code carried anywhere in an exception chain (or its attached failure)."""
    seen: set[int] = set()
    current = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        for value in (getattr(current, "code", None), getattr(current, "failure_code", None)):
            if isinstance(value, str) and value in ACCOUNT_ERROR_CODES:
                return value
        failure = getattr(current, "failure", None)
        for issue in getattr(failure, "issue_codes", ()) or ():
            if issue in ACCOUNT_ERROR_CODES:
                return issue
        current = current.__cause__ or current.__context__
    return None


def _provider_failure(
    exc: Exception,
) -> tuple[ModelCallFailureKind, str, bool]:
    """Return a safe kind, public code, and retry decision from exception type."""
    if isinstance(exc, TimeoutError):
        return ModelCallFailureKind.TIMEOUT, "MODEL_TIMEOUT", False
    account = _account_failure_code(exc)
    if account is not None:
        return ModelCallFailureKind.REQUEST, account, False

    try:
        from litellm import exceptions as litellm_exc
    except ImportError:
        litellm_exc = None

    def exception_types(*names: str) -> tuple[type[BaseException], ...]:
        if litellm_exc is None:
            return ()
        return tuple(
            error_type
            for name in names
            if isinstance((error_type := getattr(litellm_exc, name, None)), type)
        )

    rules: tuple[
        tuple[
            tuple[type[BaseException], ...],
            ModelCallFailureKind,
            str,
            bool,
        ],
        ...,
    ] = (
        (
            exception_types("AuthenticationError", "PermissionDeniedError"),
            ModelCallFailureKind.REQUEST,
            "MODEL_AUTH_FAILED",
            False,
        ),
        (
            exception_types(
                "BadRequestError",
                "InvalidRequestError",
                "ContentPolicyViolationError",
            ),
            ModelCallFailureKind.REQUEST,
            "MODEL_REQUEST_INVALID",
            False,
        ),
        (
            exception_types("NotFoundError"),
            ModelCallFailureKind.REQUEST,
            "MODEL_NOT_FOUND",
            False,
        ),
        (
            exception_types("Timeout"),
            ModelCallFailureKind.TIMEOUT,
            "MODEL_TIMEOUT",
            False,
        ),
        (
            exception_types("RateLimitError"),
            ModelCallFailureKind.RATE_LIMIT,
            "MODEL_UPSTREAM_UNAVAILABLE",
            True,
        ),
        (
            exception_types("APIConnectionError"),
            ModelCallFailureKind.CONNECTION,
            "MODEL_UPSTREAM_UNAVAILABLE",
            True,
        ),
        (
            exception_types(
                "ServiceUnavailableError",
                "InternalServerError",
                "APIError",
            ),
            ModelCallFailureKind.PROVIDER,
            "MODEL_UPSTREAM_UNAVAILABLE",
            True,
        ),
    )
    for error_types, kind, code, retryable in rules:
        if error_types and isinstance(exc, error_types):
            return kind, code, retryable

    # Test doubles and provider-specific subclasses may not inherit LiteLLM's
    # public exceptions. Fall back to the type name without reading its message.
    name = type(exc).__name__.casefold().replace("_", "")
    if "ratelimit" in name:
        return ModelCallFailureKind.RATE_LIMIT, "MODEL_UPSTREAM_UNAVAILABLE", True
    if "timeout" in name:
        return ModelCallFailureKind.TIMEOUT, "MODEL_TIMEOUT", False
    if "connection" in name:
        return ModelCallFailureKind.CONNECTION, "MODEL_UPSTREAM_UNAVAILABLE", True
    if any(marker in name for marker in ("authentication", "permission")):
        return ModelCallFailureKind.REQUEST, "MODEL_AUTH_FAILED", False
    if any(marker in name for marker in ("badrequest", "invalidrequest")):
        return ModelCallFailureKind.REQUEST, "MODEL_REQUEST_INVALID", False
    if "notfound" in name:
        return ModelCallFailureKind.REQUEST, "MODEL_NOT_FOUND", False
    if any(
        marker in name
        for marker in ("serviceunavailable", "internalserver", "apierror", "servererror")
    ):
        return ModelCallFailureKind.PROVIDER, "MODEL_UPSTREAM_UNAVAILABLE", True
    return ModelCallFailureKind.UNKNOWN, "MODEL_CALL_FAILED", True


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

    def _note_transport(self, phase: str, attempt: int, *, request: dict[str, str | int] | None = None) -> None:
        """Run every send guard, then record the attempt. A refusal is not sent."""
        if phase == "start":
            guard = getattr(self, "before_transport", None)
            if callable(guard):
                guard(attempt)
            extra = _transport_guard.get()
            if extra is not None:
                token = _transport_request.set(request)
                try:
                    extra(attempt)
                finally:
                    _transport_request.reset(token)
        observer = _transport_observer.get()
        if observer is not None:
            observer(phase, attempt)

    @staticmethod
    def _transport_state_for_model_error(exc: ModelCallError) -> str:
        if exc.kind is ModelCallFailureKind.TIMEOUT:
            return "unknown"
        return "response_recorded"

    @staticmethod
    def _transport_state_for_kind(kind: ModelCallFailureKind, retryable: bool) -> str:
        # retryable alone is not proof the request never left.
        del retryable
        if kind is ModelCallFailureKind.TIMEOUT or kind is ModelCallFailureKind.CONNECTION:
            return "unknown"
        if kind in {
            ModelCallFailureKind.REQUEST,
            ModelCallFailureKind.PROVIDER,
            ModelCallFailureKind.RATE_LIMIT,
            ModelCallFailureKind.OUTPUT_LIMIT,
            ModelCallFailureKind.EMPTY_RESPONSE,
        }:
            return "response_recorded"
        return "unknown"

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

        if need_reasoning:
            role = ModelRole.THINKING
        elif need_vision:
            role = ModelRole.VISION
        else:
            role = ModelRole.FAST

        profile = self.resolve_role(role)
        # Role map is the reasoning intent. Do not require capabilities.reasoning:
        # the thinking slot may be Flash (reasoning=false) while recipes still run.
        self._ensure_capabilities(
            profile,
            need_reasoning=False,
            need_vision=need_vision,
            need_json=need_json,
            long_context=long_context,
            need_tool_calling=need_tool_calling,
        )
        return profile

    def resolve_role(self, role: ModelRole) -> ModelProfile:
        return self.store.profile_for_role(role)

    def _profile_for_completion(self, role: ModelRole) -> ModelProfile:
        role_key = role.value if isinstance(role, ModelRole) else role
        if role_key == ModelRole.EMBEDDING.value:
            raise ModelConfigError("embedding role cannot be used for completion")
        return self.resolve_role(role)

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

    @staticmethod
    async def _complete_provider_call(
        litellm: Any,
        kwargs: dict[str, Any],
        call_timeout: float,
    ) -> Any:
        """Prefer LiteLLM async calls; keep a bounded fallback for test doubles."""
        from ...storage.db import release_sessions_for_await

        release_sessions_for_await()  # no DB transaction is held while the model runs (#10)
        async_completion = getattr(litellm, "acompletion", None)
        started = time.perf_counter()
        async with asyncio.timeout(call_timeout):
            if callable(async_completion):
                response = await async_completion(**kwargs)
            else:
                sync_completion = getattr(litellm, "completion", None)
                if not callable(sync_completion):
                    raise ModelCallError(
                        "model provider does not expose a completion method",
                        code="MODEL_RESPONSE_INVALID",
                    )
                response = await asyncio.to_thread(sync_completion, **kwargs)
        cache_telemetry.record(kwargs, response, elapsed_s=time.perf_counter() - started)
        return response

    async def _invoke_provider(
        self,
        profile: ModelProfile,
        kwargs: dict[str, Any],
        *,
        call_timeout: float,
        retry_ambiguous: bool,
    ) -> Any:
        try:
            litellm = self._import_litellm()
        except ModelConfigError:
            raise
        except Exception as exc:
            raise ModelConfigError(
                "litellm is not available; install litellm to enable model calls"
            ) from exc

        retry_count = self.max_retries if retry_ambiguous else 0
        last_failure_kind = ModelCallFailureKind.UNKNOWN
        last_code = "MODEL_CALL_FAILED"
        request = None
        if _transport_guard.get() is not None:
            content = json.dumps({key: kwargs[key] for key in ("messages", "tools", "response_format") if key in kwargs},
                                 ensure_ascii=False, separators=(",", ":"))
            request = {"profile_id": profile.id, "provider": profile.provider, "model_name": profile.model_name,
                       "input_bytes": len(content.encode("utf-8", errors="replace")),
                       "max_tokens": kwargs["max_tokens"]}
        for attempt in range(retry_count + 1):
            self._note_transport("start", attempt + 1, request=request)
            effective_timeout = _bounded_timeout(call_timeout)
            kwargs["timeout"] = effective_timeout
            _provider_response_meta.set(None)
            try:
                response = await self._complete_provider_call(
                    litellm, kwargs, effective_timeout
                )
            except asyncio.CancelledError:
                note_provider_response(response_arrived=None)
                self._note_transport("unknown", attempt + 1)
                raise
            except ModelCallError as exc:
                self._note_transport(
                    self._transport_state_for_model_error(exc), attempt + 1
                )
                raise
            except Exception as exc:
                last_failure_kind, last_code, retryable = _provider_failure(exc)
                if last_failure_kind is ModelCallFailureKind.TIMEOUT:
                    note_provider_response(response_arrived=False)
                elif current_provider_meta() is None:
                    note_provider_response(response_arrived=None)
                self._note_transport(
                    self._transport_state_for_kind(last_failure_kind, retryable),
                    attempt + 1,
                )
                logger.warning(
                    "model call failed code=%s attempt=%s profile_id=%s",
                    last_code,
                    attempt + 1,
                    profile.id,
                )
                if not retryable or attempt >= retry_count:
                    raise ModelCallError(
                        kind=last_failure_kind,
                        code=last_code,
                    ) from None
                await asyncio.sleep(0.5 * (2**attempt))
                continue
            if _transport_observer.get() is not None:
                # Normalization below the recipe entry point still records the usage ledger once.
                choices = _field(response, "choices")
                finish = _field(choices[0], "finish_reason") if isinstance(choices, (list, tuple)) and choices else None
                note_provider_response(response_arrived=True, finish_reason=finish, token_usage=_safe_token_usage(response),
                                       record_usage=False)
            self._note_transport("response_recorded", attempt + 1)
            return response

        raise ModelCallError(
            f"model call failed for profile {profile.id}: request unsuccessful",
            kind=last_failure_kind,
            code=last_code,
        ) from None

    def _recipe_timeout(self, recipe: CallRecipe) -> float:
        if recipe.timeout_seconds is not None:
            return float(recipe.timeout_seconds)
        return float(self.timeout_seconds)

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
        thinking: dict[str, Any] | None = None,
        reasoning_effort: str | None = None,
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
        last_failure_kind = ModelCallFailureKind.UNKNOWN
        last_code = "MODEL_CALL_FAILED"
        for attempt in range(retry_count + 1):
            self._note_transport("start", attempt + 1)
            effective_timeout = _bounded_timeout(call_timeout)
            try:
                kwargs: dict[str, Any] = {
                    "model": f"{profile.provider}/{profile.model_name}",
                    "messages": messages,
                    "api_key": api_key,
                    "max_tokens": max_tokens,
                    "timeout": effective_timeout,
                    "num_retries": 0,
                }
                if base_url:
                    kwargs["api_base"] = base_url
                if temp is not None:
                    kwargs["temperature"] = temp
                effort = (
                    reasoning_effort
                    if reasoning_effort is not None
                    else profile.reasoning_effort
                )
                if effort is not None:
                    kwargs["reasoning_effort"] = effort
                if thinking is not None:
                    kwargs["extra_body"] = {"thinking": thinking}
                if json_mode and profile.capabilities.json_mode:
                    kwargs["response_format"] = {"type": "json_object"}

                response = await self._complete_provider_call(
                    litellm, kwargs, effective_timeout
                )
                text = self._normalize_text_response(response, json_mode=json_mode)
            except asyncio.CancelledError:
                self._note_transport("unknown", attempt + 1)
                raise
            except ModelCallError as exc:
                self._note_transport(
                    self._transport_state_for_model_error(exc), attempt + 1
                )
                raise
            except Exception as exc:
                last_failure_kind, last_code, retryable = _provider_failure(exc)
                self._note_transport(
                    self._transport_state_for_kind(last_failure_kind, retryable),
                    attempt + 1,
                )
                logger.warning(
                    "model call failed code=%s attempt=%s profile_id=%s",
                    last_code,
                    attempt + 1,
                    profile.id,
                )
                if not retryable or attempt >= retry_count:
                    raise ModelCallError(
                        kind=last_failure_kind,
                        code=last_code,
                    ) from None
                await asyncio.sleep(0.5 * (2**attempt))
                continue
            self._note_transport("response_recorded", attempt + 1)
            return text

        raise ModelCallError(
            f"model call failed for profile {profile.id}: request unsuccessful",
            kind=last_failure_kind,
            code=last_code,
        ) from None

    @_recipe_call_site
    async def complete_recipe(
        self,
        recipe_id: str,
        messages: list[dict[str, Any]],
        *,
        max_tokens: int | None = None,
        retry_ambiguous: bool = True,
    ) -> str:
        recipe = get_recipe(recipe_id)
        profile = self._profile_for_completion(recipe.role)
        self._ensure_capabilities(
            profile,
            need_reasoning=False,
            need_vision=False,
            need_json=recipe.json_mode,
            long_context=False,
            need_tool_calling=False,
        )
        tokens = recipe.max_tokens if max_tokens is None else max_tokens
        call_timeout = self._recipe_timeout(recipe)
        try:
            return await self._complete_recipe_attempt(
                profile,
                messages,
                recipe=recipe,
                thinking=recipe.thinking,
                max_tokens=tokens,
                call_timeout=call_timeout,
                retry_ambiguous=retry_ambiguous,
            )
        except ModelCallError as exc:
            if (
                recipe.json_mode
                and recipe.thinking != ThinkingLevel.OFF
                and exc.kind is ModelCallFailureKind.OUTPUT_LIMIT
            ):
                return await self._complete_recipe_attempt(
                    profile,
                    messages,
                    recipe=recipe,
                    thinking=ThinkingLevel.OFF,
                    max_tokens=min(max(tokens * 2, 32768), 131072),  # thinking tokens counted against the limit
                    call_timeout=call_timeout,
                    retry_ambiguous=retry_ambiguous,
                )
            raise

    @_recipe_call_site
    async def complete_recipe_structured(
        self,
        recipe_id: str,
        messages: list[dict[str, Any]],
        *,
        tool_name: str,
        schema: dict[str, Any],
        description: str = "Return the structured answer.",
        retry_ambiguous: bool = True,
    ):
        """Strict tool-call structured output; json_object fallback if the beta rejects it.

        Unlike ``complete_recipe`` a truncated answer is returned (``finish_reason``)
        so the caller can salvage complete items instead of failing a whole chapter.
        """
        from .structured import StructuredReply, beta_base_url, strict_tool

        recipe = get_recipe(recipe_id)
        profile = self._profile_for_completion(recipe.role)
        api_key = self.store.resolve_api_key(profile)
        base_url = self.store.resolve_base_url(profile)
        call_timeout = self._recipe_timeout(recipe)
        if (
            _strict_tools_enabled()
            and profile.provider == "deepseek"
            and profile.capabilities.tool_calling
        ):
            kwargs = build_completion_kwargs(
                profile,
                messages=messages,
                thinking=recipe.thinking,
                json_mode=False,
                max_tokens=recipe.max_tokens,
                timeout=call_timeout,
                api_key=api_key,
                base_url=beta_base_url(base_url),
                temperature=None,
                tools=[strict_tool(tool_name, description, schema)],
            )
            kwargs["tool_choice"] = {"type": "function", "function": {"name": tool_name}}
            try:
                response = await self._invoke_provider(
                    profile, kwargs, call_timeout=call_timeout, retry_ambiguous=retry_ambiguous
                )
            except ModelCallError as exc:
                if exc.code not in {"MODEL_REQUEST_INVALID", "MODEL_NOT_FOUND"}:
                    raise
                logger.warning(
                    "STRICT_TOOL_REJECTED recipe=%s code=%s; falling back to json_object",
                    recipe_id, exc.code,
                )
            else:
                text, finish = _strict_tool_arguments(response, tool_name)
                return StructuredReply(text=text, finish_reason=finish, mode="strict_tool")
        kwargs = build_completion_kwargs(
            profile,
            messages=messages,
            thinking=recipe.thinking,
            json_mode=True,
            max_tokens=recipe.max_tokens,
            timeout=call_timeout,
            api_key=api_key,
            base_url=base_url,
            temperature=None,
        )
        response = await self._invoke_provider(
            profile, kwargs, call_timeout=call_timeout, retry_ambiguous=retry_ambiguous
        )
        text, finish = _message_text(response)
        return StructuredReply(text=text, finish_reason=finish, mode="json_object")

    @_recipe_call_site
    async def complete_recipe_with_tools(
        self,
        recipe_id: str,
        messages: list[dict[str, Any]],
        *,
        tools: list[ModelToolDefinition],
        tool_choice: str = "auto",
        retry_ambiguous: bool = True,
        thinking: ThinkingLevel | None = None,
    ) -> ModelAssistantTurn:
        recipe = get_recipe(recipe_id)
        if not recipe.tool_calling:
            raise ModelConfigError(
                f"recipe {recipe_id} does not support tool calling"
            )
        profile = self._profile_for_completion(recipe.role)
        self._ensure_capabilities(
            profile,
            need_reasoning=False,
            need_vision=False,
            need_json=recipe.json_mode,
            long_context=False,
            need_tool_calling=True,
        )
        api_key = self.store.resolve_api_key(profile)
        base_url = self.store.resolve_base_url(profile)
        call_timeout = self._recipe_timeout(recipe)
        name_map = ToolNameMap([tool.name for tool in tools])
        provider_tools = name_map.encode_tools(
            [tool.to_provider_schema() for tool in tools]
        )
        kwargs = build_completion_kwargs(
            profile,
            messages=name_map.encode_messages(messages),
            thinking=thinking if thinking is not None else recipe.thinking,
            json_mode=recipe.json_mode,
            max_tokens=recipe.max_tokens,
            timeout=call_timeout,
            api_key=api_key,
            base_url=base_url,
            temperature=None,
            tools=provider_tools or None,
        )
        if provider_tools:
            # "none" keeps schemas on the wire (prefix-stable) while forbidding calls (dsh).
            kwargs["tool_choice"] = tool_choice if tool_choice in {"auto", "none", "required"} else "auto"
        response = await self._invoke_provider(
            profile,
            kwargs,
            call_timeout=call_timeout,
            retry_ambiguous=retry_ambiguous,
        )
        return _decode_tool_turn(self._normalize_tool_response(response), name_map)

    async def _complete_recipe_attempt(
        self,
        profile: ModelProfile,
        messages: list[dict[str, Any]],
        *,
        recipe: CallRecipe,
        thinking: ThinkingLevel,
        max_tokens: int,
        call_timeout: float,
        retry_ambiguous: bool,
    ) -> str:
        api_key = self.store.resolve_api_key(profile)
        base_url = self.store.resolve_base_url(profile)
        kwargs = build_completion_kwargs(
            profile,
            messages=messages,
            thinking=thinking,
            json_mode=recipe.json_mode,
            max_tokens=max_tokens,
            timeout=call_timeout,
            api_key=api_key,
            base_url=base_url,
            temperature=recipe.temperature if thinking == ThinkingLevel.OFF else None,
        )
        response = await self._invoke_provider(
            profile,
            kwargs,
            call_timeout=call_timeout,
            retry_ambiguous=retry_ambiguous,
        )
        return self._normalize_text_response(response, json_mode=recipe.json_mode)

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
        name_map = ToolNameMap([tool.name for tool in tools])
        provider_tools = name_map.encode_tools(
            [tool.to_provider_schema() for tool in tools]
        )
        provider_messages = name_map.encode_messages(messages)

        retry_count = self.max_retries if retry_ambiguous else 0
        last_failure_kind = ModelCallFailureKind.UNKNOWN
        last_code = "MODEL_CALL_FAILED"
        for attempt in range(retry_count + 1):
            self._note_transport("start", attempt + 1)
            effective_timeout = _bounded_timeout(call_timeout)
            try:
                kwargs: dict[str, Any] = {
                    "model": f"{profile.provider}/{profile.model_name}",
                    "messages": provider_messages,
                    "api_key": api_key,
                    "max_tokens": max_tokens,
                    "timeout": effective_timeout,
                    "num_retries": 0,
                    "tools": provider_tools,
                    "tool_choice": "auto",
                }
                if base_url:
                    kwargs["api_base"] = base_url
                if temp is not None:
                    kwargs["temperature"] = temp
                if profile.reasoning_effort is not None:
                    kwargs["reasoning_effort"] = profile.reasoning_effort
                response = await self._complete_provider_call(
                    litellm, kwargs, effective_timeout
                )
                turn = _decode_tool_turn(
                    self._normalize_tool_response(response), name_map
                )
            except asyncio.CancelledError:
                self._note_transport("unknown", attempt + 1)
                raise
            except ModelCallError as exc:
                self._note_transport(
                    self._transport_state_for_model_error(exc), attempt + 1
                )
                raise
            except Exception as exc:
                last_failure_kind, last_code, retryable = _provider_failure(exc)
                self._note_transport(
                    self._transport_state_for_kind(last_failure_kind, retryable),
                    attempt + 1,
                )
                logger.warning(
                    "tool model call failed code=%s attempt=%s profile_id=%s",
                    last_code,
                    attempt + 1,
                    profile.id,
                )
                if not retryable or attempt >= retry_count:
                    raise ModelCallError(
                        kind=last_failure_kind,
                        code=last_code,
                    ) from None
                await asyncio.sleep(0.5 * (2**attempt))
                continue
            self._note_transport("response_recorded", attempt + 1)
            return turn

        raise ModelCallError(
            f"model call failed for profile {profile.id}: request unsuccessful",
            kind=last_failure_kind,
            code=last_code,
        ) from None

    @staticmethod
    def _normalize_tool_response(response: Any) -> ModelAssistantTurn:
        try:
            choice = response.choices[0]
            message = choice.message
        except (AttributeError, IndexError, KeyError, TypeError):
            raise ModelCallError(
                "model returned an invalid response",
                code="MODEL_RESPONSE_INVALID",
            ) from None
        note_provider_response(
            response_arrived=True,
            finish_reason=_field(choice, "finish_reason"),
            token_usage=_safe_token_usage(response),
        )
        return ModelGateway._normalize_tool_turn(message)

    @staticmethod
    def _normalize_text_response(response: Any, *, json_mode: bool = False) -> str:
        try:
            choice = response.choices[0]
            message = (
                choice.get("message")
                if isinstance(choice, dict)
                else choice.message
            )
            content = (
                message.get("content")
                if isinstance(message, dict)
                else message.content
            )
            finish_reason = (
                choice.get("finish_reason")
                if isinstance(choice, dict)
                else getattr(choice, "finish_reason", None)
            )
        except (AttributeError, IndexError, KeyError, TypeError):
            raise ModelCallError(
                "model returned an invalid response",
                code="MODEL_RESPONSE_INVALID",
            ) from None
        truncated = finish_reason in {"length", "max_tokens"}
        usage = _safe_token_usage(response)
        note_provider_response(
            response_arrived=True,
            finish_reason=finish_reason,
            token_usage=usage,
        )
        if json_mode and truncated:
            raise ModelCallError(
                "model response was truncated",
                kind=ModelCallFailureKind.OUTPUT_LIMIT,
                code="MODEL_RESPONSE_INVALID",
            )
        if content:
            if not isinstance(content, str):
                raise ModelCallError(
                    "model returned an invalid response",
                    code="MODEL_RESPONSE_INVALID",
                )
            return content
        failure_kind = (
            ModelCallFailureKind.OUTPUT_LIMIT
            if truncated
            else ModelCallFailureKind.EMPTY_RESPONSE
        )
        raise ModelCallError(
            "model returned an empty response",
            kind=failure_kind,
            code="MODEL_RESPONSE_INVALID",
        )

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
            reasoning = field(message, "reasoning_content")
            if not isinstance(reasoning, str) or not reasoning.strip():
                extra = field(message, "provider_specific_fields") or {}
                reasoning = extra.get("reasoning_content") if isinstance(extra, dict) else None
            return ModelAssistantTurn(
                content=field(message, "content"),
                tool_calls=calls,
                reasoning_content=reasoning if isinstance(reasoning, str) and reasoning.strip() else None,
            )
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

    async def ping_profile(self, profile: ModelProfile) -> str:
        """Ping an explicit card with the ops.ping budget (thinking off, 32 tokens)."""
        recipe = get_recipe("ops.ping")
        return await self._complete_recipe_attempt(
            profile,
            [{"role": "user", "content": "ping"}],
            recipe=recipe,
            thinking=recipe.thinking,
            max_tokens=recipe.max_tokens,
            call_timeout=self._recipe_timeout(recipe),
            retry_ambiguous=True,
        )

    async def test_profile(
        self, profile: ModelProfile | None = None
    ) -> tuple[bool, str, int]:
        """Connectivity probe: ops.ping on fast, or the same budget on an explicit card."""
        started = time.perf_counter()
        try:
            if profile is None:
                content = await self.complete_recipe(
                    "ops.ping",
                    [{"role": "user", "content": "ping"}],
                )
            else:
                content = await self.ping_profile(profile)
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


def _strict_tools_enabled() -> bool:
    try:
        from ...config import get_settings

        return bool(get_settings().model_strict_tools)
    except Exception:  # noqa: BLE001 - settings unavailable in some unit contexts
        return False


def _field(value: Any, name: str, default: Any = None) -> Any:
    return value.get(name, default) if isinstance(value, dict) else getattr(value, name, default)


def _first_choice(response: Any) -> Any:
    try:
        return response.choices[0]
    except (AttributeError, IndexError, KeyError, TypeError):
        raise ModelCallError("model returned an invalid response", code="MODEL_RESPONSE_INVALID") from None


def _message_text(response: Any) -> tuple[str, str | None]:
    """Content + finish_reason; a truncated answer is returned, not raised."""
    choice = _first_choice(response)
    finish = _field(choice, "finish_reason")
    note_provider_response(response_arrived=True, finish_reason=finish, token_usage=_safe_token_usage(response))
    content = _field(_field(choice, "message"), "content")
    if not content or not isinstance(content, str):
        raise ModelCallError(
            "model returned an empty response",
            kind=ModelCallFailureKind.OUTPUT_LIMIT if finish in {"length", "max_tokens"} else ModelCallFailureKind.EMPTY_RESPONSE,
            code="MODEL_RESPONSE_INVALID",
        )
    return content, finish


def _strict_tool_arguments(response: Any, tool_name: str) -> tuple[str, str | None]:
    choice = _first_choice(response)
    finish = _field(choice, "finish_reason")
    note_provider_response(response_arrived=True, finish_reason=finish, token_usage=_safe_token_usage(response))
    message = _field(choice, "message")
    for call in _field(message, "tool_calls", []) or []:
        function = _field(call, "function")
        if _field(function, "name") in (tool_name, None):
            arguments = _field(function, "arguments", "")
            if isinstance(arguments, dict):
                arguments = json.dumps(arguments, ensure_ascii=False)
            if arguments:
                return str(arguments), finish
    content = _field(message, "content")
    if isinstance(content, str) and content.strip():
        return content, finish  # model answered in content instead of the tool
    raise ModelCallError(
        "model returned no tool call",
        kind=ModelCallFailureKind.OUTPUT_LIMIT if finish in {"length", "max_tokens"} else ModelCallFailureKind.EMPTY_RESPONSE,
        code="MODEL_RESPONSE_INVALID",
    )
