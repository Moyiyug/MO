"""Spawn a command under a sandbox policy and attribute the result."""

from __future__ import annotations

import asyncio
import os
import signal
from dataclasses import dataclass

from ..control import CancelToken
from .classify import Outcome, classify
from .policy import SandboxPolicy
from .seam import ConfinedArgv, SandboxProvider, SandboxUnavailable


@dataclass
class ExecResult:
    exit_code: int
    stdout: str
    stderr: str
    outcome: Outcome | str  # ok | failed | denied | runner_failure | timeout | unavailable
    detail: str | None
    enforcement: str | None
    backend: str | None
    mode: str


async def run_confined(argv: list[str], policy: SandboxPolicy, provider: SandboxProvider, *,
                       timeout_s: float = 120.0, token: CancelToken | None = None,
                       env: dict[str, str] | None = None, max_output: int = 2_000_000) -> ExecResult:
    confined: ConfinedArgv | None = None
    spawn = argv
    merged_env = {**os.environ, **(env or {})}
    if policy.confined:
        try:
            confined = provider.confine(argv, policy)
        except SandboxUnavailable as exc:
            return ExecResult(126, "", str(exc), "unavailable", str(exc), None, None, policy.mode)
        spawn = confined.argv
        merged_env.update(confined.env)
    proc = await asyncio.create_subprocess_exec(
        *spawn, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        cwd=policy.workspace_root, env=merged_env, start_new_session=True)

    async def communicate():
        return await proc.communicate()

    try:
        coro = asyncio.wait_for(communicate(), timeout_s)
        out, err = await (token.race(coro) if token else coro)
    except BaseException as exc:
        _kill(proc)
        await proc.wait()
        if isinstance(exc, asyncio.TimeoutError):
            return ExecResult(124, "", f"timed out after {timeout_s}s", "timeout", None,
                              confined.enforcement if confined else None,
                              confined.backend if confined else None, policy.mode)
        raise
    stdout = out.decode("utf-8", "replace")[:max_output]
    stderr = err.decode("utf-8", "replace")[:max_output]
    code = proc.returncode or 0
    outcome, detail = classify(code, stderr, confined)
    return ExecResult(code, stdout, stderr, outcome, detail,
                      confined.enforcement if confined else None,
                      confined.backend if confined else None, policy.mode)


def _kill(proc) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, AttributeError):
        try:
            proc.kill()
        except ProcessLookupError:
            pass
