import asyncio
import json

import pytest
from pydantic import BaseModel

from mo_api.kernel.control import TurnControl
from mo_api.kernel.hooks import HookBus
from mo_api.kernel.limits import Limits
from mo_api.kernel.loop import AgentLoop
from mo_api.kernel.messages import Message, ProviderReply, ToolCall, Usage
from mo_api.kernel.provider import ScriptedProvider
from mo_api.kernel.session.model import AgentSession
from mo_api.kernel.session.store import SessionStore
from mo_api.kernel.subagents import SubagentManager, SubagentSpec, task_tool, ui_events
from mo_api.kernel.subagents.users import extract_paper_metrics, repo_research
from mo_api.kernel.subscribers import SessionLogger
from mo_api.kernel.tools.registry import ToolSet
from mo_api.kernel.tools.schema import ToolError, ToolSpec


class A(BaseModel):
    x: str = ""


async def _noop(ctx, a):
    return "ok"


READ = ToolSpec("look", "read", A, _noop, "read")
WRITE = ToolSpec("put", "write", A, _noop, "write")


def _parent(*specs):
    return AgentSession(system_prompt="parent", toolset=ToolSet.of(specs), workspace=None)


def _mgr(provider, parent=None, **kw):
    bus = HookBus()
    events = []
    bus.on("*", events.append)
    return SubagentManager(parent or _parent(), provider, hooks=bus, **kw), events


class Echo:
    """Provider that answers each child with the last user message it was given."""

    def __init__(self, delay=0.0):
        self.delay = delay
        self.requests = []
        self.live = 0
        self.peak = 0

    async def complete(self, messages, tools, *, tool_choice="auto", model=None, thinking=False):
        self.requests.append(messages)
        self.live += 1
        self.peak = max(self.peak, self.live)
        await asyncio.sleep(self.delay)
        self.live -= 1
        last = [m for m in messages if m["role"] == "user"][-1]["content"]
        return ProviderReply(f"done:{last}", usage=Usage(100, 10, 50, 50))


async def test_spawn_has_own_context_and_reports_result():
    parent = _parent(READ)
    parent.messages.append(Message("user", "secret parent history"))
    provider = Echo()
    mgr, events = _mgr(provider, parent)
    res = await mgr.spawn(SubagentSpec("t", "child task", tools=(READ,)))
    assert res.stop == "final" and res.text == "done:child task" and res.steps == 1
    sent = json.dumps(provider.requests[0])
    assert "secret parent history" not in sent and "parent" not in provider.requests[0][0]["content"]
    assert res.cost_usd > 0
    kinds = [e["kind"] for e in ui_events(events)]
    assert kinds == ["start", "progress", "end"]
    start = next(e for e in events if e.type == "session/start")
    assert start.session_id == res.child_id and start.payload["parent_id"] == parent.id
    assert start.payload["depth"] == 1


async def test_fork_copies_parent_history_without_dangling_calls():
    parent = _parent(READ)
    parent.messages += [Message("user", "earlier"), Message("assistant", "a1"),
                        Message("assistant", None, (ToolCall("c9", "look", {}),))]
    provider = Echo()
    mgr, _ = _mgr(provider, parent)
    await mgr.spawn(SubagentSpec("f", "continue", tools=(READ,), mode="fork"))
    roles = [m["role"] for m in provider.requests[0]]
    assert roles == ["system", "user", "assistant", "user"]
    assert len(parent.messages) == 3  # parent untouched


async def test_read_only_enforced_unless_writable():
    mgr, _ = _mgr(Echo())
    with pytest.raises(ToolError) as err:
        mgr.spawn(SubagentSpec("w", "p", tools=(READ, WRITE)))
    assert err.value.code == "SUBAGENT_READ_ONLY"
    res = await mgr.spawn(SubagentSpec("w", "p", tools=(READ, WRITE), writable=True))
    assert res.stop == "final"


async def test_depth_limit_and_task_tool_not_inherited():
    mgr, _ = _mgr(Echo(), depth=1)
    with pytest.raises(ToolError):
        mgr.spawn(SubagentSpec("d", "p"))
    mgr2, events = _mgr(Echo())
    await mgr2.spawn(SubagentSpec("d", "p", tools=(READ, task_tool())))
    start = next(e for e in events if e.type == "subagent/start")
    assert start.payload["tools"] == ["look"]


async def test_at_most_three_concurrent():
    provider = Echo(delay=0.05)
    mgr, _ = _mgr(provider)
    results = await mgr.run_all(SubagentSpec(f"c{i}", f"p{i}") for i in range(7))
    assert len(results) == 7 and all(r.stop == "final" for r in results)
    assert provider.peak == 3 and mgr.peak_running == 3


async def test_child_budget_exhaustion_does_not_stop_parent():
    looping = ScriptedProvider([ProviderReply(None, (ToolCall(f"c{i}", "look", {}),), usage=Usage(10, 1))
                                for i in range(20)])
    mgr, _ = _mgr(looping)
    res = await mgr.spawn(SubagentSpec("b", "p", tools=(READ,), limits=Limits(max_steps=3)))
    assert res.stop in ("limit:max_steps", "final") and res.steps <= 3
    # parent keeps working after the child ran out
    parent_loop = AgentLoop(ScriptedProvider([ProviderReply("parent ok")]), mgr.parent)
    assert (await parent_loop.run("go")).text == "parent ok"


async def test_parent_cancel_propagates_to_children():
    control = TurnControl()
    mgr, events = _mgr(Echo(delay=5), parent_control=control)
    handles = [mgr.spawn(SubagentSpec(f"x{i}", "p")) for i in range(2)]
    await asyncio.sleep(0.05)
    control.token.cancel("user")
    results = await asyncio.wait_for(asyncio.gather(*handles), 2)
    assert [r.stop for r in results] == ["cancelled", "cancelled"]
    assert [e["stop"] for e in ui_events(events) if e["kind"] == "end"] == ["cancelled", "cancelled"]


async def test_single_child_cancel():
    mgr, _ = _mgr(Echo(delay=5))
    a = mgr.spawn(SubagentSpec("a", "p"))
    await asyncio.sleep(0.02)
    a.cancel()
    assert (await asyncio.wait_for(a, 2)).stop == "cancelled"


async def test_child_crash_is_contained():
    class Boom:
        async def complete(self, *a, **k):
            raise RuntimeError("provider down")
    mgr, _ = _mgr(Boom())
    res = await mgr.spawn(SubagentSpec("e", "p"))
    assert res.stop == "error"


async def test_jsonl_nesting(tmp_path):
    store = SessionStore(tmp_path, fsync=False)
    parent = _parent(READ)
    mgr, _ = _mgr(Echo(), parent)
    mgr.hooks.on("*", SessionLogger(store))
    res = await mgr.spawn(SubagentSpec("n", "p"))
    child = list(store.read(res.child_id))
    assert child[0]["type"] == "session/start" and child[0]["payload"]["parent_id"] == parent.id
    assert any(e["type"] == "assistant/message" for e in child)
    parent_log = [e["type"] for e in store.read(parent.id)]
    assert parent_log[0] == "subagent/start" and parent_log[-1] == "subagent/end"
    assert "assistant/message" not in parent_log
    assert [e["kind"] for e in ui_events(store.read(parent.id))] == ["start", "progress", "end"]


async def test_task_tool_runs_from_parent_loop_concurrently():
    provider = Echo(delay=0.02)
    parent = _parent()
    tool = task_tool(tools=(READ,))
    parent = AgentSession(system_prompt="parent", toolset=ToolSet.of([tool]))
    mgr, events = _mgr(provider, parent)
    parent.services["subagents"] = mgr
    calls = tuple(ToolCall(f"t{i}", "agent.task", {"label": f"l{i}", "prompt": f"q{i}"}) for i in range(4))
    parent_provider = ScriptedProvider([ProviderReply(None, calls), ProviderReply("merged")])

    class Router:
        async def complete(self, messages, tools, **kw):
            if messages[0]["content"] == "parent":
                return await parent_provider.complete(messages, tools, **kw)
            return await provider.complete(messages, tools, **kw)
    mgr.provider = Router()
    result = await AgentLoop(Router(), parent, hooks=mgr.hooks).run("research")
    assert result.text == "merged"
    tool_msgs = [m for m in parent.messages if m.role == "tool"]
    assert len(tool_msgs) == 4 and "done:q0" in tool_msgs[0].content
    assert provider.peak == 3


async def test_repo_research_user(tmp_path):
    (tmp_path / "a.py").write_text("def f():\n    return 1\n")
    parent = AgentSession(system_prompt="parent", toolset=ToolSet.of([]), workspace=str(tmp_path))
    script = {}

    class P:
        async def complete(self, messages, tools, **kw):
            names = sorted(t["function"]["name"] for t in tools)
            assert names == ["glob", "grep", "read"]
            if not any(m["role"] == "tool" for m in messages):
                return ProviderReply(None, (ToolCall("r1", "read", {"path": "a.py"}),))
            script["tool_out"] = [m for m in messages if m["role"] == "tool"][0]["content"]
            return ProviderReply("f returns 1 (a.py:2)")
    mgr, _ = _mgr(P(), parent)
    out = await repo_research(mgr, ["what does f return?"])
    assert out["what does f return?"]["text"] == "f returns 1 (a.py:2)"
    assert "return 1" in script["tool_out"]


async def test_paper_metric_extraction_user():
    papers = {"p1": "We reach 92.1% accuracy on GLUE with 110M params.", "p2": "no numbers here"}

    class P:
        async def complete(self, messages, tools, **kw):
            assert [t["function"]["name"] for t in tools] == ["paper.read"]
            if not any(m["role"] == "tool" for m in messages):
                return ProviderReply(None, (ToolCall("r", "paper.read", {}),))
            text = [m for m in messages if m["role"] == "tool"][0]["content"]
            if "92.1%" in text:
                return ProviderReply('```json\n{"accuracy": "92.1% (GLUE)", "params": "110M"}\n```')
            return ProviderReply("I could not find them.")
    mgr, _ = _mgr(P())
    out = await extract_paper_metrics(mgr, papers, ["accuracy", "params", "latency"])
    assert out["p1"]["metrics"] == {"accuracy": "92.1% (GLUE)", "params": "110M", "latency": None}
    assert out["p1"]["parsed"] and not out["p2"]["parsed"]
    assert out["p2"]["metrics"] == {"accuracy": None, "params": None, "latency": None}


async def test_paper_metrics_use_paperqa_search_and_flag_unverified(tmp_path):
    from mo_api.adapters.paper_research.base import PaperAnswer, PaperContext
    from mo_api.adapters.paper_research.paperqa_adapter import PaperDoc

    pdf = PaperDoc(path=str(tmp_path / "x.pdf"), docname="x", citation="x.pdf")
    asked = []

    class FakeQA:
        async def query_papers(self, doc_paths, question, *, task_id, papers=None):
            asked.append((doc_paths, question, papers[0].docname))
            return PaperAnswer(answer="Top-1 is 81.3%.", contexts=[PaperContext(
                text="Our model reaches 81.3% top-1 on ImageNet.", source_name="x", locator="x · 第 4 页",
                quote="reaches 81.3% top-1")])

    class P:
        async def complete(self, messages, tools, **kw):
            assert [t["function"]["name"] for t in tools] == ["paper.search"]
            if not any(m["role"] == "tool" for m in messages):
                return ProviderReply(None, (ToolCall("s", "paper.search", {"question": "top-1?"}),))
            out = [m for m in messages if m["role"] == "tool"][0]["content"]
            assert "第 4 页" in out and "81.3%" in out
            return ProviderReply('{"top1": "81.3%", "params": "25M"}')
    mgr, _ = _mgr(P())
    out = await extract_paper_metrics(mgr, {"x": pdf}, ["top1", "params"], retrieval=FakeQA())
    assert asked == [([pdf.path], "top-1?", "x")]
    assert out["x"]["metrics"] == {"top1": "81.3%", "params": "25M"}
    assert out["x"]["unverified"] == ["params"]


async def test_ui_events_carry_task_step_stream_and_summary():
    from mo_api.kernel.subagents.manager import ui_events

    provider = ScriptedProvider([ProviderReply(None, (ToolCall("c1", "look", {"x": "needle"}),), usage=Usage(10, 1)),
                                 ProviderReply("found it", usage=Usage(12, 2))])
    mgr, events = _mgr(provider)
    res = await mgr.spawn(SubagentSpec("scan", "find the needle", tools=(READ,)))
    assert res.stop == "final"
    ui = ui_events(events)
    start = next(e for e in ui if e["kind"] == "start")
    tool = next(e for e in ui if e["kind"] == "tool")
    end = next(e for e in ui if e["kind"] == "end")
    assert start["prompt"] == "find the needle"
    assert tool["tool"] == "look" and "needle" in tool["brief"]
    assert end["summary"] == "found it"
