"""Characterization of AgentTurnRuntime special-cases, run on BOTH paths (kernel off/on).

Written before the phase-4 migration: whatever the kernel path does, these behaviours of the
legacy runtime must hold byte-for-byte."""

from __future__ import annotations

import hashlib
from collections import deque
from types import SimpleNamespace

import pytest
from sqlmodel import Session

from mo_api.agents import runtime as rt
from mo_api.agents.model_protocol import UNCLASSIFIED_REPLY_TEXT, AgentModelTurn
from mo_api.agents.skills.catalog import build_skill_catalog
from mo_api.agents.tools.registry import AgentToolRegistry
from mo_api.models.agent import TurnStatus
from mo_api.storage.agent_repository import AgentRepository

GOLDEN = {
    "_GUIDED_ANSWER_NUDGE": rt._GUIDED_ANSWER_NUDGE,
    "_FORMAT_REPAIR_NOTE": rt._FORMAT_REPAIR_NOTE,
    "_CITE_NUDGE": rt._CITE_NUDGE,
}
GOLDEN_SHA = {'_GUIDED_ANSWER_NUDGE': '77b71938f8a8636e', '_FORMAT_REPAIR_NOTE': '47231cba98f8b36a',
              '_CITE_NUDGE': '4524c39cd9295370'}


@pytest.fixture(params=["off", "on"])
def kernel_mode(request, monkeypatch, tmp_path):
    monkeypatch.setenv("MO_AGENT_KERNEL", request.param)
    monkeypatch.setenv("MO_KERNEL_SESSION_DIR", str(tmp_path / "sessions"))
    return request.param


def test_runtime_notes_are_frozen():
    # sha snapshot taken on master e3b63ca before migration
    assert GOLDEN_SHA == {k: hashlib.sha256(v.encode()).hexdigest()[:16] for k, v in GOLDEN.items()}
    assert "learning.record_answer" in rt._GUIDED_ANSWER_NUDGE
    assert "{content, response_kind, claims}" in rt._FORMAT_REPAIR_NOTE
    assert "[S#.#]" in rt._CITE_NUDGE and "「推断」" in rt._CITE_NUDGE


def _m(role, content, i):
    return SimpleNamespace(role=role, content=content, id=f"m{i}")


def test_history_window_start_cases():
    assert rt.history_window_start([], None) == 0
    small = [_m("user", "hi", 0), _m("assistant", "yo", 1)]
    assert rt.history_window_start(small, "m0") == 0
    big = []
    for i in range(40):
        big.append(_m("user" if i % 2 == 0 else "tool", "x" * 6000, i))
    cut = rt.history_window_start(big, big[-2].id)
    assert cut > 0 and big[cut].role == "user" and cut <= 38
    # append-only stability: one more small message does not move the cut
    big2 = big + [_m("assistant", "ok", 99)]
    assert rt.history_window_start(big2, big[-2].id) == cut


def test_mark_pending_sentences_cases():
    text = "方法 A 提升了 3 个点。方法 B 没有效果。"
    out = rt.mark_pending_sentences(text, ["方法 A 提升了 3 个点"])
    assert out.startswith("方法 A 提升了 3 个点" + rt.PENDING_MARK + "。")
    assert "方法 B 没有效果。" in out
    unmatched = rt.mark_pending_sentences("完全无关的句子。", ["量子引力在室温下成立"])
    assert "待核实" in unmatched and "量子引力在室温下成立" in unmatched
    assert rt.mark_pending_sentences(text, []) == text


class _Model:
    def __init__(self, turns):
        self.turns = deque(turns)
        self.messages = []

    async def select_skill(self, messages, skills):
        return "task-workflow", "1"

    async def complete(self, messages, tools, *, need_reasoning, long_context, tool_choice="auto"):
        self.messages.append(messages)
        return self.turns.popleft()


@pytest.mark.asyncio
async def test_format_repair_retries_once_on_both_paths(engine, kernel_mode):
    model = _Model([AgentModelTurn(content=UNCLASSIFIED_REPLY_TEXT, response_kind="unstructured"),
                    AgentModelTurn(content="好的，已处理。", response_kind="action_receipt")])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conv = repo.create_conversation()
        acc = repo.accept_user_message(conv.id, content="Show task task-1", idempotency_key="k1")
        runtime = rt.AgentTurnRuntime(repository=repo, skills=build_skill_catalog(),
                                      registry=AgentToolRegistry(), model=model,
                                      evidence_loader=lambda task_id: {})
        assert (type(runtime).__name__ == "KernelTurnRuntime") is (kernel_mode == "on")
        outcome = await runtime.run(acc.turn.id)
        msgs, _ = repo.page_messages(conv.id, limit=20)
    assert outcome.status == TurnStatus.COMPLETED
    assert len(model.messages) == 2
    assert any(rt._FORMAT_REPAIR_NOTE in str(m.get("content")) for m in model.messages[1])
    assert not any(rt._FORMAT_REPAIR_NOTE in str(m.get("content")) for m in model.messages[0])
    assert msgs[-1].content == "好的，已处理。"
