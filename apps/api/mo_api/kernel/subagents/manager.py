"""In-process subagents (dsh subagent activation + fork-in-process ideas, reimplemented).

A parent session owns one :class:`SubagentManager`. Each child is a fresh ``AgentLoop``
over its own ``AgentSession`` (own history, own frozen tool set, own ``Limits``), shares
the parent's hook bus so its events land in its own JSONL file, and is linked to the
parent by ``parent_id`` in its ``session/start`` header plus ``subagent/*`` catalog events
on the parent. Children are read-only unless explicitly writable, at most ``max_concurrent``
run at once, depth is 1, and parent cancellation propagates to every live child.
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Iterable

from pydantic import BaseModel, Field

from ..control import TurnControl
from ..hooks import Event, HookBus
from ..limits import Limits, estimate_cost
from ..loop import AgentLoop
from ..messages import Message, Usage
from ..provider import Provider
from ..session.model import AgentSession
from ..tools.registry import ToolSet
from ..tools.schema import ToolContext, ToolError, ToolSpec

TASK_TOOL = "agent.task"
CHILD_SYSTEM = ("You are a focused sub-agent. Do only the delegated task with the tools you have, "
                "then reply with a concise final answer. You cannot ask the user questions.")


@dataclass
class SubagentSpec:
    label: str
    prompt: str
    tools: tuple[ToolSpec, ...] = ()
    mode: str = "spawn"  # spawn: fresh context | fork: copy of the parent's messages
    writable: bool = False
    limits: Limits = field(default_factory=lambda: Limits(max_steps=12, max_cost_usd=0.02))
    system_prompt: str = CHILD_SYSTEM
    output_keys: tuple[str, ...] = ()  # when set, the final answer must be a JSON object
    thinking: bool = False


@dataclass
class SubagentResult:
    child_id: str
    label: str
    text: str | None
    stop: str
    steps: int
    usage: Usage
    cost_usd: float
    structured: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"child_id": self.child_id, "label": self.label, "text": self.text, "stop": self.stop,
                "steps": self.steps, "cost_usd": round(self.cost_usd, 6), "structured": self.structured,
                "usage": {"prompt": self.usage.prompt_tokens, "completion": self.usage.completion_tokens,
                          "cache_hit": self.usage.cache_hit_tokens}}


class SubagentHandle:
    def __init__(self, child_id: str, label: str, task: asyncio.Task, control: TurnControl) -> None:
        self.child_id = child_id
        self.label = label
        self._task = task
        self.control = control

    @property
    def result(self) -> asyncio.Task:
        return self._task

    def cancel(self, reason: str = "parent") -> None:
        self.control.token.cancel(reason)

    def __await__(self):
        return self._task.__await__()


def _structured(text: str | None, keys: tuple[str, ...]) -> dict[str, Any] | None:
    if not keys or not text:
        return None
    body = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", body, re.S)
    if fence:
        body = fence.group(1)
    elif "{" in body:
        body = body[body.index("{"): body.rindex("}") + 1]
    try:
        data = json.loads(body)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    return {k: data.get(k) for k in keys}


class SubagentManager:
    def __init__(self, parent: AgentSession, provider: Provider, *, hooks: HookBus,
                 parent_control: TurnControl | None = None, max_concurrent: int = 3,
                 depth: int = 0, max_depth: int = 1) -> None:
        self.parent = parent
        self.provider = provider
        self.hooks = hooks
        self.parent_control = parent_control
        self.max_concurrent = max_concurrent
        self._slots = asyncio.Semaphore(max_concurrent)
        self.depth = depth
        self.max_depth = max_depth
        self.children: dict[str, SubagentHandle] = {}
        self.running = 0
        self.peak_running = 0

    async def _emit(self, type_: str, **payload: Any) -> None:
        await self.hooks.emit(Event(type_, payload, self.parent.id))

    def _toolset(self, spec: SubagentSpec) -> ToolSet:
        tools = [t for t in spec.tools if t.name != TASK_TOOL]  # depth 1: no nested delegation
        if not spec.writable:
            blocked = [t.name for t in tools if t.effect != "read"]
            if blocked:
                raise ToolError("SUBAGENT_READ_ONLY",
                                f"read-only subagent cannot use: {', '.join(sorted(blocked))}",
                                resolution="drop those tools or request a writable subagent")
        return ToolSet.of(tools)

    def spawn(self, spec: SubagentSpec) -> SubagentHandle:
        if self.depth + 1 > self.max_depth:
            raise ToolError("SUBAGENT_DEPTH", "subagents cannot start further subagents")
        if spec.mode not in ("spawn", "fork"):
            raise ToolError("SUBAGENT_MODE", f"unknown mode {spec.mode}")
        toolset = self._toolset(spec)
        child = AgentSession(system_prompt=spec.system_prompt, toolset=toolset,
                             profile=f"subagent:{spec.label}", model=self.parent.model,
                             workspace=self.parent.workspace, parent_id=self.parent.id)
        if spec.mode == "fork":  # in-process fork: snapshot, then both sides append independently
            child.messages = [m for m in self.parent.messages if m.role != "system"]
            _drop_dangling_calls(child.messages)
        child.services = {k: v for k, v in self.parent.services.items()
                          if k in ("sandbox_state", "sandbox_provider", "approvals", "egress")}
        control = TurnControl()
        task = asyncio.ensure_future(self._run(child, spec, control))
        handle = SubagentHandle(child.id, spec.label, task, control)
        self.children[child.id] = handle
        return handle

    async def _run(self, child: AgentSession, spec: SubagentSpec, control: TurnControl) -> SubagentResult:
        watcher = None
        if self.parent_control is not None:
            async def propagate() -> None:
                await self.parent_control.token.wait()
                control.token.cancel(self.parent_control.token.reason or "parent")
            watcher = asyncio.ensure_future(propagate())
        dispose = None
        try:
            async with self._slots:
                self.running += 1
                self.peak_running = max(self.peak_running, self.running)
                try:
                    await self.hooks.emit(Event("session/start", {
                        **child.header(), "depth": self.depth + 1, "label": spec.label, "mode": spec.mode},
                        child.id))
                    await self._emit("subagent/start", child_id=child.id, label=spec.label, mode=spec.mode,
                                     writable=spec.writable, tools=child.toolset.names(),
                                     prompt=spec.prompt[:2000])

                    async def progress(event: Event) -> None:
                        if event.session_id == child.id:
                            await self._emit("subagent/progress", child_id=child.id,
                                             step=int(event.payload.get("step", 0)) + 1)
                    dispose = self.hooks.on("request/usage", progress)

                    async def tool_seen(event: Event) -> None:  # must return None: tool/before is a veto
                        if event.session_id == child.id:
                            await self._emit("subagent/tool", child_id=child.id, tool=event.payload.get("tool"),
                                             brief=_brief_args(event.payload.get("arguments")))
                    dispose_tool = self.hooks.on("tool/before", tool_seen)
                    _prev = dispose
                    def dispose() -> None:  # noqa: E306
                        _prev(); dispose_tool()
                    if control.token.cancelled:
                        from ..loop import RunResult
                        run = RunResult(None, "cancelled", 0, Usage())
                    else:
                        loop = AgentLoop(self.provider, child, hooks=self.hooks, control=control,
                                         limits=spec.limits, thinking=spec.thinking)
                        try:
                            run = await loop.run(spec.prompt)
                        except Exception as exc:  # noqa: BLE001 - a crashed child never takes the parent down
                            from ..loop import RunResult
                            await self.hooks.emit(Event("loop/error", {"error": repr(exc)[:300]}, child.id))
                            run = RunResult(None, "error", 0, Usage())
                finally:
                    self.running -= 1
            result = SubagentResult(child.id, spec.label, run.text, run.stop, run.steps, run.usage,
                                    estimate_cost(run.usage), _structured(run.text, spec.output_keys))
            await self.hooks.emit(Event("session/end", {"stop": result.stop}, child.id))
            await self._emit("subagent/end", child_id=child.id, label=spec.label, stop=result.stop,
                             steps=result.steps, cost_usd=round(result.cost_usd, 6),
                             prompt=run.usage.prompt_tokens, completion=run.usage.completion_tokens,
                             summary=(run.text or "")[:4000])
            return result
        finally:
            if dispose is not None:
                dispose()
            if watcher is not None:
                watcher.cancel()

    async def run_all(self, specs: Iterable[SubagentSpec]) -> list[SubagentResult]:
        handles = [self.spawn(s) for s in specs]
        return list(await asyncio.gather(*handles))

    def cancel_all(self, reason: str = "parent") -> None:
        for handle in self.children.values():
            handle.cancel(reason)


def _drop_dangling_calls(messages: list[Message]) -> None:
    """A fork taken mid-batch must not carry tool calls without results (provider rejects it)."""
    answered = {m.tool_call_id for m in messages if m.role == "tool"}
    for i, m in enumerate(messages):
        if m.role == "assistant" and m.tool_calls and any(c.id not in answered for c in m.tool_calls):
            del messages[i:]
            return


class TaskArgs(BaseModel):
    label: str = Field(description="Short name for the delegated task")
    prompt: str = Field(description="Complete instructions; the sub-agent sees nothing else")
    mode: str = Field("spawn", description="spawn (fresh context) or fork (copy of this conversation)")


def task_tool(manager_key: str = "subagents", *, tools: tuple[ToolSpec, ...] = (),
              limits: Limits | None = None) -> ToolSpec:
    """Model-facing ``agent.task``: delegate one read-only task, get back its final answer.

    Parallel-safe, so several calls in one batch run concurrently (bounded by the manager).
    """
    async def handler(ctx: ToolContext, args: TaskArgs) -> dict[str, Any]:
        manager: SubagentManager | None = ctx.services.get(manager_key)
        if manager is None:
            raise ToolError("SUBAGENT_UNAVAILABLE", "subagents are not enabled for this session")
        spec = SubagentSpec(args.label, args.prompt, tools=tools, mode=args.mode,
                            limits=limits or Limits(max_steps=12, max_cost_usd=0.02))
        result = await manager.spawn(spec)
        return {"child_id": result.child_id, "stop": result.stop, "steps": result.steps, "text": result.text}

    return ToolSpec(TASK_TOOL, "Delegate a self-contained read-only research task to a sub-agent "
                    "with its own context and budget; returns its final answer.", TaskArgs, handler,
                    effect="read", timeout_s=600.0, concurrent=True)


UI_EVENTS = ("subagent/start", "subagent/progress", "subagent/tool", "subagent/end")


def _brief_args(args: Any) -> str:
    """One-line view of a child tool call for the UI step stream."""
    if not isinstance(args, dict):
        return ""
    if args.get("pattern"):
        where = args.get("glob") or (args.get("path") if args.get("path") not in (None, ".") else "")
        return (str(args["pattern"]) + (f"  ·  {where}" if where else ""))[:160]
    for key in ("command", "path", "question", "query"):
        if args.get(key):
            return str(args[key]).replace("\n", " ")[:160]
    return ", ".join(f"{k}={str(v)[:40]}" for k, v in list(args.items())[:3])[:160]


def ui_events(events: Iterable[dict[str, Any] | Event]) -> list[dict[str, Any]]:
    """Flatten parent ``subagent/*`` events (live Events or JSONL rows) for the web client."""
    out = []
    for e in events:
        type_ = e.type if isinstance(e, Event) else e.get("type")
        payload = e.payload if isinstance(e, Event) else e.get("payload", {})
        if type_ in UI_EVENTS:
            out.append({"kind": type_.split("/", 1)[1], **payload})
    return out
