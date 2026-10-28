import json

from mo_api.kernel.context.compaction import SUMMARY_PREFIX, CompactionPolicy, Compactor
from mo_api.kernel.hooks import HookBus
from mo_api.kernel.loop import AgentLoop
from mo_api.kernel.messages import Message, ProviderReply, ToolCall
from mo_api.kernel.provider import ScriptedProvider
from mo_api.kernel.session.model import AgentSession
from mo_api.kernel.session.replay import replay
from mo_api.kernel.session.store import SessionStore
from mo_api.kernel.subscribers import SessionLogger
from mo_api.kernel.tools.registry import ToolSet

SMALL = CompactionPolicy(context_window=4000, reserved_output=500, headroom_tokens=0,
                         threshold_ratio=0.5, retain_ratio=0.1)


def _session(n=30, size=200):
    s = AgentSession(system_prompt="SYSTEM-PROMPT", toolset=ToolSet.of([]))
    for i in range(n):
        s.messages.append(Message("user", f"q{i} " + "x" * size))
        s.messages.append(Message("assistant", None, (ToolCall(f"c{i}", "t", {}),)))
        s.messages.append(Message("tool", "r" * size, tool_call_id=f"c{i}"))
        s.messages.append(Message("assistant", f"a{i}"))
    return s


def _bus():
    bus, ev = HookBus(), []
    bus.on("*", lambda e: ev.append(e))
    return bus, ev


async def test_below_threshold_is_noop():
    s = _session(1, 10)
    assert not await Compactor(ScriptedProvider([]), SMALL).maybe_compact(s, HookBus())
    assert len(s.messages) == 4


async def test_summary_keeps_head_and_tail_and_pairs():
    s = _session()
    tail_before = [m.to_json() for m in s.messages[-6:]]
    head_before = s.request_messages()[0]
    provider = ScriptedProvider([ProviderReply("目标：测试。")])
    bus, ev = _bus()
    assert await Compactor(provider, SMALL).maybe_compact(s, bus)
    assert s.request_messages()[0] == head_before
    assert s.messages[0].role == "user" and s.messages[0].content.startswith(SUMMARY_PREFIX)
    assert [m.to_json() for m in s.messages[-6:]] == tail_before
    assert s.messages[1].role != "tool"
    assert [e.type for e in ev] == ["compaction/start", "compaction/summary", "compaction/end"]
    assert provider.requests[0]["tool_choice"] == "none"


async def test_prune_first_then_no_summary_when_enough():
    s = AgentSession(system_prompt="S", toolset=ToolSet.of([]))
    s.messages += [Message("user", "go"), Message("assistant", None, (ToolCall("c", "t", {}),)),
                   Message("tool", "z" * 20000, tool_call_id="c")]
    s.messages += [Message("user", "k" * 300), Message("assistant", "ok")]
    pol = CompactionPolicy(context_window=8000, reserved_output=500, headroom_tokens=0,
                           threshold_ratio=0.5, retain_ratio=0.05)
    provider = ScriptedProvider([])
    assert await Compactor(provider, pol).maybe_compact(s, HookBus())
    assert provider.requests == [] and "pruned during compaction" in s.messages[2].content


async def test_failed_or_non_shrinking_summary_leaves_history():
    s = _session()
    before = [m.to_json() for m in s.messages]

    class Boom:
        async def complete(self, *a, **k):
            raise RuntimeError("down")

    bus, ev = _bus()
    assert not await Compactor(Boom(), SMALL).maybe_compact(s, bus)
    assert [m.to_json() for m in s.messages] == before
    assert ev[-1].payload["error"].startswith("RuntimeError")
    assert not await Compactor(ScriptedProvider([ProviderReply("y" * 99999)] * 2), SMALL).maybe_compact(s, HookBus())
    assert [m.to_json() for m in s.messages] == before


async def test_loop_compacts_and_replay_matches(tmp_path):
    s = _session()
    store = SessionStore(tmp_path)
    bus = HookBus()
    bus.on("*", SessionLogger(store))
    for m in list(s.messages):
        store.append(s.id, {"user": "user/message", "assistant": "assistant/message", "tool": "tool/after"}[m.role],
                     {"message": m.to_json()}, 0.0)
    provider = ScriptedProvider([ProviderReply("摘要"), ProviderReply("final")])
    loop = AgentLoop(provider, s, hooks=bus, compactor=Compactor(provider, SMALL))
    result = await loop.run("next")
    assert result.text == "final"
    assert provider.requests[1]["messages"][1]["content"].startswith(SUMMARY_PREFIX)
    rebuilt = replay(store.read(s.id))
    assert [m.to_json() for m in rebuilt] == [m.to_json() for m in s.messages]


def test_replay_closes_interrupted_calls():
    events = [{"type": "user/message", "payload": {"message": Message("user", "hi").to_json()}},
              {"type": "assistant/message", "payload": {"message": Message(
                  "assistant", None, (ToolCall("a", "t", {}), ToolCall("b", "t", {}))).to_json()}},
              {"type": "tool/after", "payload": {"message": Message("tool", "ok", tool_call_id="a").to_json()}}]
    out = replay(events)
    assert out[-1].tool_call_id == "b" and "TOOL_INTERRUPTED" in out[-1].content
