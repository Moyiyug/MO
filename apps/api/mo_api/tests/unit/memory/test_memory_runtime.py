"""Kernel turn runtime: memory snapshot sits right after the instructions, frozen; extraction
runs after a turn; everything is off when MO_KERNEL_MEMORY=0."""

import json
from types import SimpleNamespace as NS

import pytest
from sqlmodel import SQLModel, create_engine

from mo_api.kernel.adapter import KernelTurnRuntime
from mo_api.memory import conversation as mc
from mo_api.memory import service as ms
from mo_api.storage import repro_memory_tables as t


@pytest.fixture
def rt(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    SQLModel.metadata.create_all(engine, tables=[t.MemoryItemTable.__table__, t.MemoryAuditTable.__table__])
    svc = ms.MemoryService(engine, tmp_path / "s.json")
    monkeypatch.setattr(ms, "_SERVICE", svc)
    monkeypatch.setattr(mc, "_dir", lambda: tmp_path / "snaps")
    monkeypatch.setenv("MO_AGENT_KERNEL", "on")
    monkeypatch.setenv("MO_KERNEL_MEMORY", "on")
    base = KernelTurnRuntime.__mro__[1]
    monkeypatch.setattr(base, "_model_messages", lambda self, turn, visible=None: [
        {"role": "system", "content": "instructions"}, {"role": "user", "content": "hi"}])
    msgs = [NS(id="u1", role="user", content="我是做图神经网络的，回答请用中文")]
    turn = NS(conversation_id="c1", user_message_id="u1")
    r = KernelTurnRuntime.__new__(KernelTurnRuntime)
    r.kernel_active = True
    r.repository = NS(get_turn=lambda tid: turn)
    r._db_messages = lambda cid: msgs
    events = []

    async def emit(ev):
        events.append(ev)

    r.hooks = NS(emit=emit)
    r._events = events
    return r, svc, turn


def test_snapshot_injected_after_instructions_and_frozen(rt, monkeypatch):
    r, svc, turn = rt
    svc.remember("用户偏好中文回答", kind="preference")
    first = r._model_messages(turn)
    assert first[0]["content"] == "instructions" and first[1]["content"].startswith(ms.SNAPSHOT_PREFIX)
    svc.remember("另一条新记忆：用户在 Windows 上")
    assert r._model_messages(turn) == first
    monkeypatch.setenv("MO_KERNEL_MEMORY", "0")
    assert len(r._model_messages(turn)) == 2


async def test_extraction_after_turn(rt, monkeypatch):
    r, svc, turn = rt

    async def summarize(messages):
        return json.dumps({"memories": [{"content": "用户研究方向是图神经网络", "kind": "fact"}]}, ensure_ascii=False)

    r._summarize = summarize
    await r._maybe_extract_after_turn("t1")
    assert [m["content"] for m in svc.list()] == ["用户研究方向是图神经网络"]
    assert r._events[-1].type == "memory/extracted"
    monkeypatch.setenv("MO_KERNEL_MEMORY", "0")
    svc.delete(svc.list()[0]["id"])
    await r._maybe_extract_after_turn("t1")
    assert svc.list() == []


async def test_summarize_returns_raw_json_not_envelope_fallback(rt):
    """Regression (e2e 2026-10-29): the business client's envelope parser blanked the
    extractor's bare JSON as "unclassified", so no memory was ever extracted live."""
    from mo_api.agents.model_protocol import GatewayAgentModelClient
    from mo_api.models.model import ModelAssistantTurn

    r, svc, _ = rt
    body = json.dumps({"memories": [{"content": "用户只有 CPU", "kind": "fact"}]}, ensure_ascii=False)
    seen = {}

    class _Gateway:
        async def complete_recipe_with_tools(self, recipe_id, messages, *, tools, retry_ambiguous, tool_choice="auto"):
            seen.update(recipe=recipe_id, tools=tools, tool_choice=tool_choice, messages=messages)
            return ModelAssistantTurn(content=body)

    r.legacy_model = GatewayAgentModelClient(_Gateway())
    assert await r._summarize([{"role": "user", "content": "x"}]) == body
    assert seen["tools"] == [] and seen["tool_choice"] == "none"
    assert seen["messages"] == [{"role": "user", "content": "x"}]
    await r._maybe_extract_after_turn("t1")
    assert [m["content"] for m in svc.list()] == ["用户只有 CPU"]
