"""dsh-style reasoning effort for agent turns: mapping, stickiness, settings persistence."""

from __future__ import annotations

import pytest

from mo_api.adapters.model_gateway.vendor import build_completion_kwargs
from mo_api.agents.model_protocol import GatewayAgentModelClient
from mo_api.kernel.adapter import sticky_reasoning_mode
from mo_api.models.model import ModelAssistantTurn, ThinkingLevel
from mo_api.models.notebook import NotebookSettings, NotebookSettingsPatch, NotebookSettingsPut


class _Gateway:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    async def complete_recipe_with_tools(self, recipe_id, messages, **kwargs):
        self.calls.append((recipe_id, kwargs))
        return ModelAssistantTurn(content='{"content":"ok","response_kind":"navigation","claims":[]}')


async def _run(level, need_reasoning=False):
    gw = _Gateway()
    kw = {} if level is None else {"thinking_level": level}
    await GatewayAgentModelClient(gw).complete([{"role": "user", "content": "hi"}], [],
                                               need_reasoning=need_reasoning, long_context=False, **kw)
    return gw.calls[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("level,recipe,thinking", [
    (None, "agent.turn_fast", None),
    ("off", "agent.turn_fast", None),
    ("low", "agent.turn_thinking", ThinkingLevel.LOW),
    ("high", "agent.turn_thinking", ThinkingLevel.HIGH),
    ("max", "agent.turn_thinking", ThinkingLevel.MAX),
])
async def test_level_selects_recipe_and_effort(level, recipe, thinking) -> None:
    rid, kwargs = await _run(level)
    assert rid == recipe
    assert kwargs.get("thinking") == thinking


@pytest.mark.asyncio
async def test_off_overrides_skill_reasoning_default() -> None:
    rid, kwargs = await _run("off", need_reasoning=True)
    assert rid == "agent.turn_fast" and "thinking" not in kwargs


def test_deepseek_wire_mapping_matches_dsh() -> None:
    from mo_api.models.model import ModelProfile

    profile = ModelProfile.model_validate({
        "id": "p", "provider": "deepseek", "model_name": "deepseek-chat", "display_name": "x",
        "role": "fast", "enabled": True, "api_key_env": "DEEPSEEK_API_KEY", "capabilities": {},
    })
    for level, (kind, effort) in {
        ThinkingLevel.OFF: ("disabled", "none"), ThinkingLevel.LOW: ("enabled", "low"),
        ThinkingLevel.HIGH: ("enabled", "high"), ThinkingLevel.MAX: ("enabled", "max"),
    }.items():
        kw = build_completion_kwargs(profile, messages=[], thinking=level, json_mode=False, max_tokens=8,
                                     timeout=1, api_key="k", base_url=None, temperature=None)
        assert kw["extra_body"] == {"thinking": {"type": kind}} and kw["reasoning_effort"] == effort


def test_settings_default_auto_and_patch_put_preserve() -> None:
    assert NotebookSettings().thinking == "auto"
    assert NotebookSettingsPatch(thinking="max", expected_revision=1).thinking == "max"
    # legacy whole-object PUT without the field must not reset the sticky choice
    assert NotebookSettingsPut().thinking is None
    with pytest.raises(Exception):
        NotebookSettingsPatch(thinking="medium", expected_revision=1)


def test_auto_mode_stays_sticky_to_history() -> None:
    hist = [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b", "reasoning_content": "r"}]
    assert sticky_reasoning_mode(hist, False) is True
    assert sticky_reasoning_mode(hist[:1], False) is False
