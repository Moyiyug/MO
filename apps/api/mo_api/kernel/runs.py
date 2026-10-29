"""Background kernel research runs: the first product path that exercises sandbox approvals and
subagents end to end (web: Settings → 沙箱 → 运行仓库研究).

One run = one parent ``AgentSession`` over a workspace directory under ``MO_KERNEL_WORKSPACE_ROOT``
(read/grep/glob/bash/write + ``agent.task``), sandbox preset ``read-only`` so writes and
non-whitelisted egress raise approval requests answered from the web dialog. Read-only
subagents fan out via ``agent.task``. Everything is logged to the session JSONL store, so
``/kernel/sessions/{id}/subagents`` and ``/callgraph`` work for runs too."""

from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .control import TurnControl
from .hooks import Event, HookBus
from .limits import Limits, estimate_cost
from .loop import AgentLoop
from .messages import Usage
from .session.model import AgentSession
from .session.store import SessionStore
from .subscribers import SessionLogger
from .tools.builtin.bash import shell_tool
from .tools.builtin.files import GLOB_TOOL, GREP_TOOL, READ_TOOL, WRITE_TOOL
from .tools.registry import ToolSet

SYSTEM = (
    "You are MO's repository research agent. Work only inside the workspace. Prefer read/grep/glob; "
    "use bash for read-only inspection. For independent questions, delegate each to agent.task "
    "(several calls in one step run in parallel; sub-agents are read-only and see only your prompt). "
    "Writing files or reaching non-whitelisted hosts needs the user's approval; if refused, do not "
    "retry, say so. Final answer: concise, cite file paths."
)


class RunError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class KernelRun:
    session_id: str
    workspace: str
    prompt: str
    started: float = field(default_factory=time.time)
    status: str = "running"  # running | done | cancelled | error
    text: str | None = None
    stop: str | None = None
    steps: int = 0
    usage: Usage = field(default_factory=Usage)
    control: TurnControl = field(default_factory=TurnControl)
    task: asyncio.Task | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"session_id": self.session_id, "workspace": self.workspace, "prompt": self.prompt,
                "status": self.status, "text": self.text, "stop": self.stop, "steps": self.steps,
                "started": self.started, "prompt_tokens": self.usage.prompt_tokens,
                "cache_hit_tokens": self.usage.cache_hit_tokens,
                "completion_tokens": self.usage.completion_tokens,
                "cost_usd": round(estimate_cost(self.usage), 6)}


def workspace_root() -> Path | None:
    """Effective root (Windows: user-owned fallback when the configured root cannot be labelled)."""
    from .workspace_root import effective_root

    return effective_root()


def resolve_workspace(name: str) -> Path:
    root = workspace_root()
    if root is None:
        raise RunError("WORKSPACE_ROOT_UNSET", "MO_KERNEL_WORKSPACE_ROOT is not configured")
    path = (root / name).resolve()
    if path != root and root not in path.parents:
        raise RunError("WORKSPACE_OUTSIDE_ROOT", "workspace must be inside MO_KERNEL_WORKSPACE_ROOT")
    if not path.is_dir():
        raise RunError("WORKSPACE_NOT_FOUND", f"no such workspace: {name}")
    return path


class RunService:
    def __init__(self) -> None:
        self.runs: dict[str, KernelRun] = {}

    def list_workspaces(self) -> list[str]:
        root = workspace_root()
        if root is None or not root.is_dir():
            return []
        return sorted(p.name for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))

    async def start(self, workspace: str, prompt: str, *, provider: Any = None,
                    limits: Limits | None = None, store: SessionStore | None = None) -> KernelRun:
        from .permissions.setup import configure_session
        from .subagents.manager import SubagentManager, task_tool

        path = resolve_workspace(workspace)
        if not prompt.strip():
            raise RunError("EMPTY_PROMPT", "prompt is required")
        if provider is None:
            from ..adapters.model_gateway.gateway import get_model_gateway
            from .provider import GatewayProvider

            provider = GatewayProvider(get_model_gateway())
        child_tools = (READ_TOOL, GREP_TOOL, GLOB_TOOL)
        child_limits = Limits(max_steps=10, max_cost_usd=0.02)
        sh = shell_tool()
        session = AgentSession(system_prompt=SYSTEM.replace("use bash", f"use {sh.name}"), profile="kernel-run", workspace=str(path),
                               toolset=ToolSet.of((READ_TOOL, GREP_TOOL, GLOB_TOOL, sh, WRITE_TOOL,
                                                   task_tool(tools=child_tools, limits=child_limits))))
        hooks = HookBus()
        hooks.on("*", SessionLogger(store or SessionStore()))
        run = KernelRun(session.id, workspace, prompt)
        await hooks.emit(Event("session/start", {**session.header(), "depth": 0}, session.id))
        gate = await configure_session(session, hooks, preset="read-only", ui_approvals=True)
        session.services["subagents"] = SubagentManager(session, provider, hooks=hooks,
                                                        parent_control=run.control)
        loop = AgentLoop(provider, session, hooks=hooks, control=run.control, gate=gate,
                         limits=limits or Limits(max_steps=16, max_cost_usd=0.05, wall_clock_s=600))

        async def go() -> None:
            try:
                result = await loop.run(prompt)
                run.text, run.stop, run.steps, run.usage = result.text, result.stop, result.steps, result.usage
                run.status = "cancelled" if result.stop == "cancelled" else "done"
            except Exception as exc:  # noqa: BLE001
                run.status, run.text = "error", f"{type(exc).__name__}: {exc}"[:300]
            finally:
                mgr = session.services.get("subagents")
                if mgr is not None:  # children are billed separately from the parent loop
                    for h in mgr.children.values():
                        if h.result.done() and not h.result.cancelled() and h.result.exception() is None:
                            run.usage = run.usage + h.result.result().usage
                await hooks.emit(Event("session/end", {"stop": run.stop or run.status}, session.id))

        run.task = asyncio.ensure_future(go())
        self.runs[session.id] = run
        return run

    def cancel(self, session_id: str) -> bool:
        run = self.runs.get(session_id)
        if run is None or run.status != "running":
            return False
        run.control.token.cancel("user")
        return True


_SERVICE: RunService | None = None


def get_run_service() -> RunService:
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = RunService()
    return _SERVICE
