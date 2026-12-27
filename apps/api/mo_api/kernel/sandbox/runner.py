"""Spawn a command under a sandbox policy and attribute the result."""

from __future__ import annotations

import asyncio
import os
import signal
import time
from collections.abc import Callable
from dataclasses import dataclass, replace

from ..control import Cancelled, CancelToken
from .classify import Outcome, classify
from .platform import child_env, current_os, decode_output, is_within
from .policy import SandboxPolicy
from .seam import ConfinedArgv, SandboxProvider, SandboxUnavailable

MAX_CAPTURE_BYTES = 2_000_000


@dataclass
class ExecResult:
    exit_code: int
    stdout: str
    stderr: str
    outcome: Outcome | str  # ok | failed | denied | runner_failure | timeout | cancelled | unavailable
    detail: str | None
    enforcement: str | None
    backend: str | None
    mode: str
    stdout_at_limit: bool = False
    stderr_at_limit: bool = False


async def run_confined(argv: list[str], policy: SandboxPolicy, provider: SandboxProvider, *,
                       timeout_s: float = 120.0, token: CancelToken | None = None,
                       env: dict[str, str] | None = None, max_output: int = MAX_CAPTURE_BYTES,
                       cwd: str | None = None, retain_cancelled_output: bool = False,
                       output_sink: Callable[[str, bytes], None] | None = None) -> ExecResult:
    confined: ConfinedArgv | None = None
    spawn = argv
    os_name = current_os()
    execution_cwd = os.path.realpath(cwd if cwd is not None else policy.workspace_root)
    if not is_within(execution_cwd, os.path.realpath(policy.workspace_root), os_name):
        raise ValueError("cwd must resolve inside the workspace root")
    if token is not None and token.cancelled:
        if retain_cancelled_output:
            return ExecResult(130, "", "", "cancelled", None, None, None, policy.mode)
        token.raise_if_cancelled()
    # Minimal environment: API keys / tokens in the server env never reach the command.
    merged_env = {**child_env(dict(os.environ), os_name), **_tool_caches(policy.workspace_root, os_name), **(env or {})}
    if policy.confined:
        try:
            confined = provider.confine(argv, replace(policy, execution_cwd=execution_cwd))
        except SandboxUnavailable as exc:
            return ExecResult(126, "", str(exc), "unavailable", str(exc), None, None, policy.mode)
        spawn = confined.argv
        merged_env.update(confined.env)
    group = ({"creationflags": 0x00000200} if os_name == "windows"  # CREATE_NEW_PROCESS_GROUP
             else {"start_new_session": True})
    timed_out = False
    cancelled = False
    if _use_threads(os_name):
        # uvicorn --reload on Windows runs a SelectorEventLoop (main.py's Proactor policy is
        # ignored), where asyncio.create_subprocess_exec raises a bare NotImplementedError: every
        # command failed before starting (real Windows 11 investigation). Popen in a worker thread
        # works on any loop; timeout/cancel still kill the whole tree.
        try:
            out, err, code = await _run_in_thread(spawn, execution_cwd, merged_env, group, timeout_s, token,
                                                  max_output, output_sink)
        except _InterruptedCapture as exc:
            if not exc.timed_out and not retain_cancelled_output:
                raise exc.__cause__ from None
            out, err = exc.stdout, exc.stderr
            timed_out, cancelled = exc.timed_out, not exc.timed_out
            code = 124 if timed_out else 130
        except OSError as exc:
            return _spawn_failure(exc, policy, confined)
    else:
        try:
            proc = await asyncio.create_subprocess_exec(
                *spawn, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                stdin=asyncio.subprocess.DEVNULL, cwd=execution_cwd, env=merged_env, **group)
        except OSError as exc:
            return _spawn_failure(exc, policy, confined)

        captured = [bytearray(), bytearray()]

        async def read(stream, dest, name):
            while chunk := await stream.read(65536):
                _collect_output(dest, chunk, max_output, name, output_sink)

        async def communicate():
            await asyncio.gather(read(proc.stdout, captured[0], "stdout"), read(proc.stderr, captured[1], "stderr"),
                                 proc.wait())

        communication = asyncio.create_task(communicate())
        try:
            coro = asyncio.wait_for(asyncio.shield(communication), timeout_s)
            await (token.race(coro) if token else coro)
        except BaseException as exc:
            _kill(proc)
            try:
                await asyncio.wait_for(asyncio.shield(communication), KILL_WAIT_S)
            except (asyncio.TimeoutError, OSError):
                communication.cancel()
                await asyncio.gather(communication, return_exceptions=True)
            if isinstance(exc, asyncio.TimeoutError):
                timed_out = True
            elif retain_cancelled_output and isinstance(exc, (Cancelled, asyncio.CancelledError)):
                cancelled = True
            else:
                raise
        out, err = bytes(captured[0]), bytes(captured[1])
        code = 124 if timed_out else 130 if cancelled else (proc.returncode or 0)
    stdout = decode_output(out, os_name)[:max_output]
    stderr = decode_output(err, os_name)[:max_output]
    if timed_out:
        stderr += ("\n" if stderr and not stderr.endswith("\n") else "") + f"timed out after {timeout_s}s"
        return ExecResult(124, stdout, stderr, "timeout", None,
                          confined.enforcement if confined else None, confined.backend if confined else None, policy.mode)
    if cancelled:
        return ExecResult(130, stdout, stderr, "cancelled", None,
                          confined.enforcement if confined else None, confined.backend if confined else None, policy.mode)
    outcome, detail = classify(code, stderr, confined, stdout)
    return ExecResult(code, stdout, stderr, outcome, detail,
                      confined.enforcement if confined else None,
                      confined.backend if confined else None, policy.mode,
                      stdout_at_limit=len(out) >= max_output, stderr_at_limit=len(err) >= max_output)


def _collect_output(dest, chunk, limit, name, sink):
    retained = chunk[:max(0, limit - len(dest))]
    dest.extend(retained)
    if sink is not None and retained:
        sink(name, retained)


def _spawn_failure(exc: OSError, policy: SandboxPolicy, confined: ConfinedArgv | None) -> ExecResult:
    message = f"process not started: {type(exc).__name__}"
    return ExecResult(126, "", message, "runner_failure", message,
                      confined.enforcement if confined else None, confined.backend if confined else None, policy.mode)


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


class _InterruptedCapture(Exception):
    def __init__(self, stdout: bytes, stderr: bytes, *, timed_out: bool):
        self.stdout, self.stderr = stdout, stderr
        self.timed_out = timed_out


def _use_threads(os_name: str) -> bool:
    """Threads on Windows always (loop type depends on how the server was started), and on any
    loop whose subprocess support is missing."""
    if os_name == "windows" or os.environ.get("MO_SUBPROCESS_THREADS") == "1":
        return True
    loop = asyncio.get_running_loop()
    return type(loop).__name__.startswith("_Windows") and "Selector" in type(loop).__name__


async def _run_in_thread(argv, cwd, env, group, timeout_s, token, max_output, output_sink):
    import subprocess
    import threading

    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                            cwd=cwd, env=env, **group)
    done = threading.Event()
    captured = [bytearray(), bytearray()]

    def read(stream, dest, name):
        try:
            while chunk := stream.read1(65536):
                _collect_output(dest, chunk, max_output, name, output_sink)
        except (OSError, ValueError):
            pass
        finally:
            stream.close()

    def wait():
        # Exactly one reader per stream. Keep draining after the capture bound so a noisy
        # child cannot fill a pipe, and retain the bytes already read when it is killed.
        readers = [threading.Thread(target=read, args=(stream, dest, name), daemon=True)
                   for stream, dest, name in zip((proc.stdout, proc.stderr), captured, ("stdout", "stderr"))]
        for reader in readers:
            reader.start()
        timed_out = False
        try:
            try:
                proc.wait(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                timed_out = True
                _kill(proc)
                try:
                    proc.wait(timeout=KILL_WAIT_S)
                except subprocess.TimeoutExpired:
                    pass
            deadline = time.monotonic() + KILL_WAIT_S
            for reader in readers:
                reader.join(max(0, deadline - time.monotonic()))
            out, err = bytes(captured[0]), bytes(captured[1])
            if timed_out:
                raise _InterruptedCapture(out, err, timed_out=True)
            return out, err, proc.returncode or 0
        finally:
            done.set()

    fut = asyncio.ensure_future(asyncio.to_thread(wait))
    try:
        return await (token.race(asyncio.shield(fut)) if token else asyncio.shield(fut))
    except BaseException as exc:
        if not done.is_set():
            _kill(proc)
            try:
                await asyncio.wait_for(asyncio.shield(fut), KILL_WAIT_S * 2)
            except BaseException:  # noqa: BLE001
                # The worker remains the sole owner of its pipes even if an orphan
                # holds one open. Consume a later error without starting a second reader.
                fut.add_done_callback(lambda task: task.exception() if not task.cancelled() else None)
        if isinstance(exc, (Cancelled, asyncio.CancelledError)):
            raise _InterruptedCapture(bytes(captured[0]), bytes(captured[1]), timed_out=False) from exc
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
        except (OSError, subprocess.TimeoutExpired):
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
