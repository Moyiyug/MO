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
    svc.save_settings(confirm_user_scope=False)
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
    svc.save_settings(confirm_user_scope=False)
    await r._maybe_extract_after_turn("t1")
    assert [m["content"] for m in svc.list()] == ["用户只有 CPU"]


def test_mid_conversation_delta_is_frozen_on_its_turn(rt, monkeypatch):
    """New memories surface as a block frozen before the *current* turn's user message; the
    head snapshot and earlier turns are never rewritten (prefix cache)."""
    r, svc, turn = rt
    base = KernelTurnRuntime.__mro__[1]

    def fake_state(self, t, db, turns):
        self._frozen.setdefault(t.id, {"blocks": ["ctx"], "notes": []})
        return {**self._frozen[t.id], "_stable": None}

    monkeypatch.setattr(base, "_turn_model_state", fake_state)
    saved = {}
    r.repository = NS(get_turn=lambda tid: turn,
                      update_turn_continuation=lambda tid, c: saved.__setitem__(tid, c["model_context"]))
    r._frozen = {}
    svc.remember("用户偏好中文回答", kind="preference")
    t1 = NS(id="t1", conversation_id="c1", user_message_id="u1", continuation={})
    s1 = r._turn_model_state(t1, [], [t1])
    assert s1["blocks"] == ["ctx"] and s1["mem_delta"] == ""  # first turn: snapshot covers all
    svc.remember("用户研究图神经网络 GNN")
    t1.continuation = {"model_context": saved["t1"]}
    t2 = NS(id="t2", conversation_id="c1", user_message_id="u2", continuation={})
    s2 = r._turn_model_state(t2, [], [t1, t2])
    assert s2["blocks"][-1].startswith(mc.DELTA_PREFIX) and "GNN" in s2["blocks"][-1]
    assert r._turn_model_state(t2, [], [t1, t2]) == s2  # frozen within the turn
    assert saved["t2"]["mem_delta"] == s2["blocks"][-1]
    t2.continuation = {"model_context": saved["t2"]}
    t3 = NS(id="t3", conversation_id="c1", user_message_id="u3", continuation={})
    assert r._turn_model_state(t3, [], [t1, t2, t3])["blocks"] == ["ctx"]  # not repeated
    # snapshot head unchanged
    assert "GNN" not in (mc._dir() / "c1.txt").read_text("utf-8")


async def test_compact_now_uses_forced_compactor(rt, monkeypatch, tmp_path):
    from mo_api.kernel.hooks import HookBus
    from mo_api.kernel.session.store import SessionStore
    from mo_api.kernel.subscribers import SessionLogger
    from mo_api.kernel.context.history import HistoryCompactor

    r, svc, turn = rt
    msgs = [NS(id=f"{k}{i}", role=role, content="内容" * 20) for i in range(3)
            for k, role in (("u", "user"), ("a", "assistant"))]
    r._db_messages = lambda cid: msgs
    bus, store = HookBus(), SessionStore(tmp_path / "log", fsync=False)
    bus.on("*", SessionLogger(store))
    r._hc = HistoryCompactor(bus, store)
    flushed = []

    async def summarize(m):
        if "JSON" in m[-1]["content"]:
            flushed.append(1)
            return '{"memories":[]}'
        return "目标：测试"

    r._summarize = summarize
    out = await r.compact_now("c1")
    assert out["ok"] and out["compaction"]["manual"] and out["compaction"]["cut_message_id"] == "u2"
    assert flushed  # memory flush ran before the span was summarized away
    r._db_messages = lambda cid: msgs[:2]
    r._hc = HistoryCompactor(bus, SessionStore(tmp_path / "log2", fsync=False))
    assert (await r.compact_now("c1"))["ok"] is False
