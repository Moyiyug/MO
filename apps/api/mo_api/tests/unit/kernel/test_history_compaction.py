from types import SimpleNamespace as NS

import pytest

from mo_api.kernel.context.compaction import SUMMARY_PREFIX, CompactionPolicy
from mo_api.kernel.context.history import HistoryCompactor
from mo_api.kernel.hooks import HookBus
from mo_api.kernel.session.store import SessionStore
from mo_api.kernel.subscribers import SessionLogger

POLICY = CompactionPolicy(context_window=2_000, reserved_output=200, headroom_tokens=100,
                          threshold_ratio=0.5, retain_ratio=0.2)


def _conv(n_turns, size=200):
    msgs = []
    for i in range(n_turns):
        msgs += [NS(id=f"u{i}", role="user", content="问" * size),
                 NS(id=f"t{i}", role="tool", content="x" * 9000),
                 NS(id=f"a{i}", role="assistant", content="答" * size)]
    return msgs


def _hc(tmp_path):
    bus, store = HookBus(), SessionStore(tmp_path, fsync=False)
    bus.on("*", SessionLogger(store))
    return HistoryCompactor(bus, store, POLICY), store


async def test_below_threshold_does_nothing(tmp_path):
    hc, _ = _hc(tmp_path)
    called = []
    assert not await hc.maybe_compact("s1", _conv(1, 10), "u0", lambda m: called.append(m))
    assert called == [] and hc.projection("s1", _conv(1, 10), "u0") is None


async def test_compacts_on_user_boundary_and_prunes_tool_output(tmp_path):
    hc, store = _hc(tmp_path)
    msgs = _conv(6)
    seen = []

    async def summarize(span):
        seen.append(span)
        return "目标：A；已决定：B"

    assert await hc.maybe_compact("s1", msgs, "u5", summarize)
    types = [e["type"] for e in store.read("s1")]
    assert types == ["compaction/start", "compaction/summary", "compaction/end"]
    start, note = hc.projection("s1", msgs, "u5")
    assert msgs[start].role == "user" and 0 < start <= 15 and note == SUMMARY_PREFIX + "目标：A；已决定：B"
    tool_inputs = [m["content"] for m in seen[0] if m["content"].startswith("[tool]")]
    assert tool_inputs and all("pruned during compaction" in t for t in tool_inputs)
    assert seen[0][-1]["role"] == "user"  # instruction last


async def test_projection_is_stable_until_next_compaction(tmp_path):
    hc, _ = _hc(tmp_path)
    msgs = _conv(6)

    async def summarize(span):
        return "摘要"

    await hc.maybe_compact("s1", msgs, "u5", summarize)
    first = hc.projection("s1", msgs, "u5")
    msgs2 = msgs + [NS(id="u6", role="user", content="再问")]
    assert hc.projection("s1", msgs2, "u6") == first  # append-only: same cut, same note


async def test_rolling_summary_folds_previous(tmp_path):
    hc, _ = _hc(tmp_path)
    msgs = _conv(6)
    calls = []

    async def summarize(span):
        calls.append(span)
        return f"摘要{len(calls)}"

    await hc.maybe_compact("s1", msgs, "u5", summarize)
    more = msgs + _conv(8)[18:]
    for i, m in enumerate(more[18:]):
        m.id = f"n{i}"
    cur = [m.id for m in more if m.role == "user"][-1]
    assert await hc.maybe_compact("s1", more, cur, summarize)
    assert calls[1][0]["content"] == SUMMARY_PREFIX + "摘要1"
    assert hc.projection("s1", more, cur)[1].endswith("摘要2")


@pytest.mark.parametrize("reply", ["", "长" * 100_000], ids=["empty", "huge"])
async def test_bad_summary_fails_safe(tmp_path, reply):
    hc, store = _hc(tmp_path)
    msgs = _conv(6)

    async def summarize(span):
        return reply

    assert not await hc.maybe_compact("s1", msgs, "u5", summarize)
    end = [e for e in store.read("s1") if e["type"] == "compaction/end"][-1]["payload"]
    assert end["ok"] is False and hc.projection("s1", msgs, "u5") is None


async def test_summarizer_error_fails_safe(tmp_path):
    hc, _ = _hc(tmp_path)

    async def boom(span):
        raise RuntimeError("provider down")

    assert not await hc.maybe_compact("s1", _conv(6), "u5", boom)


def test_cut_never_after_current_user(tmp_path):
    hc, _ = _hc(tmp_path)
    msgs = _conv(6)
    cut = hc.select_cut(msgs, 0, "u1")
    assert cut == 0 or cut <= 3


async def test_kernel_runtime_uses_ledger_and_legacy_when_flag_off(monkeypatch, tmp_path):
    from mo_api.agents.runtime import AgentTurnRuntime

    monkeypatch.setenv("MO_AGENT_KERNEL", "on")
    rt = AgentTurnRuntime(repository=object(), skills=object(), registry=object(), model=object(),
                          evidence_loader=lambda t: {})
    hc, _ = _hc(tmp_path)
    rt._hc = hc
    rt.kernel_active = True
    msgs = _conv(6)

    async def summarize(span):
        return "摘要"

    await hc.maybe_compact("c1", msgs, "u5", summarize)
    turn = NS(conversation_id="c1", user_message_id="u5")
    start, note = rt._history_projection(msgs, turn)
    assert note.startswith(SUMMARY_PREFIX)
    monkeypatch.setenv("MO_KERNEL_COMPACTION", "off")
    start2, note2 = rt._history_projection(msgs, turn)
    assert not note2.startswith(SUMMARY_PREFIX)


async def test_memory_flush_runs_before_summary(tmp_path):
    from types import SimpleNamespace

    from mo_api.kernel.context.compaction import CompactionPolicy
    from mo_api.kernel.context.history import HistoryCompactor
    from mo_api.kernel.hooks import HookBus
    from mo_api.kernel.session.store import SessionStore

    order = []
    msgs = [SimpleNamespace(id=f"m{i}", role="user" if i % 2 == 0 else "assistant", content="内容" * 400)
            for i in range(12)]
    hc = HistoryCompactor(HookBus(), SessionStore(tmp_path),
                          CompactionPolicy(context_window=4000, reserved_output=500, headroom_tokens=100))

    async def flush(span):
        order.append(("flush", len(span)))

    async def summarize(messages):
        order.append(("summary", len(messages)))
        return "摘要"

    await hc.maybe_compact("s1", msgs, "m10", summarize, flush=flush)
    assert [o[0] for o in order] == ["flush", "summary"] and order[0][1] > 0


async def test_manual_force_compacts_below_threshold_and_keeps_last_turn(tmp_path):
    hc, store = _hc(tmp_path)
    msgs = [m for m in _conv(3, 10) if m.role != "tool"]

    async def summarize(span):
        return "目标：手动压缩"

    assert not await hc.maybe_compact("s1", msgs, None, summarize)
    assert await hc.maybe_compact("s1", msgs, None, summarize, force=True)
    start, _ = hc.projection("s1", msgs, None)
    assert msgs[start].id == "u2"
    h = hc.history("s1")
    assert len(h) == 1 and h[0]["manual"] and h[0]["summary"] == "目标：手动压缩" and h[0]["cut_message_id"] == "u2"
    # a single turn has nothing to compact
    assert not await hc.maybe_compact("s2", _conv(1, 10), None, summarize, force=True)
