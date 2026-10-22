"""Call-recipe catalog and complete_recipe tests (PRD F-012)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from mo_api.adapters.model_gateway.gateway import (
    ModelCallError,
    ModelCallFailureKind,
    ModelGateway,
)
from mo_api.adapters.model_gateway.profiles import (
    ModelConfigError,
    ProfileStore,
    load_profiles,
)
from mo_api.adapters.model_gateway.recipes import CallRecipe, RECIPES, get_recipe
from mo_api.adapters.model_gateway.vendor import build_completion_kwargs
from mo_api.models.model import ModelRole, ModelToolDefinition, ThinkingLevel

_FIXTURE_ROLES = {
    "thinking": "deepseek-reasoning",
    "fast": "deepseek-flash",
    "vision": "kimi-vision",
    "embedding": "deepseek-flash",
}

_PING = [{"role": "user", "content": "ping"}]
_BRIEF_MESSAGES = [{"role": "user", "content": "brief"}]


@pytest.fixture
def profiles_file(tmp_path: Path) -> Path:
    config = {
        "profiles": [
            {
                "id": "deepseek-reasoning",
                "provider": "deepseek",
                "model_name": "deepseek-v4-pro",
                "api_key_env": "DEEPSEEK_API_KEY",
                "capabilities": {
                    "text": True,
                    "reasoning": True,
                    "tool_calling": True,
                    "json_mode": True,
                    "long_context": True,
                },
                "default_temperature": 0.3,
                "reasoning_effort": "high",
            },
            {
                "id": "deepseek-flash",
                "provider": "deepseek",
                "model_name": "deepseek-flash",
                "api_key_env": "DEEPSEEK_API_KEY",
                "capabilities": {
                    "text": True,
                    "json_mode": True,
                    "tool_calling": True,
                },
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
def store(profiles_file: Path) -> ProfileStore:
    return ProfileStore(load_profiles(profiles_file), roles=_FIXTURE_ROLES)


@pytest.fixture
def gateway(store: ProfileStore) -> ModelGateway:
    gw = ModelGateway(store)
    gw.max_retries = 0
    return gw


def _patch_acompletion(monkeypatch: pytest.MonkeyPatch, fake: Any) -> None:
    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        staticmethod(lambda: type("L", (), {"acompletion": staticmethod(fake)})()),
    )


def _text_response(content: str, finish_reason: str | None = "stop") -> Any:
    choice = type(
        "Choice",
        (),
        {
            "message": type("Message", (), {"content": content})(),
            "finish_reason": finish_reason,
        },
    )()
    return type("Response", (), {"choices": [choice]})()


def _tool_response() -> Any:
    function = type(
        "Function",
        (),
        {"name": "task.read", "arguments": '{"id":"a"}'},
    )()
    tool_call = type("ToolCall", (), {"id": "call-a", "function": function})()
    message = type("Message", (), {"content": None, "tool_calls": [tool_call]})()
    return type("Response", (), {"choices": [type("Choice", (), {"message": message})()]})()


# ── catalog ───────────────────────────────────────────────────────────────


_CATALOG_SPEC: list[tuple[str, ModelRole, ThinkingLevel, bool, int, float | None, bool]] = [
    ("ops.ping", ModelRole.FAST, ThinkingLevel.OFF, False, 32, None, False),
    ("discovery.brief", ModelRole.FAST, ThinkingLevel.OFF, True, 2048, None, False),
    ("discovery.paper_queries", ModelRole.FAST, ThinkingLevel.OFF, True, 512, None, False),
    ("discovery.paper_rerank", ModelRole.FAST, ThinkingLevel.OFF, True, 2048, None, False),
    ("discovery.rerank", ModelRole.FAST, ThinkingLevel.OFF, True, 2048, None, False),
    ("repo.card_infer", ModelRole.FAST, ThinkingLevel.OFF, True, 1024, None, False),
    ("code.understanding", ModelRole.FAST, ThinkingLevel.OFF, True, 1024, None, False),
    ("paper.classify_material", ModelRole.FAST, ThinkingLevel.OFF, True, 512, None, False),
    ("comparison.score_dimension", ModelRole.FAST, ThinkingLevel.OFF, True, 512, None, False),
    ("reproducibility.score_dimension", ModelRole.FAST, ThinkingLevel.OFF, True, 512, None, False),
    ("agent.select_skill", ModelRole.FAST, ThinkingLevel.OFF, True, 512, None, False),
    ("agent.turn_fast", ModelRole.FAST, ThinkingLevel.OFF, False, 6144, None, True),
    ("agent.turn_thinking", ModelRole.THINKING, ThinkingLevel.HIGH, False, 65536, 120.0, True),
    ("artifact.enhance", ModelRole.FAST, ThinkingLevel.OFF, True, 16384, None, False),
    ("report.execution_summary", ModelRole.FAST, ThinkingLevel.OFF, False, 1024, None, False),
    ("report.section_polish", ModelRole.THINKING, ThinkingLevel.HIGH, True, 65536, 120.0, False),
    ("report.final_polish", ModelRole.THINKING, ThinkingLevel.HIGH, False, 65536, 120.0, False),
    ("report.research_synthesis", ModelRole.THINKING, ThinkingLevel.HIGH, True, 65536, 120.0, False),
    ("report.outline", ModelRole.FAST, ThinkingLevel.OFF, True, 32768, 120.0, False),
    ("report.section", ModelRole.FAST, ThinkingLevel.OFF, True, 32768, 120.0, False),
    ("report.grounding", ModelRole.FAST, ThinkingLevel.OFF, True, 16384, 120.0, False),
    ("report.comparison_table", ModelRole.FAST, ThinkingLevel.OFF, True, 16384, 120.0, False),
    ("report.section_repair", ModelRole.THINKING, ThinkingLevel.HIGH, True, 65536, 120.0, False),
    ("report.claim_stance", ModelRole.FAST, ThinkingLevel.OFF, True, 4096, 120.0, False),
    ("report.grounding_precise", ModelRole.THINKING, ThinkingLevel.HIGH, True, 65536, 120.0, False),
    ("report.pedagogy", ModelRole.FAST, ThinkingLevel.OFF, True, 16384, 120.0, False),
    ("report.editor", ModelRole.THINKING, ThinkingLevel.HIGH, True, 65536, 120.0, False),
    ("mechanism.explain_path", ModelRole.FAST, ThinkingLevel.OFF, True, 4096, None, False),
    ("mechanism.summarize", ModelRole.FAST, ThinkingLevel.OFF, True, 3072, None, False),
    ("notebook.studio", ModelRole.THINKING, ThinkingLevel.LOW, False, 16384, 240.0, False),
    ("notebook.tutor_plan", ModelRole.THINKING, ThinkingLevel.LOW, True, 8192, 180.0, False),
    ("notebook.tutor", ModelRole.FAST, ThinkingLevel.OFF, True, 4096, 120.0, False),
    ("notebook.callgraph", ModelRole.FAST, ThinkingLevel.OFF, True, 16384, 240.0, False),
    ("notebook.citecheck", ModelRole.FAST, ThinkingLevel.OFF, True, 2048, 90.0, False),
    ("notebook.faithcheck", ModelRole.FAST, ThinkingLevel.OFF, True, 2048, 90.0, False),
    ("notebook.papertree", ModelRole.FAST, ThinkingLevel.OFF, True, 256, 30.0, False),
    ("notebook.callgraph_names", ModelRole.FAST, ThinkingLevel.OFF, True, 2048, 60.0, False),
    ("paper.query_fill", ModelRole.FAST, ThinkingLevel.OFF, True, 512, None, False),
    ("paper.extract_card", ModelRole.FAST, ThinkingLevel.OFF, True, 2048, None, False),
]


def test_catalog_ids_match_spec() -> None:
    assert set(RECIPES) == {row[0] for row in _CATALOG_SPEC}
    assert len(RECIPES) == 39


@pytest.mark.parametrize(
    ("recipe_id", "role", "thinking", "json_mode", "max_tokens", "timeout", "tool_calling"),
    _CATALOG_SPEC,
)
def test_recipe_catalog_values(
    recipe_id: str,
    role: ModelRole,
    thinking: ThinkingLevel,
    json_mode: bool,
    max_tokens: int,
    timeout: float | None,
    tool_calling: bool,
) -> None:
    recipe = get_recipe(recipe_id)
    assert recipe.id == recipe_id
    assert recipe.role == role
    assert recipe.thinking == thinking
    assert recipe.json_mode is json_mode
    assert recipe.max_tokens == max_tokens
    assert recipe.timeout_seconds == timeout
    assert recipe.tool_calling is tool_calling


def test_unknown_recipe_raises() -> None:
    with pytest.raises(ModelConfigError, match="unknown model recipe: does.not.exist"):
        get_recipe("does.not.exist")


# ── resolve_role / select ─────────────────────────────────────────────────


def test_resolve_role_uses_env_slots(gateway: ModelGateway) -> None:
    assert gateway.resolve_role(ModelRole.FAST).id == "deepseek-flash"
    assert gateway.resolve_role(ModelRole.THINKING).id == "deepseek-reasoning"
    assert gateway.resolve_role(ModelRole.VISION).id == "kimi-vision"


def test_unknown_fast_role_id_does_not_fallback(profiles_file: Path) -> None:
    store = ProfileStore(
        load_profiles(profiles_file),
        roles={
            "thinking": "deepseek-reasoning",
            "fast": "does-not-exist",
            "vision": "kimi-vision",
            "embedding": "deepseek-flash",
        },
    )
    gateway = ModelGateway(store)
    with pytest.raises(ModelConfigError, match="unknown profile: does-not-exist"):
        gateway.resolve_role(ModelRole.FAST)
    assert gateway.resolve_role(ModelRole.THINKING).id == "deepseek-reasoning"


@pytest.mark.asyncio
async def test_complete_recipe_unknown_fast_role_does_not_fallback(
    profiles_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = ProfileStore(
        load_profiles(profiles_file),
        roles={
            "thinking": "deepseek-reasoning",
            "fast": "does-not-exist",
            "vision": "kimi-vision",
            "embedding": "deepseek-flash",
        },
    )
    gateway = ModelGateway(store)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    with pytest.raises(ModelConfigError, match="unknown profile: does-not-exist"):
        await gateway.complete_recipe("discovery.brief", _BRIEF_MESSAGES)
    assert gateway.resolve_role(ModelRole.THINKING).id == "deepseek-reasoning"


@pytest.mark.asyncio
async def test_unknown_recipe_via_complete_recipe(gateway: ModelGateway) -> None:
    with pytest.raises(ModelConfigError, match="unknown model recipe"):
        await gateway.complete_recipe("not.a.recipe", _BRIEF_MESSAGES)


@pytest.mark.asyncio
async def test_embedding_role_cannot_complete_recipe(
    gateway: ModelGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    embedding_recipe = CallRecipe(
        id="ops.embed",
        role=ModelRole.EMBEDDING,
        thinking=ThinkingLevel.OFF,
        max_tokens=8,
    )
    monkeypatch.setattr(
        "mo_api.adapters.model_gateway.gateway.get_recipe",
        lambda _recipe_id: embedding_recipe,
    )
    with pytest.raises(
        ModelConfigError, match="embedding role cannot be used for completion"
    ):
        await gateway.complete_recipe("ops.embed", _BRIEF_MESSAGES)


# ── complete_recipe kwargs (vendor, not a parallel translator) ─────────────


@pytest.mark.asyncio
async def test_complete_recipe_discovery_brief_sends_deepseek_thinking_off(
    gateway: ModelGateway, store: ProfileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    captured: dict[str, Any] = {}

    async def fake_acompletion(**kwargs: Any) -> Any:
        captured.update(kwargs)
        return _text_response('{"ok": true}')

    _patch_acompletion(monkeypatch, fake_acompletion)

    result = await gateway.complete_recipe("discovery.brief", _BRIEF_MESSAGES)
    assert result == '{"ok": true}'

    profile = store.profile_for_role(ModelRole.FAST)
    expected = build_completion_kwargs(
        profile,
        messages=_BRIEF_MESSAGES,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=2048,
        timeout=float(gateway.timeout_seconds),
        api_key="test-key",
        base_url=store.resolve_base_url(profile),
        temperature=None,
    )
    assert captured == expected
    assert captured["extra_body"]["thinking"]["type"] == "disabled"
    assert captured["reasoning_effort"] == "none"
    assert captured["model"] == "deepseek/deepseek-flash"
    assert captured["max_tokens"] == 2048
    assert captured["response_format"] == {"type": "json_object"}


@pytest.mark.asyncio
async def test_json_mode_truncation_is_output_limit_even_with_partial_content(
    gateway: ModelGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    calls = 0

    async def fake_acompletion(**_kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        return _text_response('{"title": "partial"', finish_reason="length")

    _patch_acompletion(monkeypatch, fake_acompletion)

    with pytest.raises(ModelCallError) as captured:
        await gateway.complete_recipe("discovery.brief", _BRIEF_MESSAGES)

    assert captured.value.kind is ModelCallFailureKind.OUTPUT_LIMIT
    assert calls == 1


@pytest.mark.asyncio
async def test_json_mode_max_tokens_finish_reason_is_output_limit(
    gateway: ModelGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")

    async def fake_acompletion(**_kwargs: Any) -> Any:
        return _text_response('{"a": 1', finish_reason="max_tokens")

    _patch_acompletion(monkeypatch, fake_acompletion)

    with pytest.raises(ModelCallError) as captured:
        await gateway.complete_recipe("discovery.brief", _BRIEF_MESSAGES)
    assert captured.value.kind is ModelCallFailureKind.OUTPUT_LIMIT


@pytest.mark.asyncio
async def test_json_high_empty_length_retries_once_with_thinking_off(
    gateway: ModelGateway, store: ProfileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    calls: list[dict[str, Any]] = []

    async def fake_acompletion(**kwargs: Any) -> Any:
        calls.append(kwargs)
        if len(calls) == 1:
            return _text_response("", finish_reason="length")
        return _text_response('{"ok": true}')

    _patch_acompletion(monkeypatch, fake_acompletion)

    result = await gateway.complete_recipe(
        "report.section_polish", [{"role": "user", "content": "polish"}]
    )
    assert result == '{"ok": true}'
    assert len(calls) == 2

    profile = store.profile_for_role(ModelRole.THINKING)
    messages = [{"role": "user", "content": "polish"}]
    first = build_completion_kwargs(
        profile,
        messages=messages,
        thinking=ThinkingLevel.HIGH,
        json_mode=True,
        max_tokens=65536,
        timeout=120.0,
        api_key="test-key",
        base_url=store.resolve_base_url(profile),
        temperature=None,
    )
    second = build_completion_kwargs(
        profile,
        messages=messages,
        thinking=ThinkingLevel.OFF,
        json_mode=True,
        max_tokens=131072,  # retry doubles the limit
        timeout=120.0,
        api_key="test-key",
        base_url=store.resolve_base_url(profile),
        temperature=None,
    )
    assert calls[0] == first
    assert calls[1] == second
    assert calls[0]["extra_body"]["thinking"]["type"] == "enabled"
    assert calls[0]["reasoning_effort"] == "high"
    assert calls[1]["extra_body"]["thinking"]["type"] == "disabled"
    assert calls[1]["reasoning_effort"] == "none"


@pytest.mark.asyncio
async def test_json_off_output_limit_does_not_retry_thinking(
    gateway: ModelGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    calls = 0

    async def fake_acompletion(**_kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        return _text_response("", finish_reason="length")

    _patch_acompletion(monkeypatch, fake_acompletion)

    with pytest.raises(ModelCallError) as captured:
        await gateway.complete_recipe("discovery.brief", _BRIEF_MESSAGES)
    assert captured.value.kind is ModelCallFailureKind.OUTPUT_LIMIT
    assert calls == 1


@pytest.mark.asyncio
async def test_test_profile_ping_uses_32_tokens_and_thinking_disabled(
    gateway: ModelGateway, store: ProfileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    captured: dict[str, Any] = {}

    async def fake_acompletion(**kwargs: Any) -> Any:
        captured.update(kwargs)
        return _text_response("pong")

    _patch_acompletion(monkeypatch, fake_acompletion)

    profile = store.profile_for_role(ModelRole.FAST)
    ok, message, latency = await gateway.test_profile(profile)
    assert ok is True
    assert "pong" in message
    assert latency >= 0

    expected = build_completion_kwargs(
        profile,
        messages=_PING,
        thinking=ThinkingLevel.OFF,
        json_mode=False,
        max_tokens=32,
        timeout=float(gateway.timeout_seconds),
        api_key="test-key",
        base_url=store.resolve_base_url(profile),
        temperature=None,
    )
    assert captured == expected
    assert captured["max_tokens"] == 32
    assert captured["extra_body"]["thinking"]["type"] == "disabled"
    assert captured["reasoning_effort"] == "none"
    assert "response_format" not in captured


@pytest.mark.asyncio
async def test_complete_recipe_with_tools_requires_tool_calling(
    gateway: ModelGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    with pytest.raises(ModelConfigError, match="does not support tool calling"):
        await gateway.complete_recipe_with_tools(
            "discovery.brief",
            _BRIEF_MESSAGES,
            tools=[],
        )


@pytest.mark.asyncio
async def test_complete_recipe_with_tools_sends_vendor_thinking_off(
    gateway: ModelGateway, store: ProfileStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    captured: dict[str, Any] = {}

    async def fake_acompletion(**kwargs: Any) -> Any:
        captured.update(kwargs)
        return _tool_response()

    _patch_acompletion(monkeypatch, fake_acompletion)

    tool = ModelToolDefinition(
        name="task.read",
        description="Read a task",
        parameters={"type": "object"},
    )
    messages = [{"role": "user", "content": "read a"}]
    turn = await gateway.complete_recipe_with_tools(
        "agent.turn_fast",
        messages,
        tools=[tool],
    )
    assert turn.tool_calls[0].name == "task.read"

    profile = store.profile_for_role(ModelRole.FAST)
    expected = build_completion_kwargs(
        profile,
        messages=messages,
        thinking=ThinkingLevel.OFF,
        json_mode=False,
        max_tokens=6144,
        timeout=float(gateway.timeout_seconds),
        api_key="test-key",
        base_url=store.resolve_base_url(profile),
        temperature=None,
        tools=[tool.to_provider_schema()],
    )
    expected["tool_choice"] = "auto"
    # 供应商只接受 ^[a-zA-Z0-9_-]+$ 的函数名：网关把 task.read 编码为 task__read。
    expected["tools"][0]["function"]["name"] = "task__read"
    assert captured == expected
    assert captured["extra_body"]["thinking"]["type"] == "disabled"
    assert captured["reasoning_effort"] == "none"
