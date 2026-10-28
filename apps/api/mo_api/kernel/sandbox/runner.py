"""Spawn a command under a sandbox policy and attribute the result."""

from __future__ import annotations

import asyncio
import os
import signal
from dataclasses import dataclass

from ..control import CancelToken
from .classify import Outcome, classify
from .platform import child_env, current_os, decode_output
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
    os_name = current_os()
    # Minimal environment: API keys / tokens in the server env never reach the command.
    merged_env = {**child_env(dict(os.environ), os_name), **(env or {})}
    if policy.confined:
        try:
            confined = provider.confine(argv, policy)
        except SandboxUnavailable as exc:
            return ExecResult(126, "", str(exc), "unavailable", str(exc), None, None, policy.mode)
        spawn = confined.argv
        merged_env.update(confined.env)
    group = ({"creationflags": 0x00000200} if os_name == "windows"  # CREATE_NEW_PROCESS_GROUP
             else {"start_new_session": True})
    proc = await asyncio.create_subprocess_exec(
        *spawn, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        cwd=policy.workspace_root, env=merged_env, **group)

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
    stdout = decode_output(out, os_name)[:max_output]
    stderr = decode_output(err, os_name)[:max_output]
    code = proc.returncode or 0
    outcome, detail = classify(code, stderr, confined, stdout)
    return ExecResult(code, stdout, stderr, outcome, detail,
                      confined.enforcement if confined else None,
                      confined.backend if confined else None, policy.mode)


def _kill(proc) -> None:
    """Kill the whole tree: POSIX process group; Windows ``taskkill /T`` (the restricted
    launcher additionally puts the child in a kill-on-close job object)."""
    if current_os() == "windows":  # pragma: no cover - Windows only
        import subprocess

        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, AttributeError):
        try:
            proc.kill()
        except ProcessLookupError:
            pass
