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
    merged_env = {**child_env(dict(os.environ), os_name), **_tool_caches(policy.workspace_root, os_name), **(env or {})}
    if policy.confined:
        try:
            confined = provider.confine(argv, policy)
        except SandboxUnavailable as exc:
            return ExecResult(126, "", str(exc), "unavailable", str(exc), None, None, policy.mode)
        spawn = confined.argv
        merged_env.update(confined.env)
    group = ({"creationflags": 0x00000200} if os_name == "windows"  # CREATE_NEW_PROCESS_GROUP
             else {"start_new_session": True})
    timed_out = (124, "", f"timed out after {timeout_s}s", "timeout", None,
                 confined.enforcement if confined else None, confined.backend if confined else None, policy.mode)
    if _use_threads(os_name):
        # uvicorn --reload on Windows runs a SelectorEventLoop (main.py's Proactor policy is
        # ignored), where asyncio.create_subprocess_exec raises a bare NotImplementedError: every
        # command failed before starting (real Windows 11 investigation). Popen in a worker thread
        # works on any loop; timeout/cancel still kill the whole tree.
        try:
            out, err, code = await _run_in_thread(spawn, policy.workspace_root, merged_env, group, timeout_s, token)
        except _ThreadTimeout:
            return ExecResult(*timed_out)
    else:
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
                return ExecResult(*timed_out)
            raise
        code = proc.returncode or 0
    stdout = decode_output(out, os_name)[:max_output]
    stderr = decode_output(err, os_name)[:max_output]
    outcome, detail = classify(code, stderr, confined, stdout)
    return ExecResult(code, stdout, stderr, outcome, detail,
                      confined.enforcement if confined else None,
                      confined.backend if confined else None, policy.mode)


def _tool_caches(root: str, os_name: str) -> dict[str, str]:
    """Defaults for every sandbox entry point (callers' env wins): package-manager caches inside
    the writable workspace. On Windows the Low-integrity child cannot write %LOCALAPPDATA%\\uv
    (`uv venv` -> os error 5, confirmed on a real Windows 11 box) nor the profile %TEMP%."""
    if not root:
        return {}
    j = (lambda *p: "\\".join((root.rstrip("\\/"), *p))) if os_name == "windows" else (lambda *p: os.path.join(root, *p))
    # Scripts the agent writes under .mo/ or runs/ (`python .mo\\readme_example.py`) get their own
    # dir as sys.path[0], so the repo's packages were not importable (micrograd, Windows retest3).
    # Workspace root on PYTHONPATH fixes it for bash and pwsh alike; os.pathsep is ';' on Windows.
    out = {"PYTHONPATH": root.rstrip("\\/") or root,
           "UV_CACHE_DIR": j(".cache", "uv"), "UV_PYTHON_INSTALL_DIR": j(".cache", "uv-python"),
           "PIP_CACHE_DIR": j(".cache", "pip")}
    if os_name == "windows":
        tmp = j(".cache", "tmp")
        try:
            os.makedirs(tmp, exist_ok=True)
        except OSError:
            pass
        out.update(TEMP=tmp, TMP=tmp, UV_TOOL_DIR=j(".cache", "uv-tools"), UV_PYTHON_BIN_DIR=j(".cache", "uv-bin"))
    return out


class _ThreadTimeout(Exception):
    pass


def _use_threads(os_name: str) -> bool:
    """Threads on Windows always (loop type depends on how the server was started), and on any
    loop whose subprocess support is missing."""
    if os_name == "windows" or os.environ.get("MO_SUBPROCESS_THREADS") == "1":
        return True
    loop = asyncio.get_running_loop()
    return type(loop).__name__.startswith("_Windows") and "Selector" in type(loop).__name__


async def _run_in_thread(argv, cwd, env, group, timeout_s, token):
    import subprocess
    import threading

    try:
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                cwd=cwd, env=env, **group)
    except OSError as exc:  # spawn itself failed: report as a runner failure, not a bare exception
        raise RuntimeError(f"process not started: {type(exc).__name__}: {exc}") from exc
    done = threading.Event()

    def wait():
        try:
            out, err = proc.communicate(timeout=timeout_s)
            return out, err, proc.returncode or 0
        except subprocess.TimeoutExpired:
            _kill(proc)
            _drain(proc)
            raise _ThreadTimeout()
        finally:
            done.set()

    fut = asyncio.ensure_future(asyncio.to_thread(wait))
    try:
        return await (token.race(asyncio.shield(fut)) if token else asyncio.shield(fut))
    except BaseException:
        if not done.is_set():
            _kill(proc)
            try:
                await fut
            except BaseException:  # noqa: BLE001
                pass
        raise


KILL_WAIT_S = 3.0


def _drain(proc) -> None:
    """Collect what is left after a kill, but never hang on a pipe some orphan still holds."""
    import subprocess

    try:
        proc.communicate(timeout=KILL_WAIT_S)
    except (subprocess.TimeoutExpired, ValueError, OSError):
        for f in (proc.stdout, proc.stderr):
            try:
                f and f.close()
            except OSError:
                pass


def _kill(proc) -> None:
    """Kill the whole tree: POSIX process group; Windows ``taskkill /T`` (the restricted
    launcher additionally puts the child in a kill-on-close job object)."""
    if current_os() == "windows":  # pragma: no cover - Windows only
        import subprocess

        try:  # bounded: the retest saw ~10 s wall clock for timeout_s=5
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=KILL_WAIT_S)
        except subprocess.TimeoutExpired:
            pass
        try:
            proc.kill()  # launcher gone -> its KILL_ON_JOB_CLOSE job takes the child tree down
        except OSError:
            pass
        return
    try:
        if not hasattr(os, "killpg"):
            raise AttributeError
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, AttributeError):
        try:
            proc.kill()
        except ProcessLookupError:
            pass
