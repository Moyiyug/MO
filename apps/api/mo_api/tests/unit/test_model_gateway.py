"""ModelGateway 单元与路由测试（PRD F-012）。"""

from __future__ import annotations

import json
import traceback
from pathlib import Path

import pytest

from mo_api.adapters.model_gateway.gateway import ModelCallError, ModelGateway
from mo_api.adapters.model_gateway.profiles import (
    ModelConfigError,
    ProfileStore,
    load_profiles,
    reset_profiles_cache,
)
from mo_api.adapters.model_gateway.gateway import reset_model_gateway_cache
from mo_api.config import get_settings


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
                "model_name": "deepseek-v4-flash",
                "api_key_env": "DEEPSEEK_API_KEY",
                "capabilities": {"text": True, "json_mode": True},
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
    return ProfileStore(load_profiles(profiles_file))


@pytest.fixture
def gateway(store: ProfileStore) -> ModelGateway:
    return ModelGateway(store)


def test_load_profiles_parses_json(profiles_file: Path) -> None:
    config = load_profiles(profiles_file)
    assert len(config.profiles) == 3
    assert config.default_routes["vision"] == "kimi-vision"


def test_select_reasoning_uses_default_route(gateway: ModelGateway) -> None:
    profile = gateway.select(need_reasoning=True)
    assert profile.id == "deepseek-reasoning"


def test_select_vision_uses_kimi(gateway: ModelGateway) -> None:
    profile = gateway.select(need_vision=True)
    assert profile.id == "kimi-vision"


def test_select_vision_without_profile_raises(
    no_vision_profiles_file: Path,
) -> None:
    store = ProfileStore(load_profiles(no_vision_profiles_file))
    gw = ModelGateway(store)
    with pytest.raises(ModelConfigError, match="no model profile satisfies"):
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

    def fake_completion(*_args, **kwargs):
        assert kwargs["api_key"] == "secret-key-value"
        assert "response_format" not in kwargs
        return _Response()

    from mo_api.adapters.model_gateway.gateway import ModelGateway as GW

    monkeypatch.setattr(
        GW,
        "_import_litellm",
        staticmethod(
            lambda: type("L", (), {"completion": fake_completion})(),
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

    def fake_completion(*_args, **kwargs):
        captured.update(kwargs)
        return _Response()

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(lambda: type("L", (), {"completion": fake_completion})()),
    )

    result = await gateway.complete(
        profile,
        [{"role": "user", "content": "json please"}],
        json_mode=True,
    )
    assert result == "{}"
    assert captured["response_format"] == {"type": "json_object"}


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

    def boom(*_args, **_kwargs):
        raise RuntimeError("provider exploded with sk-secret")

    from mo_api.adapters.model_gateway.gateway import ModelGateway as GW

    monkeypatch.setattr(
        GW,
        "_import_litellm",
        staticmethod(lambda: type("L", (), {"completion": boom})()),
    )
    gw = ModelGateway(store)
    gw.max_retries = 0

    with pytest.raises(ModelCallError) as exc:
        await gw.complete(profile, [{"role": "user", "content": "hi"}])
    assert "sk-secret" not in str(exc.value)
    assert "sk-secret" not in "".join(traceback.format_exception(exc.value))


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
    assert profile.id == "deepseek-reasoning"


def test_select_tool_calling_without_capable_profile_raises(
    no_vision_profiles_file: Path,
) -> None:
    store = ProfileStore(load_profiles(no_vision_profiles_file))
    gateway = ModelGateway(store)

    with pytest.raises(ModelConfigError, match="tool_calling"):
        gateway.select(need_tool_calling=True)


def test_default_routes_order_respected(gateway: ModelGateway, store: ProfileStore) -> None:
    """不需要特定能力时，以 default_routes 中首次出现的 profile 为准。"""
    profile = gateway.select()
    # deepseek-reasoning 在 default_routes 中出现最早
    assert profile.id == "deepseek-reasoning"


# ── gateway.test_profile ──


@pytest.mark.asyncio
async def test_test_profile_success(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    """test_profile 在 complete 成功时返回 ok=True 及响应预览和延迟。"""
    profile = store.by_id("deepseek-flash")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")

    async def fake_complete(self, profile, messages, **kwargs):
        return "pong"

    monkeypatch.setattr(ModelGateway, "complete", fake_complete)
    ok, message, latency = await gateway.test_profile(profile)
    assert ok is True
    assert "pong" in message
    assert latency >= 0


@pytest.mark.asyncio
async def test_test_profile_failure(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    """test_profile 在 complete 抛 ModelCallError 时返回 ok=False。"""
    profile = store.by_id("deepseek-flash")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")

    async def fake_complete(self, profile, messages, **kwargs):
        raise ModelCallError("provider error")

    monkeypatch.setattr(ModelGateway, "complete", fake_complete)
    ok, message, latency = await gateway.test_profile(profile)
    assert ok is False
    assert "provider error" in message
    assert latency >= 0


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

    def fake_completion(*args, **kwargs):
        captured.update(kwargs)
        return _Response()

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(lambda: type("L", (), {"completion": fake_completion})()),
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

    def fake_completion(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise RuntimeError("transient failure")
        return _Response()

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(lambda: type("L", (), {"completion": fake_completion})()),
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

    def fake_completion(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        raise litellm_exc.AuthenticationError(
            message="bad key",
            llm_provider="deepseek",
            model="deepseek-v4-flash",
        )

    _fake_litellm = type("L", (), {"completion": staticmethod(fake_completion)})()

    monkeypatch.setattr(
        ModelGateway, "_import_litellm", staticmethod(lambda: _fake_litellm)
    )

    gw = ModelGateway(store)
    gw.max_retries = 2
    with pytest.raises(ModelCallError) as caught:
        await gw.complete(profile, [{"role": "user", "content": "hi"}])
    assert caught.value.code == "MODEL_AUTH_FAILED"
    assert call_count == 1  # 仅一次，无重试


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
        {"name": "task_manage.get_task", "arguments": '{"task_id":"task-1"}'},
    )()
    tool_call = type("ToolCall", (), {"id": "provider-call-1", "function": function})()
    message = type("Message", (), {"content": None, "tool_calls": [tool_call]})()
    response = type("Response", (), {"choices": [type("Choice", (), {"message": message})()]})()

    def fake_completion(*args, **kwargs):
        captured.update(kwargs)
        return response

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(lambda: type("L", (), {"completion": fake_completion})()),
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
    assert captured["tools"][0]["function"]["name"] == "task_manage.get_task"


@pytest.mark.asyncio
async def test_complete_with_tools_can_disable_ambiguous_retry(
    gateway: ModelGateway, store: ProfileStore, monkeypatch
) -> None:
    profile = store.by_id("deepseek-reasoning")
    assert profile is not None
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    calls = 0

    def fail_after_possible_send(*args, **kwargs):
        nonlocal calls
        calls += 1
        raise TimeoutError("ambiguous provider completion")

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(
            lambda: type(
                "L", (), {"completion": staticmethod(fail_after_possible_send)}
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

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(lambda: type("L", (), {"completion": lambda *a, **k: response})()),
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
    get_settings.cache_clear()
    reset_profiles_cache()
    reset_model_gateway_cache()
    yield
    get_settings.cache_clear()
    reset_profiles_cache()
    reset_model_gateway_cache()


@pytest.mark.asyncio
async def test_capabilities_endpoint(client, patched_profiles) -> None:
    resp = await client.get("/api/models/capabilities")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["profiles"]) == 3
    assert "default_routes" in body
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
