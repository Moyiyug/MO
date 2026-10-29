import asyncio

import pytest
from pydantic import BaseModel

from mo_api.kernel.control import TurnControl
from mo_api.kernel.hooks import HookBus
from mo_api.kernel.limits import Limits
from mo_api.kernel.loop import AgentLoop, FINISH_NOTE
from mo_api.kernel.messages import ProviderReply, ToolCall, Usage
from mo_api.kernel.provider import ScriptedProvider
from mo_api.kernel.session.model import AgentSession
from mo_api.kernel.tools.registry import ToolSet
from mo_api.kernel.tools.schema import ToolSpec


class EchoArgs(BaseModel):
    text: str


class SleepArgs(BaseModel):
    seconds: float = 5


def _echo(order: list | None = None, effect="read"):
    async def handler(ctx, args):
        if order is not None:
            order.append(args.text)
        return {"echo": args.text}
    return ToolSpec("echo" if effect == "read" else "w_echo", "echo", EchoArgs, handler, effect=effect)


async def _sleep(ctx, args):
    await asyncio.sleep(args.seconds)
    return "slept"


def _session(*specs):
    return AgentSession(system_prompt="sys", toolset=ToolSet.of(specs))


def call(name, cid="c1", **arguments):
    return ToolCall(cid, name, arguments)


async def test_final_answer_without_tools():
    provider = ScriptedProvider([ProviderReply("done", usage=Usage(10, 2, 8, 2))])
    loop = AgentLoop(provider, _session(_echo()))
    result = await loop.run("hi")
    assert result.stop == "final" and result.text == "done" and result.steps == 1
    assert result.usage.cache_hit_tokens == 8
    assert provider.requests[0]["messages"][0] == {"role": "system", "content": "sys"}


async def test_tool_round_trip_and_stable_prefix():
    provider = ScriptedProvider([
        ProviderReply(None, (call("echo", text="a"),)),
        ProviderReply("ok"),
    ])
    session = _session(_echo())
    result = await AgentLoop(provider, session).run("go")
    assert result.text == "ok"
    first, second = provider.requests
    assert first["tools"] == second["tools"]
    # append-only: the second request starts with the full first request
    assert second["messages"][: len(first["messages"])] == first["messages"]
    assert '"echo": "a"' in second["messages"][-1]["content"]


async def test_unknown_tool_and_bad_args_are_errors_not_crashes():
    provider = ScriptedProvider([
        ProviderReply(None, (call("nope", "x1"), call("echo", "x2", wrong=1))),
        ProviderReply("fine"),
    ])
    session = _session(_echo())
    await AgentLoop(provider, session).run("go")
    tool_msgs = [m.content for m in session.messages if m.role == "tool"]
    assert "TOOL_NOT_FOUND" in tool_msgs[0] and "INVALID_TOOL_ARGUMENTS" in tool_msgs[1]


async def test_results_keep_call_order_with_parallel_reads():
    order: list[str] = []
    provider = ScriptedProvider([
        ProviderReply(None, (call("echo", "a", text="1"), call("echo", "b", text="2"))),
        ProviderReply("ok"),
    ])
    session = _session(_echo(order))
    await AgentLoop(provider, session).run("go")
    ids = [m.tool_call_id for m in session.messages if m.role == "tool"]
    assert ids == ["a", "b"]


async def test_cancel_during_tool_closes_open_calls():
    started = asyncio.Event()

    async def _block(ctx, args):
        started.set()
        await asyncio.Event().wait()  # never finishes on its own

    spec = ToolSpec("sleep", "sleep", SleepArgs, _block, effect="exec")
    provider = ScriptedProvider([ProviderReply(None, (call("sleep", "s1", seconds=5),))])
    session = _session(spec)
    control = TurnControl()
    loop = AgentLoop(provider, session, control=control)
    task = asyncio.create_task(loop.run("go"))
    await asyncio.wait_for(started.wait(), 5)  # deterministic: cancel only once the tool runs
    assert not control.idle
    control.token.cancel("user")
    result = await asyncio.wait_for(task, 2)
    assert result.stop == "cancelled"
    assert session.open_tool_calls() == []
    assert "TOOL_CANCELLED" in session.messages[-1].content
    assert await control.wait_idle(0.1)


async def test_interjection_lands_at_step_boundary():
    control = TurnControl()

    def first(messages):
        control.interject("also check B")
        return ProviderReply(None, (call("echo", text="a"),))

    provider = ScriptedProvider([first, ProviderReply("ok")])
    session = _session(_echo())
    await AgentLoop(provider, session, control=control).run("go")
    roles = [(m.role, m.content) for m in session.messages]
    assert roles[3] == ("user", "also check B")  # after assistant + tool result
    assert provider.requests[1]["messages"][-1]["content"] == "also check B"


async def test_step_limit_forces_answer_with_tools_off():
    provider = ScriptedProvider([
        ProviderReply(None, (call("echo", "1", text="a"),)),
        ProviderReply("final words", (call("echo", "2", text="b"),)),
    ])
    session = _session(_echo())
    result = await AgentLoop(provider, session, limits=Limits(max_steps=2)).run("go")
    assert result.stop == "final" and result.text == "final words"
    last = provider.requests[1]
    assert last["tool_choice"] == "none"
    assert last["messages"][-1]["content"] == FINISH_NOTE
    assert last["tools"] == provider.requests[0]["tools"]


async def test_hook_veto_and_listener_errors():
    hooks = HookBus()
    hooks.on("tool/before", lambda e: "blocked by policy")
    hooks.on("tool/after", lambda e: 1 / 0)
    provider = ScriptedProvider([ProviderReply(None, (call("echo", text="a"),)), ProviderReply("ok")])
    session = _session(_echo())
    result = await AgentLoop(provider, session, hooks=hooks).run("go")
    assert result.text == "ok"
    assert "TOOL_REFUSED" in session.messages[2].content
    assert hooks.errors == 1


async def test_spill_writes_file(tmp_path):
    async def big(ctx, args):
        return "\n".join(f"line {i}" for i in range(5000))
    spec = ToolSpec("big", "big", EchoArgs, big, spill_chars=1000)
    session = _session(spec)
    session.artifact_dir = tmp_path
    provider = ScriptedProvider([ProviderReply(None, (call("big", "b1", text="x"),)), ProviderReply("ok")])
    await AgentLoop(provider, session).run("go")
    content = session.messages[2].content
    assert len(content) < 3000 and "b1.txt" in content
    assert (tmp_path / "b1.txt").read_text().count("\n") == 4999


async def test_identical_failing_call_is_refused_after_three_same_errors():
    import json

    from mo_api.kernel.tools.schema import ToolError

    ran = []

    async def failing(ctx, args):
        ran.append(args.text)
        raise ToolError("BOOM", f"uv venv failed after {len(ran)}.{len(ran)}s: access is denied")

    spec = ToolSpec("x", "x", EchoArgs, failing, effect="exec")
    provider = ScriptedProvider([ProviderReply(None, (call("x", f"c{i}", text="same"),)) for i in range(5)]
                                + [ProviderReply("gave up")])
    session = _session(spec)
    result = await AgentLoop(provider, session).run("go")
    assert result.stop == "final" and len(ran) == 3  # 4th and 5th refused without running
    tool_msgs = [json.loads(m.content) for m in session.messages if m.role == "tool"]
    assert [t["error"]["code"] for t in tool_msgs] == ["BOOM"] * 3 + ["REPEATED_FAILING_CALL"] * 2
    assert "access is denied" in tool_msgs[-1]["error"]["message"]


async def test_changed_error_or_success_resets_repeat_counter():
    from mo_api.kernel.tools.schema import ToolError

    errs = iter(["a", "a", "b", "b", None, "a", "a"])
    ran = []

    async def flaky(ctx, args):
        ran.append(1)
        e = next(errs)
        if e:
            raise ToolError("E", e)
        return {"ok": True}

    spec = ToolSpec("x", "x", EchoArgs, flaky, effect="exec")
    provider = ScriptedProvider([ProviderReply(None, (call("x", f"c{i}", text="s"),)) for i in range(7)]
                                + [ProviderReply("done")])
    await AgentLoop(provider, _session(spec)).run("go")
    assert len(ran) == 7


async def test_infra_exception_is_described_and_stops_command_tools():
    import json

    ran = []

    async def crash(ctx, args):
        ran.append(1)
        raise NotImplementedError()

    spec = ToolSpec("x", "x", EchoArgs, crash, effect="exec")
    provider = ScriptedProvider([ProviderReply(None, (call("x", f"c{i}", text=str(i)),)) for i in range(4)]
                                + [ProviderReply("stop")])
    session = _session(spec)
    await AgentLoop(provider, session).run("go")
    msgs = [json.loads(m.content)["error"] for m in session.messages if m.role == "tool"]
    assert "NotImplementedError" in msgs[0]["message"] and "process not started" in msgs[0]["message"]
    assert "crash" in msgs[0]["message"] and msgs[0]["retryable"] is False
    assert len(ran) == 2 and [m["code"] for m in msgs[2:]] == ["INFRA_BROKEN", "INFRA_BROKEN"]


async def test_infra_broken_keeps_original_text_and_calls_skipped_hook():
    """Windows retest 2: INFRA_BROKEN quoted `repro-#fd#ac#` (masked key text) and the repro
    repeat guard never saw short-circuited calls."""
    import json

    from mo_api.kernel.tools.schema import ToolError

    async def boom(ctx, args):
        raise ToolError("SANDBOX_RUNNER_FAILED", r"mo-lowbox: cannot label D:\ws\repro-078fd0ac7354 low-integrity")

    seen = []

    def skipped(ctx, args, payload):
        seen.append((ctx.call_id, args.text, payload["error"]["code"]))
        return None

    from dataclasses import replace
    spec = replace(ToolSpec("x", "x", EchoArgs, boom, effect="exec"), skipped=skipped)
    provider = ScriptedProvider([ProviderReply(None, (call("x", f"c{i}", text=str(i)),)) for i in range(3)]
                                + [ProviderReply("stop")])
    session = _session(spec)
    await AgentLoop(provider, session).run("go")
    msgs = [json.loads(m.content)["error"] for m in session.messages if m.role == "tool"]
    assert msgs[2]["code"] == "INFRA_BROKEN"
    assert "repro-078fd0ac7354" in msgs[2]["message"] and "#" not in msgs[2]["message"]
    assert seen == [("c2", "2", "INFRA_BROKEN")]


async def test_consecutive_identical_successful_calls_get_soft_reminders():
    provider = ScriptedProvider([ProviderReply(None, (call("echo", f"r{i}", text="same"),)) for i in range(8)]
                                + [ProviderReply("done")])
    session = _session(_echo())
    result = await AgentLoop(provider, session).run("go")
    assert result.text == "done"
    tool_msgs = [m.content for m in session.messages if m.role == "tool"]
    flagged = [i + 1 for i, t in enumerate(tool_msgs) if "[reminder]" in t]
    assert flagged == [3, 5, 8]
    assert "consecutive_calls" not in tool_msgs[2] and "consecutive_calls: 5" in tool_msgs[4]


async def test_reminder_chain_resets_on_a_different_call():
    texts = ["a", "a", "b", "a", "a"]
    provider = ScriptedProvider([ProviderReply(None, (call("echo", f"r{i}", text=t),)) for i, t in enumerate(texts)]
                                + [ProviderReply("done")])
    session = _session(_echo())
    await AgentLoop(provider, session).run("go")
    assert not any("[reminder]" in m.content for m in session.messages if m.role == "tool")


def test_call_key_ignores_description():
    from mo_api.kernel.loop import _call_key
    from mo_api.kernel.tools.builtin.bash import BashArgs

    a = BashArgs(command="ls", description="List files")
    b = BashArgs(command="ls", description="Show the directory")
    assert _call_key("bash", a) == _call_key("bash", b)
    assert _call_key("bash", a) != _call_key("bash", BashArgs(command="ls -a"))
