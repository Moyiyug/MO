"""ModelGateway 单元与路由测试（PRD F-012）。"""

from __future__ import annotations

import asyncio
import json
import time
import traceback
from pathlib import Path

import pytest

from mo_api.adapters.model_gateway.gateway import (
    ModelCallError,
    ModelCallFailureKind,
    ModelGateway,
)
from mo_api.adapters.model_gateway.profiles import (
    ModelConfigError,
    ProfileStore,
    derive_default_routes,
    get_profile_store,
    load_profiles,
    reset_profiles_cache,
    roles_from_settings,
)
from mo_api.adapters.model_gateway.gateway import reset_model_gateway_cache
from mo_api.config import get_settings
from mo_api.models.model import ModelRole

# Fixture roles keep thinking → Pro so need_reasoning still hits the Pro card.
# select() maps need_reasoning→thinking, need_vision→vision, else FAST.
_FIXTURE_ROLES = {
    "thinking": "deepseek-reasoning",
    "fast": "deepseek-flash",
    "vision": "kimi-vision",
    "embedding": "deepseek-flash",
}


@pytest.fixture
def profiles_file(tmp_path: Path) -> Path:
    config = {
        "default_routes": {
            "reasoning": "deepseek-reasoning",
            "vision": "kimi-vision",
            "summarize": "deepseek-flash",
        },
        "profiles": [
            {
                "id": "deepseek-reasoning",
                "provider": "deepseek",
                "model_name": "deepseek-v4-pro",
                "api_key_env": "DEEPSEEK_API_KEY",
                "base_url_env": "DEEPSEEK_BASE_URL",
                "capabilities": {
                    "text": True,
                    "reasoning": True,
                    "tool_calling": True,
                    "json_mode": True,
                    "long_context": True,
                },
                "default_temperature": 0.3,
            },
            {
                "id": "deepseek-flash",
                "provider": "deepseek",
                "model_name": "deepseek-flash",
                "api_key_env": "DEEPSEEK_API_KEY",
                "capabilities": {"text": True, "json_mode": True, "tool_calling": True},
                "default_temperature": 0.1,
            },
            {
                "id": "kimi-vision",
                "provider": "moonshot",
                "model_name": "kimi-k2.6",
                "api_key_env": "KIMI_API_KEY",
                "capabilities": {"text": True, "vision": True},
            },
        ],
    }
    path = tmp_path / "model_profiles.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return path


@pytest.fixture
def no_vision_profiles_file(tmp_path: Path) -> Path:
    config = {
        "default_routes": {"reasoning": "deepseek-reasoning"},
        "profiles": [
            {
                "id": "deepseek-reasoning",
                "provider": "deepseek",
                "model_name": "deepseek-v4-pro",
                "api_key_env": "DEEPSEEK_API_KEY",
                "capabilities": {"text": True, "reasoning": True},
            }
        ],
    }
    path = tmp_path / "no_vision.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return path


@pytest.fixture
def store(profiles_file: Path) -> ProfileStore:
    return ProfileStore(load_profiles(profiles_file), roles=_FIXTURE_ROLES)


@pytest.fixture
def gateway(store: ProfileStore) -> ModelGateway:
    return ModelGateway(store)


def test_load_profiles_parses_json(profiles_file: Path) -> None:
    config = load_profiles(profiles_file)
    assert len(config.profiles) == 3
    assert config.default_routes["vision"] == "kimi-vision"


def test_default_settings_roles_bind_thinking_and_fast_to_flash(monkeypatch) -> None:
    monkeypatch.setenv("MODEL_ROLE_THINKING", "deepseek-flash")
    monkeypatch.setenv("MODEL_ROLE_FAST", "deepseek-flash")
    monkeypatch.setenv("MODEL_ROLE_VISION", "kimi-vision")
    monkeypatch.setenv("MODEL_ROLE_EMBEDDING", "qwen-embedding-vision-flash")
    get_settings.cache_clear()
    reset_profiles_cache()
    try:
        store = get_profile_store()
        assert store.roles["thinking"] == "deepseek-flash"
        assert store.roles["fast"] == "deepseek-flash"
        assert store.roles["vision"] == "kimi-vision"
        assert store.roles["embedding"] == "qwen-embedding-vision-flash"
    finally:
        get_settings.cache_clear()
        reset_profiles_cache()


def test_model_role_thinking_env_resolves_to_pro_profile(monkeypatch) -> None:
    monkeypatch.setenv("MODEL_ROLE_THINKING", "deepseek-reasoning")
    monkeypatch.setenv("MODEL_ROLE_FAST", "deepseek-flash")
    monkeypatch.setenv("MODEL_ROLE_VISION", "kimi-vision")
    monkeypatch.setenv("MODEL_ROLE_EMBEDDING", "qwen-embedding-vision-flash")
    get_settings.cache_clear()
    reset_profiles_cache()
    try:
        store = get_profile_store()
        assert store.roles["thinking"] == "deepseek-reasoning"
        profile = store.profile_for_role(ModelRole.THINKING)
        assert profile.id == "deepseek-reasoning"
        assert profile.model_name == "deepseek-v4-pro"
    finally:
        get_settings.cache_clear()
        reset_profiles_cache()


def test_role_unknown_profile_raises_without_fallback(profiles_file: Path) -> None:
    store = ProfileStore(
        load_profiles(profiles_file),
        roles={
            "thinking": "does-not-exist",
            "fast": "deepseek-flash",
            "vision": "kimi-vision",
            "embedding": "deepseek-flash",
        },
    )
    with pytest.raises(ModelConfigError, match="unknown profile: does-not-exist"):
        store.profile_for_role(ModelRole.THINKING)
    # Must not silently fall back to the fast slot.
    assert store.profile_for_role(ModelRole.FAST).id == "deepseek-flash"


def test_derive_default_routes_covers_reader_report_keys() -> None:
    roles = {
        "thinking": "deepseek-flash",
        "fast": "deepseek-flash",
        "vision": "kimi-vision",
        "embedding": "qwen-embedding-vision-flash",
    }
    routes = derive_default_routes(roles)
    for key in (
        "report_outline",
        "report_section",
        "report_grounding",
        "report_pedagogy",
        "report_editor",
        "planning",
        "reasoning",
        "report",
        "summarize",
        "classify",
        "vision",
        "embedding",
    ):
        assert key in routes
    assert routes["report_editor"] == "deepseek-flash"
    assert routes["report_outline"] == "deepseek-flash"
    assert routes["embedding"] == "qwen-embedding-vision-flash"
    assert routes == derive_default_routes(roles)


def test_reader_report_logical_routes_resolve_to_configured_profiles(
    monkeypatch,
) -> None:
    monkeypatch.setenv("MODEL_ROLE_THINKING", "deepseek-flash")
    monkeypatch.setenv("MODEL_ROLE_FAST", "deepseek-flash")
    monkeypatch.setenv("MODEL_ROLE_VISION", "kimi-vision")
    monkeypatch.setenv("MODEL_ROLE_EMBEDDING", "qwen-embedding-vision-flash")
    get_settings.cache_clear()
    reset_profiles_cache()
    try:
        profiles_path = Path(__file__).resolve().parents[3] / "model_profiles.json"
        store = ProfileStore(
            load_profiles(profiles_path),
            roles=roles_from_settings(),
        )
        routes = store.default_routes
        expected = derive_default_routes(store.roles)

        for route in (
            "report_outline",
            "report_section",
            "report_grounding",
            "report_pedagogy",
            "report_editor",
        ):
            profile_id = routes[route]
            assert profile_id == expected[route]
            assert profile_id == "deepseek-flash"
            profile = store.by_id(profile_id)
            assert profile is not None
            assert profile.provider == "deepseek"
            assert profile.capabilities.text and profile.capabilities.json_mode
    finally:
        get_settings.cache_clear()
        reset_profiles_cache()


def test_select_reasoning_uses_default_route(gateway: ModelGateway) -> None:
    profile = gateway.select(need_reasoning=True)
    assert profile.id == "deepseek-reasoning"


def test_select_need_reasoning_returns_flash_when_thinking_slot_is_flash(
    profiles_file: Path,
) -> None:
    """Thinking slot may be Flash (capabilities.reasoning=false); role map still wins."""
    store = ProfileStore(
        load_profiles(profiles_file),
        roles={
            "thinking": "deepseek-flash",
            "fast": "deepseek-flash",
            "vision": "kimi-vision",
            "embedding": "deepseek-flash",
        },
    )
    gateway = ModelGateway(store)
    profile = gateway.select(need_reasoning=True)
    assert profile.id == "deepseek-flash"
    assert profile.capabilities.reasoning is False


def test_select_vision_uses_kimi(gateway: ModelGateway) -> None:
    profile = gateway.select(need_vision=True)
    assert profile.id == "kimi-vision"


def test_select_vision_without_profile_raises(
    no_vision_profiles_file: Path,
) -> None:
    store = ProfileStore(
        load_profiles(no_vision_profiles_file),
        roles={
            "thinking": "deepseek-reasoning",
            "fast": "deepseek-reasoning",
            "vision": "deepseek-reasoning",
            "embedding": "deepseek-reasoning",
        },
    )
    gw = ModelGateway(store)
    with pytest.raises(ModelConfigError, match="does not satisfy"):
        gw.select(need_vision=True)


def test_has_api_key_false_when_env_missing(store: ProfileStore, monkeypatch) -> None:
    profile = store.by_id("deepseek-reasoning")
    assert profile is not None
    # load_dotenv() 可能会从 .env 注入真实 Key；测试时显式清除
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    assert store.has_api_key(profile) is False


def test_has_api_key_true_when_env_set(store: ProfileStore, monkeypatch) -> None:
    profile = store.by_id("deepseek-reasoning")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    assert store.has_api_key(profile) is True


@pytest.mark.asyncio
async def test_complete_uses_api_key_env(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    profile = store.by_id("deepseek-flash")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "secret-key-value")

    class _Choice:
        message = type("M", (), {"content": "hello"})()

    class _Response:
        choices = [_Choice()]

    async def fake_acompletion(**kwargs):
        assert kwargs["api_key"] == "secret-key-value"
        assert "response_format" not in kwargs
        return _Response()

    from mo_api.adapters.model_gateway.gateway import ModelGateway as GW

    monkeypatch.setattr(
        GW,
        "_import_litellm",
        staticmethod(
            lambda: type("L", (), {"acompletion": staticmethod(fake_acompletion)})(),
        ),
    )

    result = await gateway.complete(profile, [{"role": "user", "content": "hi"}])
    assert result == "hello"


@pytest.mark.asyncio
async def test_complete_json_mode_is_explicit(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    profile = store.by_id("deepseek-flash")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "secret-key-value")

    class _Choice:
        message = type("M", (), {"content": "{}"})()

    class _Response:
        choices = [_Choice()]

    captured: dict = {}

    async def fake_acompletion(**kwargs):
        captured.update(kwargs)
        return _Response()

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(lambda: type("L", (), {"acompletion": staticmethod(fake_acompletion)})()),
    )

    result = await gateway.complete(
        profile,
        [{"role": "user", "content": "json please"}],
        json_mode=True,
    )
    assert result == "{}"
    assert captured["response_format"] == {"type": "json_object"}


@pytest.mark.asyncio
async def test_complete_forwards_thinking_override(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    profile = store.by_id("deepseek-flash")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "secret-key-value")

    class _Choice:
        message = type("M", (), {"content": "ok"})()

    class _Response:
        choices = [_Choice()]

    captured: dict = {}

    async def fake_acompletion(**kwargs):
        captured.update(kwargs)
        return _Response()

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(lambda: type("L", (), {"acompletion": staticmethod(fake_acompletion)})()),
    )

    result = await gateway.complete(
        profile,
        [{"role": "user", "content": "hi"}],
        thinking={"type": "disabled"},
        reasoning_effort="none",
    )
    assert result == "ok"
    assert captured["extra_body"] == {"thinking": {"type": "disabled"}}
    assert captured["reasoning_effort"] == "none"


@pytest.mark.asyncio
async def test_complete_missing_key_raises_config_error(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    profile = store.by_id("deepseek-flash")
    assert profile is not None
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)

    from mo_api.adapters.model_gateway.gateway import ModelGateway as GW

    monkeypatch.setattr(GW, "_import_litellm", staticmethod(lambda: object()))

    with pytest.raises(ModelConfigError, match="DEEPSEEK_API_KEY"):
        await gateway.complete(profile, [{"role": "user", "content": "hi"}])


@pytest.mark.asyncio
async def test_complete_wraps_call_errors(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    profile = store.by_id("deepseek-flash")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "secret-key-value")

    async def boom(**_kwargs):
        raise RuntimeError("provider exploded with sk-secret")

    from mo_api.adapters.model_gateway.gateway import ModelGateway as GW

    monkeypatch.setattr(
        GW,
        "_import_litellm",
        staticmethod(lambda: type("L", (), {"acompletion": staticmethod(boom)})()),
    )
    gw = ModelGateway(store)
    gw.max_retries = 0

    with pytest.raises(ModelCallError) as exc:
        await gw.complete(profile, [{"role": "user", "content": "hi"}])
    assert "sk-secret" not in str(exc.value)
    assert "sk-secret" not in "".join(traceback.format_exception(exc.value))


@pytest.mark.asyncio
async def test_transport_observer_does_not_skip_the_send_guard(
    monkeypatch,
) -> None:
    """A ledger observer records the attempt and still runs every send guard."""
    from mo_api.adapters.model_gateway.gateway import (
        push_transport_observer,
        reset_transport_observer,
    )

    profile = _guard_profile()
    calls = {"n": 0}

    async def ok(**_kwargs):
        calls["n"] += 1
        return _guard_response("ok")

    gateway = _guard_gateway(monkeypatch, ok)
    order: list[str] = []
    gateway.before_transport = lambda _attempt: order.append("guard")

    def observe(phase: str, _attempt: int) -> None:
        if phase == "start":
            order.append("observer")

    token = push_transport_observer(observe)
    try:
        text = await gateway.complete(profile, [{"role": "user", "content": "hi"}])
    finally:
        reset_transport_observer(token)
    assert text == "ok"
    assert order == ["guard", "observer"]
    assert calls["n"] == 1

    calls["n"] = 0
    gateway.before_transport = lambda _attempt: (_ for _ in ()).throw(RuntimeError("refused"))
    token = push_transport_observer(lambda _phase, _attempt: None)
    try:
        with pytest.raises(RuntimeError, match="refused"):
            await gateway.complete(profile, [{"role": "user", "content": "hi"}])
    finally:
        reset_transport_observer(token)
    assert calls["n"] == 0


def _guard_profile():
    from mo_api.models.model import ModelCapability, ModelProfile

    return ModelProfile(
        id="fast-profile",
        provider="fake",
        model_name="offline",
        api_key_env="IGNORED_TEST_KEY",
        capabilities=ModelCapability(text=True, json_mode=True),
    )


class _GuardStore:
    def __init__(self, profile) -> None:
        self._profile = profile

    def resolve_api_key(self, profile) -> str:
        return "test-key"

    def resolve_base_url(self, profile):
        return None

    def profile_for_role(self, role):
        return self._profile

    def by_id(self, profile_id: str):
        return self._profile


def _guard_response(content: str):
    message = type("M", (), {"content": content})()
    choice = type("C", (), {"message": message, "finish_reason": "stop"})()
    return type("R", (), {"choices": [choice]})()


def _guard_gateway(monkeypatch, responder):
    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        lambda self: type("L", (), {"acompletion": staticmethod(responder)})(),
    )
    gateway = ModelGateway(_GuardStore(_guard_profile()))
    gateway.max_retries = 0
    return gateway


@pytest.mark.asyncio
@pytest.mark.parametrize("structured", [False, True])
async def test_recipe_transport_observes_usage_once(monkeypatch, structured):
    from mo_api.adapters.model_gateway.gateway import (
        current_provider_meta,
        current_transport_request,
        push_transport_guard,
        push_transport_observer,
        push_usage_sink,
        reset_transport_guard,
        reset_transport_observer,
        reset_usage_sink,
    )

    usage = {"prompt_tokens": 150, "completion_tokens": 40, "total_tokens": 190}

    async def provider(**_kwargs):
        response = _guard_response("{}")
        response.usage = usage
        return response

    gateway = _guard_gateway(monkeypatch, provider)
    observed = []
    usage_ledger = []
    requests = []

    def observe(phase, _attempt):
        if phase == "response_recorded":
            observed.append((current_provider_meta() or {}).get("token_usage"))

    observation = push_transport_observer(observe)
    ledger = push_usage_sink(usage_ledger)
    guard = push_transport_guard(lambda _attempt: requests.append(current_transport_request()))
    try:
        messages = [{"role": "user", "content": "实验条件"}]
        if structured:
            reply = await gateway.complete_recipe_structured(
                "notebook.studio", messages, tool_name="out", schema={"type": "object"},
            )
            assert reply.text == "{}"
        else:
            assert await gateway.complete_recipe("notebook.studio", messages) == "{}"
    finally:
        reset_transport_guard(guard)
        reset_usage_sink(ledger)
        reset_transport_observer(observation)
    assert observed == [usage]
    assert usage_ledger == [usage]
    assert len(requests) == 1
    assert requests[0]["profile_id"] == "fast-profile"
    assert requests[0]["input_bytes"] >= len("实验条件".encode("utf-8"))
    assert set(requests[0]) == {"profile_id", "provider", "model_name", "input_bytes", "max_tokens"}
    assert current_transport_request() is None


@pytest.mark.asyncio
async def test_complete_uses_async_provider_call_and_preserves_content(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    profile = store.by_id("deepseek-flash")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    captured: dict = {}

    class _Choice:
        message = type("M", (), {"content": "async hello"})()

    class _Response:
        choices = [_Choice()]

    async def fake_acompletion(**kwargs):
        captured.update(kwargs)
        return _Response()

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(lambda: type("L", (), {"acompletion": staticmethod(fake_acompletion)})()),
    )

    result = await gateway.complete(
        profile,
        [{"role": "user", "content": "hi"}],
        timeout=0.2,
        retry_ambiguous=False,
    )

    assert result == "async hello"
    assert captured["timeout"] == 0.2
    assert captured["num_retries"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("finish_reason", "expected_kind"),
    [
        ("length", ModelCallFailureKind.OUTPUT_LIMIT),
        ("max_tokens", ModelCallFailureKind.OUTPUT_LIMIT),
        ("stop", ModelCallFailureKind.EMPTY_RESPONSE),
        (None, ModelCallFailureKind.EMPTY_RESPONSE),
    ],
)
async def test_complete_rejects_empty_text_with_safe_finish_classification(
    gateway: ModelGateway,
    store: ProfileStore,
    monkeypatch,
    finish_reason: str | None,
    expected_kind: ModelCallFailureKind,
) -> None:
    profile = store.by_id("deepseek-flash")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    choice = type(
        "Choice",
        (),
        {
            "message": type("Message", (), {"content": ""})(),
            "finish_reason": finish_reason,
        },
    )()
    response = type("Response", (), {"choices": [choice]})()

    async def fake_acompletion(**_kwargs):
        return response

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(
            lambda: type(
                "L", (), {"acompletion": staticmethod(fake_acompletion)}
            )()
        ),
    )
    gateway.max_retries = 0

    with pytest.raises(ModelCallError) as captured:
        await gateway.complete(profile, [{"role": "user", "content": "hi"}])

    assert captured.value.kind is expected_kind


@pytest.mark.asyncio
async def test_complete_does_not_hide_empty_response_inside_http_retry_count(
    gateway: ModelGateway,
    store: ProfileStore,
    monkeypatch,
) -> None:
    profile = store.by_id("deepseek-flash")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    calls = 0
    choice = type(
        "Choice",
        (),
        {
            "message": type("Message", (), {"content": ""})(),
            "finish_reason": "stop",
        },
    )()

    async def fake_acompletion(**_kwargs):
        nonlocal calls
        calls += 1
        return type("Response", (), {"choices": [choice]})()

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(
            lambda: type(
                "L", (), {"acompletion": staticmethod(fake_acompletion)}
            )()
        ),
    )
    gateway.max_retries = 2

    with pytest.raises(ModelCallError) as captured:
        await gateway.complete(profile, [{"role": "user", "content": "hi"}])

    assert captured.value.kind is ModelCallFailureKind.EMPTY_RESPONSE
    assert calls == 1


@pytest.mark.asyncio
async def test_complete_enforces_async_deadline_and_cancels_provider(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    profile = store.by_id("deepseek-flash")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    calls: list[dict] = []
    cancelled = asyncio.Event()

    async def fake_acompletion(**kwargs):
        calls.append(kwargs)
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    def slow_sync_completion(**_kwargs):
        time.sleep(0.25)
        raise RuntimeError("raw provider secret")

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(
            lambda: type(
                "L",
                (),
                {
                    "acompletion": staticmethod(fake_acompletion),
                    "completion": staticmethod(slow_sync_completion),
                },
            )()
        ),
    )

    started = time.perf_counter()
    with pytest.raises(ModelCallError) as exc:
        await gateway.complete(
            profile,
            [{"role": "user", "content": "do not leak this prompt"}],
            timeout=0.02,
            retry_ambiguous=False,
        )
    elapsed = time.perf_counter() - started

    assert elapsed < 0.12
    assert len(calls) == 1
    assert calls[0]["num_retries"] == 0
    assert cancelled.is_set()
    assert "secret" not in str(exc.value).lower()
    assert "prompt" not in str(exc.value).lower()
    assert exc.value.kind is ModelCallFailureKind.TIMEOUT


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("exception_type_name", "expected_kind"),
    [
        ("RateLimitError", ModelCallFailureKind.RATE_LIMIT),
        ("APIConnectionError", ModelCallFailureKind.CONNECTION),
        ("ServiceUnavailableError", ModelCallFailureKind.PROVIDER),
        ("UnexpectedBackendFailure", ModelCallFailureKind.UNKNOWN),
    ],
)
async def test_complete_retains_only_safe_provider_failure_kind(
    gateway: ModelGateway,
    store: ProfileStore,
    monkeypatch,
    exception_type_name: str,
    expected_kind: ModelCallFailureKind,
) -> None:
    profile = store.by_id("deepseek-flash")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    provider_error_type = type(exception_type_name, (RuntimeError,), {})

    async def fake_acompletion(**_kwargs):
        raise provider_error_type("provider payload api_key=must-not-leak")

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(
            lambda: type(
                "L", (), {"acompletion": staticmethod(fake_acompletion)}
            )()
        ),
    )
    gateway.max_retries = 0

    with pytest.raises(ModelCallError) as captured:
        await gateway.complete(profile, [{"role": "user", "content": "hi"}])

    assert captured.value.kind is expected_kind
    assert "must-not-leak" not in str(captured.value)


@pytest.mark.asyncio
async def test_complete_propagates_caller_cancellation_to_async_provider(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    profile = store.by_id("deepseek-flash")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def fake_acompletion(**_kwargs):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(lambda: type("L", (), {"acompletion": staticmethod(fake_acompletion)})()),
    )

    pending = asyncio.create_task(
        gateway.complete(profile, [{"role": "user", "content": "cancel me"}])
    )
    await asyncio.wait_for(started.wait(), timeout=0.1)
    pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pending
    assert cancelled.is_set()


# ── select() explicit profile_id ──


def test_select_explicit_profile_id(gateway: ModelGateway) -> None:
    """通过 profile_id 显式选择应直接返回该 profile。"""
    profile = gateway.select(profile_id="deepseek-flash")
    assert profile.id == "deepseek-flash"


def test_select_explicit_profile_id_insufficient_capabilities(
    gateway: ModelGateway,
) -> None:
    """显式指定 profile_id 但能力不满足需求时抛 ModelConfigError。"""
    with pytest.raises(ModelConfigError, match="does not satisfy"):
        gateway.select(profile_id="deepseek-flash", need_reasoning=True)


def test_select_unknown_profile_id(gateway: ModelGateway) -> None:
    """未知 profile_id 抛 ModelConfigError。"""
    with pytest.raises(ModelConfigError, match="unknown model profile"):
        gateway.select(profile_id="nonexistent")


def test_select_combined_capabilities(gateway: ModelGateway) -> None:
    """同时需要 reasoning + json 时应优先匹配同时满足两者的 profile。"""
    profile = gateway.select(need_reasoning=True, need_json=True)
    assert profile.id == "deepseek-reasoning"


def test_select_tool_calling_uses_unified_capability_routing(
    gateway: ModelGateway,
) -> None:
    """Agent callers declare capabilities; they do not name a provider/profile."""
    profile = gateway.select(need_tool_calling=True)

    assert profile.capabilities.tool_calling is True
    assert profile.id == "deepseek-flash"


def test_select_tool_calling_without_capable_profile_raises(
    no_vision_profiles_file: Path,
) -> None:
    store = ProfileStore(
        load_profiles(no_vision_profiles_file),
        roles={
            "thinking": "deepseek-reasoning",
            "fast": "deepseek-reasoning",
            "vision": "deepseek-reasoning",
            "embedding": "deepseek-reasoning",
        },
    )
    gateway = ModelGateway(store)

    with pytest.raises(ModelConfigError, match="tool_calling"):
        gateway.select(need_tool_calling=True)


def test_select_empty_uses_fast_role(gateway: ModelGateway) -> None:
    """Empty select maps to the fast role, not default_routes value order."""
    profile = gateway.select()
    assert profile.id == "deepseek-flash"


def test_select_need_json_uses_fast_role(gateway: ModelGateway) -> None:
    """need_json alone maps to fast (Flash), not the thinking/Pro card."""
    profile = gateway.select(need_json=True)
    assert profile.id == "deepseek-flash"


# ── gateway.test_profile ──


@pytest.mark.asyncio
async def test_test_profile_success(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    """test_profile with a card uses ping_profile and returns ok=True."""
    profile = store.by_id("deepseek-flash")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")

    async def fake_ping(self, pinged):
        assert pinged.id == "deepseek-flash"
        return "pong"

    monkeypatch.setattr(ModelGateway, "ping_profile", fake_ping)
    ok, message, latency = await gateway.test_profile(profile)
    assert ok is True
    assert "pong" in message
    assert latency >= 0


@pytest.mark.asyncio
async def test_test_profile_failure(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    """test_profile 在 ping_profile 抛 ModelCallError 时返回 ok=False。"""
    profile = store.by_id("deepseek-flash")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")

    async def fake_ping(self, pinged):
        raise ModelCallError("provider error")

    monkeypatch.setattr(ModelGateway, "ping_profile", fake_ping)
    ok, message, latency = await gateway.test_profile(profile)
    assert ok is False
    assert "provider error" in message
    assert latency >= 0


@pytest.mark.asyncio
async def test_test_profile_without_card_uses_ops_ping(
    gateway: ModelGateway, monkeypatch
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")

    async def fake_complete_recipe(self, recipe_id, messages, **kwargs):
        assert recipe_id == "ops.ping"
        return "pong"

    monkeypatch.setattr(ModelGateway, "complete_recipe", fake_complete_recipe)
    ok, message, latency = await gateway.test_profile()
    assert ok is True
    assert "pong" in message
    assert latency >= 0


@pytest.mark.asyncio
async def test_ping_explicit_thinking_card_uses_32_tokens_thinking_off(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    captured: dict = {}

    async def fake_acompletion(**kwargs):
        captured.update(kwargs)
        choice = type(
            "C",
            (),
            {
                "message": type("M", (), {"content": "pong"})(),
                "finish_reason": "stop",
            },
        )()
        return type("R", (), {"choices": [choice]})()

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(lambda: type("L", (), {"acompletion": staticmethod(fake_acompletion)})()),
    )

    profile = store.by_id("deepseek-reasoning")
    assert profile is not None
    ok, message, latency = await gateway.test_profile(profile)
    assert ok is True
    assert "pong" in message
    assert latency >= 0
    assert captured["max_tokens"] == 32
    assert captured["max_tokens"] != 1
    assert captured["model"] == "deepseek/deepseek-v4-pro"
    assert captured["extra_body"]["thinking"]["type"] == "disabled"
    assert captured["reasoning_effort"] == "none"


# ── complete() with base_url / retry ──


@pytest.mark.asyncio
async def test_complete_with_base_url(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    """complete() 应把 env DEEPSEEK_BASE_URL 作为 api_base 传入 litellm。"""
    profile = store.by_id("deepseek-reasoning")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://custom.deepseek.com/v1")

    class _Choice:
        message = type("M", (), {"content": "hello"})()

    class _Response:
        choices = [_Choice()]

    captured: dict = {}

    async def fake_acompletion(**kwargs):
        captured.update(kwargs)
        return _Response()

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(lambda: type("L", (), {"acompletion": staticmethod(fake_acompletion)})()),
    )

    result = await gateway.complete(profile, [{"role": "user", "content": "hi"}])
    assert result == "hello"
    assert captured.get("api_base") == "https://custom.deepseek.com/v1"


@pytest.mark.asyncio
async def test_complete_retry_transient_succeeds(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    """瞬时错误重试后最终成功。"""
    profile = store.by_id("deepseek-flash")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")

    class _Choice:
        message = type("M", (), {"content": "ok"})

    class _Response:
        choices = [_Choice()]

    call_count = 0

    async def fake_acompletion(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise RuntimeError("transient failure")
        return _Response()

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(lambda: type("L", (), {"acompletion": staticmethod(fake_acompletion)})()),
    )

    gw = ModelGateway(store)
    gw.max_retries = 2
    result = await gw.complete(profile, [{"role": "user", "content": "hi"}])
    assert result == "ok"
    assert call_count == 2


@pytest.mark.asyncio
async def test_complete_no_retry_on_auth_error(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    """认证错误 (AuthenticationError) 不应重试，直接抛 ModelCallError。"""
    profile = store.by_id("deepseek-flash")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")

    call_count = 0

    from litellm import exceptions as litellm_exc

    async def fake_acompletion(**kwargs):
        nonlocal call_count
        call_count += 1
        raise litellm_exc.AuthenticationError(
            message="bad key",
            llm_provider="deepseek",
            model="deepseek-v4-flash",
        )

    _fake_litellm = type("L", (), {"acompletion": staticmethod(fake_acompletion)})()

    monkeypatch.setattr(
        ModelGateway, "_import_litellm", staticmethod(lambda: _fake_litellm)
    )

    gw = ModelGateway(store)
    gw.max_retries = 2
    with pytest.raises(ModelCallError) as caught:
        await gw.complete(profile, [{"role": "user", "content": "hi"}])
    assert caught.value.code == "MODEL_AUTH_FAILED"
    assert call_count == 1  # 仅一次，无重试
    assert caught.value.kind is ModelCallFailureKind.REQUEST


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("provider_error", "expected_code"),
    [
        ("bad_request", "MODEL_REQUEST_INVALID"),
        ("not_found", "MODEL_NOT_FOUND"),
        ("timeout", "MODEL_TIMEOUT"),
        ("unavailable", "MODEL_UPSTREAM_UNAVAILABLE"),
    ],
)
async def test_complete_classifies_provider_failures_safely(
    gateway: ModelGateway,
    store: ProfileStore,
    monkeypatch,
    provider_error: str,
    expected_code: str,
) -> None:
    from litellm import exceptions as litellm_exc

    profile = store.by_id("deepseek-reasoning")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    errors = {
        "bad_request": litellm_exc.BadRequestError(
            message="secret request body",
            model="private-model",
            llm_provider="deepseek",
        ),
        "not_found": litellm_exc.NotFoundError(
            message="secret model name",
            model="private-model",
            llm_provider="deepseek",
        ),
        "timeout": litellm_exc.Timeout(
            message="secret upstream host",
            model="private-model",
            llm_provider="deepseek",
        ),
        "unavailable": litellm_exc.ServiceUnavailableError(
            message="secret provider response",
            model="private-model",
            llm_provider="deepseek",
        ),
    }

    def fail(*args, **kwargs):
        raise errors[provider_error]

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(lambda: type("L", (), {"completion": staticmethod(fail)})()),
    )

    with pytest.raises(ModelCallError) as caught:
        await gateway.complete(
            profile,
            [{"role": "user", "content": "hi"}],
            retry_ambiguous=False,
        )

    assert caught.value.code == expected_code
    assert "secret" not in str(caught.value)
    assert "private-model" not in str(caught.value)


@pytest.mark.asyncio
async def test_complete_with_tools_normalizes_provider_tool_calls(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    from mo_api.models.model import ModelToolDefinition

    profile = store.by_id("deepseek-reasoning")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    captured: dict = {}

    function = type(
        "Function",
        (),
        {"name": "task_manage__get_task", "arguments": '{"task_id":"task-1"}'},
    )()
    tool_call = type("ToolCall", (), {"id": "provider-call-1", "function": function})()
    message = type("Message", (), {"content": None, "tool_calls": [tool_call]})()
    response = type("Response", (), {"choices": [type("Choice", (), {"message": message})()]})()

    async def fake_acompletion(**kwargs):
        captured.update(kwargs)
        return response

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(lambda: type("L", (), {"acompletion": staticmethod(fake_acompletion)})()),
    )

    result = await gateway.complete_with_tools(
        profile,
        [{"role": "user", "content": "show task-1"}],
        tools=[
            ModelToolDefinition(
                name="task_manage.get_task",
                description="Read one MO task",
                parameters={
                    "type": "object",
                    "properties": {"task_id": {"type": "string"}},
                    "required": ["task_id"],
                    "additionalProperties": False,
                },
            )
        ],
    )

    assert result.content is None
    assert result.tool_calls[0].id == "provider-call-1"
    assert result.tool_calls[0].name == "task_manage.get_task"
    assert result.tool_calls[0].arguments == {"task_id": "task-1"}
    assert captured["tool_choice"] == "auto"
    # Providers only accept ^[a-zA-Z0-9_-]+$; the dotted registered name is
    # encoded on the wire and mapped back on the reply.
    assert captured["tools"][0]["function"]["name"] == "task_manage__get_task"


@pytest.mark.asyncio
async def test_complete_with_tools_uses_async_provider_call_and_parses_tools(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    from mo_api.models.model import ModelToolDefinition

    profile = store.by_id("deepseek-reasoning")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    captured: dict = {}
    function = type("Function", (), {"name": "task.read", "arguments": '{"id":"a"}'})()
    tool_call = type("ToolCall", (), {"id": "call-a", "function": function})()
    message = type("Message", (), {"content": "done", "tool_calls": [tool_call]})()
    response = type("Response", (), {"choices": [type("Choice", (), {"message": message})()]})()

    async def fake_acompletion(**kwargs):
        captured.update(kwargs)
        return response

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(lambda: type("L", (), {"acompletion": staticmethod(fake_acompletion)})()),
    )

    result = await gateway.complete_with_tools(
        profile,
        [{"role": "user", "content": "read a"}],
        tools=[
            ModelToolDefinition(
                name="task.read",
                description="Read a task",
                parameters={"type": "object"},
            )
        ],
        timeout=0.2,
        retry_ambiguous=False,
    )

    assert result.content == "done"
    assert result.tool_calls[0].arguments == {"id": "a"}
    assert captured["timeout"] == 0.2
    assert captured["num_retries"] == 0


@pytest.mark.asyncio
async def test_complete_with_tools_enforces_async_deadline_and_cancels_provider(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    profile = store.by_id("deepseek-reasoning")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    calls: list[dict] = []
    cancelled = asyncio.Event()

    async def fake_acompletion(**kwargs):
        calls.append(kwargs)
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    def slow_sync_completion(**_kwargs):
        time.sleep(0.25)
        raise RuntimeError("raw provider secret")

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(
            lambda: type(
                "L",
                (),
                {
                    "acompletion": staticmethod(fake_acompletion),
                    "completion": staticmethod(slow_sync_completion),
                },
            )()
        ),
    )

    started = time.perf_counter()
    with pytest.raises(ModelCallError) as exc:
        await gateway.complete_with_tools(
            profile,
            [{"role": "user", "content": "do not leak this prompt"}],
            tools=[],
            timeout=0.02,
            retry_ambiguous=False,
        )
    elapsed = time.perf_counter() - started

    assert elapsed < 0.12
    assert len(calls) == 1
    assert calls[0]["num_retries"] == 0
    assert cancelled.is_set()
    assert "secret" not in str(exc.value).lower()
    assert "prompt" not in str(exc.value).lower()


@pytest.mark.asyncio
async def test_complete_with_tools_can_disable_ambiguous_retry(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    profile = store.by_id("deepseek-reasoning")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    calls = 0

    async def fail_after_possible_send(**kwargs):
        nonlocal calls
        calls += 1
        raise TimeoutError("ambiguous provider completion")

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(
            lambda: type(
                "L", (), {"acompletion": staticmethod(fail_after_possible_send)}
            )()
        ),
    )
    gateway.max_retries = 2

    with pytest.raises(ModelCallError):
        await gateway.complete_with_tools(
            profile,
            [{"role": "user", "content": "hello"}],
            tools=[],
            retry_ambiguous=False,
        )

    assert calls == 1


@pytest.mark.asyncio
async def test_complete_with_tools_rejects_invalid_provider_arguments(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    from mo_api.models.model import ModelToolDefinition

    profile = store.by_id("deepseek-reasoning")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    function = type(
        "Function",
        (),
        {"name": "task_manage.get_task", "arguments": "not-json"},
    )()
    tool_call = type("ToolCall", (), {"id": "provider-call-1", "function": function})()
    message = type("Message", (), {"content": None, "tool_calls": [tool_call]})()
    response = type("Response", (), {"choices": [type("Choice", (), {"message": message})()]})()

    async def fake_acompletion(**_kwargs):
        return response

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(
            lambda: type(
                "L",
                (),
                {"acompletion": staticmethod(fake_acompletion)},
            )()
        ),
    )

    with pytest.raises(ModelCallError, match="invalid tool arguments") as caught:
        await gateway.complete_with_tools(
            profile,
            [{"role": "user", "content": "show task"}],
            tools=[
                ModelToolDefinition(
                    name="task_manage.get_task",
                    description="Read one MO task",
                    parameters={"type": "object"},
                )
            ],
        )

    assert caught.value.code == "MODEL_RESPONSE_INVALID"


@pytest.mark.asyncio
async def test_complete_rejects_malformed_provider_response(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    profile = store.by_id("deepseek-reasoning")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(
            lambda: type(
                "L",
                (),
                {"completion": staticmethod(lambda *args, **kwargs: object())},
            )()
        ),
    )

    with pytest.raises(ModelCallError) as caught:
        await gateway.complete(
            profile,
            [{"role": "user", "content": "hi"}],
            retry_ambiguous=False,
        )

    assert caught.value.code == "MODEL_RESPONSE_INVALID"


@pytest.mark.asyncio
async def test_complete_with_tools_rejects_malformed_provider_response(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    profile = store.by_id("deepseek-reasoning")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(
            lambda: type(
                "L",
                (),
                {"completion": staticmethod(lambda *args, **kwargs: object())},
            )()
        ),
    )

    with pytest.raises(ModelCallError) as caught:
        await gateway.complete_with_tools(
            profile,
            [{"role": "user", "content": "hi"}],
            tools=[],
            retry_ambiguous=False,
        )

    assert caught.value.code == "MODEL_RESPONSE_INVALID"


@pytest.fixture
def patched_profiles(monkeypatch, profiles_file: Path):
    monkeypatch.setenv("MODEL_PROFILES_PATH", str(profiles_file))
    monkeypatch.setenv("MODEL_ROLE_THINKING", "deepseek-reasoning")
    monkeypatch.setenv("MODEL_ROLE_FAST", "deepseek-flash")
    monkeypatch.setenv("MODEL_ROLE_VISION", "kimi-vision")
    monkeypatch.setenv("MODEL_ROLE_EMBEDDING", "qwen-embedding-vision-flash")
    get_settings.cache_clear()
    reset_profiles_cache()
    reset_model_gateway_cache()
    yield
    get_settings.cache_clear()
    reset_profiles_cache()
    reset_model_gateway_cache()


def _fake_pong_acompletion(captured: dict):
    async def fake_acompletion(**kwargs):
        captured.update(kwargs)
        choice = type(
            "C",
            (),
            {
                "message": type("M", (), {"content": "pong"})(),
                "finish_reason": "stop",
            },
        )()
        return type("R", (), {"choices": [choice]})()

    return fake_acompletion


@pytest.mark.asyncio
async def test_capabilities_endpoint(client, patched_profiles) -> None:
    resp = await client.get("/api/models/capabilities")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["profiles"]) == 3
    assert "default_routes" in body
    roles = body["roles"]
    assert set(roles) == {"thinking", "fast", "vision", "embedding"}
    assert roles["fast"] == "deepseek-flash"
    assert roles["thinking"] == "deepseek-reasoning"
    assert roles["vision"] == "kimi-vision"
    assert roles["embedding"] == "qwen-embedding-vision-flash"
    store = get_profile_store()
    assert roles == store.roles
    assert body["default_routes"] == store.default_routes
    for profile in body["profiles"]:
        assert "api_key" not in profile
        assert "api_key_env" not in profile
        assert "has_api_key" in profile


@pytest.mark.asyncio
async def test_test_endpoint_missing_key_returns_409(
    client, patched_profiles, monkeypatch
) -> None:
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    resp = await client.post(
        "/api/models/test",
        json={"profile_id": "deepseek-reasoning"},
    )
    assert resp.status_code == 409
    assert "DEEPSEEK_API_KEY" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_test_endpoint_success_mocked(
    client, patched_profiles, monkeypatch
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")

    async def fake_test(self, profile):
        return True, "ok: pong", 12

    monkeypatch.setattr(
        "mo_api.adapters.model_gateway.gateway.ModelGateway.test_profile",
        fake_test,
    )

    resp = await client.post(
        "/api/models/test",
        json={"profile_id": "deepseek-flash"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["profile_id"] == "deepseek-flash"
    assert body["latency_ms"] == 12


@pytest.mark.asyncio
async def test_test_endpoint_without_profile_id_uses_ops_ping(
    client, patched_profiles, monkeypatch
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    captured: dict = {}
    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(
            lambda: type(
                "L",
                (),
                {"acompletion": staticmethod(_fake_pong_acompletion(captured))},
            )()
        ),
    )

    resp = await client.post("/api/models/test", json={})
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["profile_id"] == "deepseek-flash"
    assert captured["max_tokens"] == 32
    assert captured["max_tokens"] != 1
    assert captured["model"] == "deepseek/deepseek-flash"
    assert captured["extra_body"]["thinking"]["type"] == "disabled"


@pytest.mark.asyncio
async def test_test_endpoint_with_profile_id_pings_that_card(
    client, patched_profiles, monkeypatch
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    captured: dict = {}
    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(
            lambda: type(
                "L",
                (),
                {"acompletion": staticmethod(_fake_pong_acompletion(captured))},
            )()
        ),
    )

    resp = await client.post(
        "/api/models/test",
        json={"profile_id": "deepseek-reasoning"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["profile_id"] == "deepseek-reasoning"
    assert captured["max_tokens"] == 32
    assert captured["max_tokens"] != 1
    assert captured["model"] == "deepseek/deepseek-v4-pro"
    assert captured["extra_body"]["thinking"]["type"] == "disabled"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "make_error",
    [
        lambda exc: exc.BadRequestError(
            message='{"error":{"message":"Insufficient Balance","code":"invalid_request_error"}}',
            llm_provider="deepseek",
            model="deepseek-v4-flash",
        ),
        lambda exc: exc.RateLimitError(
            message="You exceeded your current quota (insufficient_quota)",
            llm_provider="openai",
            model="gpt",
        ),
        lambda exc: type("PaymentRequired", (Exception,), {"status_code": 402})("402"),
    ],
)
async def test_an_empty_model_account_is_its_own_code_and_never_retried(
    store: ProfileStore, monkeypatch, make_error
) -> None:
    profile = store.by_id("deepseek-flash")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    from litellm import exceptions as litellm_exc

    calls = 0

    async def fake_acompletion(**kwargs):
        nonlocal calls
        calls += 1
        raise make_error(litellm_exc)

    fake = type("L", (), {"acompletion": staticmethod(fake_acompletion)})()
    monkeypatch.setattr(ModelGateway, "_import_litellm", staticmethod(lambda: fake))
    gw = ModelGateway(store)
    gw.max_retries = 3
    with pytest.raises(ModelCallError) as caught:
        await gw.complete(profile, [{"role": "user", "content": "hi"}])
    assert caught.value.code == "MODEL_QUOTA_EXHAUSTED"
    assert caught.value.kind is ModelCallFailureKind.REQUEST
    assert calls == 1
    assert "Insufficient" not in str(caught.value)


def test_a_plain_bad_request_is_not_an_account_problem() -> None:
    from litellm import exceptions as litellm_exc

    from mo_api.adapters.model_gateway.gateway import _provider_failure

    kind, code, retryable = _provider_failure(
        litellm_exc.BadRequestError(message="messages[0] is invalid", llm_provider="deepseek", model="m")
    )
    assert code == "MODEL_REQUEST_INVALID" and retryable is False
