"""Provider-safe tool names: DeepSeek/OpenAI reject dotted function names."""

from __future__ import annotations

import pytest

from mo_api.adapters.model_gateway.gateway import ModelGateway
from mo_api.adapters.model_gateway.profiles import ProfileStore, load_profiles
from mo_api.adapters.model_gateway.tool_names import (
    PROVIDER_TOOL_NAME_PATTERN,
    ToolNameMap,
)
from mo_api.config import get_settings
from mo_api.models.model import ModelToolDefinition


def test_dotted_names_are_encoded_and_mapped_back() -> None:
    names = ["task_manage.create_task", "report.read", "already_ok", "a-b"]
    name_map = ToolNameMap(names)
    for name in names:
        provider = name_map.to_provider(name)
        assert PROVIDER_TOOL_NAME_PATTERN.match(provider), provider
        assert name_map.to_registered(provider) == name
    assert name_map.to_provider("already_ok") == "already_ok"
    assert name_map.to_provider("task_manage.create_task") == "task_manage__create_task"


def test_colliding_and_long_names_stay_unique_and_valid() -> None:
    names = ["a.b", "a__b", "x" * 80 + ".y", "x" * 80 + ".z"]
    name_map = ToolNameMap(names)
    providers = [name_map.to_provider(n) for n in names]
    assert len(set(providers)) == len(providers)
    for name, provider in zip(names, providers):
        assert PROVIDER_TOOL_NAME_PATTERN.match(provider)
        assert name_map.to_registered(provider) == name


def test_history_messages_are_encoded_without_mutating_input() -> None:
    name_map = ToolNameMap(["task_manage.list_tasks"])
    history = [
        {"role": "user", "content": "list"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "task_manage.list_tasks", "arguments": "{}"},
                }
            ],
        },
        {"role": "tool", "content": "[]", "tool_call_id": "c1"},
    ]
    encoded = name_map.encode_messages(history)
    assert encoded[1]["tool_calls"][0]["function"]["name"] == "task_manage__list_tasks"
    assert history[1]["tool_calls"][0]["function"]["name"] == "task_manage.list_tasks"


@pytest.mark.asyncio
async def test_recipe_tool_turn_sends_safe_names_and_returns_registered_names(
    monkeypatch,
) -> None:
    settings = get_settings()
    store = ProfileStore(
        load_profiles(settings.model_profiles_path),
        roles={
            "thinking": "deepseek-flash",
            "fast": "deepseek-flash",
            "vision": "deepseek-flash",
            "embedding": "deepseek-flash",
        },
    )
    gateway = ModelGateway(store)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    captured: dict = {}

    function = type(
        "Function", (), {"name": "task_manage__list_tasks", "arguments": "{}"}
    )()
    tool_call = type("ToolCall", (), {"id": "p1", "function": function})()
    message = type("Message", (), {"content": None, "tool_calls": [tool_call]})()
    choice = type("Choice", (), {"message": message, "finish_reason": "tool_calls"})()
    response = type("Response", (), {"choices": [choice]})()

    async def fake_provider(self, profile, kwargs, **_ignored):
        captured.update(kwargs)
        return response

    monkeypatch.setattr(ModelGateway, "_invoke_provider", fake_provider)

    turn = await gateway.complete_recipe_with_tools(
        "agent.turn_fast",
        [
            {"role": "user", "content": "list"},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "old",
                        "type": "function",
                        "function": {"name": "task_manage.list_tasks", "arguments": "{}"},
                    }
                ],
            },
            {"role": "tool", "content": "[]", "tool_call_id": "old"},
        ],
        tools=[
            ModelToolDefinition(
                name="task_manage.list_tasks",
                description="List tasks",
                parameters={"type": "object", "properties": {}},
            )
        ],
    )

    sent = [t["function"]["name"] for t in captured["tools"]]
    assert all(PROVIDER_TOOL_NAME_PATTERN.match(n) for n in sent)
    history_name = captured["messages"][1]["tool_calls"][0]["function"]["name"]
    assert PROVIDER_TOOL_NAME_PATTERN.match(history_name)
    assert turn.tool_calls[0].name == "task_manage.list_tasks"
