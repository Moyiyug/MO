"""``bash`` tool: runs one command per call under the session's sandbox policy.

Flow (dsh bash-sandbox behaviour, reimplemented):
1. resolve the per-call policy from the session sandbox state;
2. no usable backend → fail closed (``SANDBOX_UNAVAILABLE``; the session is read-only);
3. run confined; classify runner failure before denial;
4. on denial, ask for an escalation (wider mode) through the approval service; only
   ``allowed-once`` triggers exactly one retry under the wider mode, never persisted.
"""

from __future__ import annotations

import ntpath
import os

from pydantic import BaseModel, Field, field_validator

from ...permissions.approvals import ApprovalRequest
from ...sandbox.platform import current_os, is_within, ps_rewrite, select_shell, shell_argv
from ...sandbox.policy import MODES, SessionSandboxState
from ...sandbox.runner import ExecResult, run_confined
from ...sandbox.seam import SandboxProvider
from ...textio import strip_native_error_records
from ..schema import ToolContext, ToolError, ToolSpec


class BashArgs(BaseModel):
    description: str = Field("", max_length=200,
                             description="Optional. Short active-voice summary of what the command does "
                                         "(shown to the user as the step label); write it before `command`")
    command: str = Field(description="Shell command run in the workspace: bash on Linux/macOS, "
                                     "PowerShell on Windows")
    timeout_s: float = Field(120, ge=1, le=1800, description="Wall-clock limit in seconds")
    cwd: str = Field(".", description="Working directory relative to the workspace root")

    @field_validator("cwd")
    @classmethod
    def relative_cwd(cls, value: str) -> str:
        return _relative_cwd(value)


def _relative_cwd(value: str) -> str:
    if (not value or "\x00" in value or ntpath.splitdrive(value)[0]
            or value.startswith(("/", "\\")) or ".." in value.replace("\\", "/").split("/")):
        raise ValueError("cwd must be a workspace-relative path without parent traversal")
    return value


def _payload(res: ExecResult, *, escalated_from: str | None = None) -> dict:
    out = {"exit_code": res.exit_code, "outcome": res.outcome, "mode": res.mode,
           "enforcement": res.enforcement, "backend": res.backend,
           "stdout": res.stdout, "stderr": res.stderr}
    if res.detail:
        out["detail"] = res.detail
    if res.stdout_at_limit:
        out["stdout_at_limit"] = True
    if res.stderr_at_limit:
        out["stderr_at_limit"] = True
    if escalated_from:
        out["escalated_from"] = escalated_from
    return out


class PwshArgs(BashArgs):
    command: str = Field(description="PowerShell command (native PowerShell syntax, not bash)")


async def bash_handler(ctx: ToolContext, args: BashArgs) -> dict:
    return await _shell_handler(ctx, args, "bash")


async def pwsh_handler(ctx: ToolContext, args: BashArgs) -> dict:
    return await _shell_handler(ctx, args, "pwsh")


async def repro_shell_handler(ctx: ToolContext, args: BashArgs) -> dict:
    return await _shell_handler(ctx, args, "run_and_verify")


async def _shell_handler(ctx: ToolContext, args: BashArgs, tool: str) -> dict:
    out = await _bash(ctx, args, tool)
    shell = select_shell(current_os())
    if shell is not None and shell.kind in ("pwsh", "powershell") and isinstance(out, dict):
        # 5.1 renders native stderr under 2>&1 as NativeCommandError records (with the prelude
        # echoed in the code line); give the model the program's own text. Exit code untouched.
        for key in ("stdout", "stderr"):
            if isinstance(out.get(key), str):
                out[key] = strip_native_error_records(out[key])
        _, notes = ps_rewrite(shell, args.command)
        if notes:
            out["rewrites"] = notes
            out["note"] = (f"PowerShell {shell.version or shell.kind}: 已自动改写 " + "；".join(notes))
    return out


async def _bash(ctx: ToolContext, args: BashArgs, tool: str = "bash") -> dict:
    shell = select_shell(current_os())
    if shell is None:
        raise ToolError("SHELL_UNAVAILABLE", "No supported shell (bash/sh, or pwsh/powershell on Windows)")
    return await _execute(ctx, shell_argv(shell, args.command), cwd=args.cwd,
                          timeout_s=args.timeout_s, tool=tool, request={"command": args.command})


async def argv_handler(ctx: ToolContext, argv: list[str], *, cwd: str = ".",
                       timeout_s: float = 120, tool: str = "run_and_verify") -> dict:
    """Internal direct execution seam; never parse argv through a shell."""
    if (not argv or not all(isinstance(arg, str) and "\x00" not in arg for arg in argv)
            or not argv[0].strip()):
        raise ToolError("INVALID_ARGV", "argv must contain a nonempty executable and string arguments")
    if not 1 <= timeout_s <= 1800:
        raise ToolError("INVALID_TIMEOUT", "timeout_s must be between 1 and 1800")
    pinned_python = ctx.services.get("repro_python_executable")
    program = argv[0].lower()
    actual = [pinned_python, *argv[1:]] if pinned_python and program in {"python", "python.exe", "python3", "python3.exe", "py", "py.exe"} else list(argv)
    return await _execute(ctx, actual, cwd=cwd, timeout_s=timeout_s, tool=tool,
                          request={"argv": list(argv)})


async def _execute(ctx: ToolContext, argv: list[str], *, cwd: str, timeout_s: float,
                   tool: str, request: dict) -> dict:
    state: SessionSandboxState | None = ctx.services.get("sandbox_state")
    provider: SandboxProvider | None = ctx.services.get("sandbox_provider")
    if state is None or provider is None:
        raise ToolError("SANDBOX_UNAVAILABLE", "No sandbox configured for this session")
    token = ctx.services.get("cancel_token")
    policy = state.resolve(ctx.session_id)
    if policy.confined and not provider.available:
        raise ToolError("SANDBOX_UNAVAILABLE",
                        "No usable sandbox backend on this machine; commands cannot run (read-only mode)",
                        resolution="Use read/grep/glob instead, or ask the user to enable a sandbox")
    try:
        _relative_cwd(cwd)
    except ValueError as exc:
        raise ToolError("INVALID_CWD", str(exc)) from exc
    execution_cwd = os.path.realpath(os.path.join(policy.workspace_root, cwd))
    if not is_within(execution_cwd, policy.workspace_root, current_os()):
        raise ToolError("INVALID_CWD", "cwd must resolve inside the workspace")
    if not os.path.isdir(execution_cwd):
        raise ToolError("INVALID_CWD", "cwd must be an existing directory inside the workspace")
    request = {**request, "cwd": cwd}
    egress = ctx.services.get("egress")
    grant = ctx.services.pop("net_grant_once", None)
    extra = tuple(grant[1]) if grant and grant[0] == ctx.call_id else ()
    granted: set = ctx.services.setdefault("net_granted_hosts", set())
    extra = tuple(sorted({*extra, *granted}))

    # Session env (e.g. repro caches inside the workspace) + one-call env (resolved credentials,
    # never logged: values are redacted from the output below).
    base_env = dict(ctx.services.get("exec_env") or {})
    once = ctx.services.pop("exec_env_once", None)
    if once and once[0] == ctx.call_id:
        base_env.update(once[1])
    secrets = [v for k, v in (once[1].items() if once and once[0] == ctx.call_id else ())]
    capture = ctx.services.pop("exec_output_once", None)
    output_sink = capture[1] if capture and capture[0] == ctx.call_id and not secrets else None
    bounded_install = ctx.services.pop("bounded_install_once", None)
    install = bounded_install and bounded_install[0] == ctx.call_id

    async def run(pol, hosts):
        retain_cancelled_output = tool == "run_and_verify"
        if egress is None:
            r = await run_confined(argv, pol, provider, timeout_s=timeout_s, token=token,
                                   env=base_env or None, cwd=execution_cwd, retain_cancelled_output=retain_cancelled_output,
                                   output_sink=output_sink)
            return _redact(r, secrets), []
        tok = egress.open_call(hosts)
        try:
            r = await run_confined(argv, pol, provider, timeout_s=timeout_s, token=token,
                                   env={**base_env, **egress.env(tok)}, cwd=execution_cwd,
                                   retain_cancelled_output=retain_cancelled_output, output_sink=output_sink)
        finally:
            used = egress.close_call(tok)
        return _redact(r, secrets), sorted(set(used.denied))

    res, blocked = await run(policy, extra)
    if res.outcome == "cancelled":
        return _payload(res)
    approvals = ctx.services.get("approvals")
    if blocked and res.outcome != "runner_failure":
        # egress denial: same one-shot escalation shape as a sandbox denial
        if approvals is None or install:
            payload = _payload(res)
            payload["network_blocked"] = blocked
            return payload
        outcome = await approvals.request(ApprovalRequest(
            ctx.session_id, tool, ctx.call_id,
            f"网络白名单拦截了：{'、'.join(blocked)}。是否仅本次放行这些主机并重试？",
            "escalation", {"network": blocked, **request}))
        if outcome == "allowed-once":
            granted.update(blocked)
        if outcome != "allowed-once":
            payload = _payload(res)
            payload["network_blocked"] = blocked
            payload["escalation"] = outcome
            return payload
        res, blocked = await run(policy, (*extra, *blocked))
        payload = _payload(res, escalated_from=policy.mode)
        if blocked:
            payload["network_blocked"] = blocked
        return payload
    if res.outcome == "runner_failure" and tool != "run_and_verify":
        tail = (res.stderr or "").strip()[-1500:]
        raise ToolError("SANDBOX_RUNNER_FAILED", f"Sandbox runner failed before the command ran: {res.detail}"
                        + (f"\nstderr:\n{tail}" if tail and tail != (res.detail or "").strip() else ""),
                        resolution="This is an infrastructure problem, not a command error: retrying the same "
                                   "command will fail the same way; tell the user (ask_user) instead")
    if res.outcome != "denied":
        return _payload(res)
    wider = MODES[min(MODES.index(policy.mode) + 1, len(MODES) - 1)]
    if approvals is None or install or wider == policy.mode:
        return _payload(res)
    outcome = await approvals.request(ApprovalRequest(
        ctx.session_id, tool, ctx.call_id,
        f"沙箱（{_MODE_ZH.get(policy.mode, policy.mode)}）拦截了这条命令：{res.detail}。是否仅本次以「{_MODE_ZH.get(wider, wider)}」权限重试？",
        "escalation", {"from": policy.mode, "to": wider, **request}))
    if outcome != "allowed-once":
        payload = _payload(res)
        payload["escalation"] = outcome
        return payload
    retry, _ = await run(state.resolve(ctx.session_id, override=wider), extra)
    return _payload(retry, escalated_from=policy.mode)


def _redact(res: ExecResult, secrets: list[str]) -> ExecResult:
    if not secrets:
        return res
    from dataclasses import replace

    def clean(text: str | None) -> str | None:
        for s in sorted(set(secrets), key=len, reverse=True):
            if text and s:
                text = text.replace(s, "***")
        return text
    return replace(res, stdout=clean(res.stdout) or "", stderr=clean(res.stderr) or "", detail=clean(res.detail))


_MODE_ZH = {"read-only": "只读", "workspace-write": "工作区可写", "danger-full-access": "完全访问"}

BASH_TOOL = ToolSpec(
    "bash",
    "Run a shell command in the workspace sandbox. Writes outside the workspace are blocked; "
    "a blocked command may be retried once with wider access after the user approves. "
    "Each call is a fresh process. On Windows the shell is PowerShell (5.1 or 7): use native "
    "paths (C:\\...), read variables with $env:NAME, never assign automatic variables such as "
    "$HOME; a force-killed or timed-out command reports exit code 1, which means interrupted, "
    "not a command failure. A sandbox denial is policy: do not retry the same effect another way.",
    BashArgs, bash_handler, effect="exec", timeout_s=1900, spill_chars=12_000)


def pwsh_description(version: str = "") -> str:
    """dsh tool-pwsh contract in MO's words: the model writes native PowerShell."""
    host = ("PowerShell 7" if version and not version.startswith("5") else "Windows PowerShell 5.1")
    tips = ("5.1: no `&&`/`||` (use `; if ($?) { ... }`), `>` writes UTF-16 (use "
            "`| Out-File -Encoding utf8`), `curl`/`ls` are aliases of Invoke-WebRequest/Get-ChildItem "
            "(use `curl.exe`, `Get-ChildItem -Force`). "
            if host.endswith("5.1") else
            "`&&`/`||` work; `>` writes UTF-8. ")
    return (f"Run a {host} command (`-NoProfile -Command`) in the workspace sandbox and return its "
            "stdout/stderr and exit code. Write native PowerShell, not bash: cmdlets such as "
            "Get-ChildItem, Get-Content, Select-String, Test-Path, New-Item -ItemType Directory -Force; "
            "native paths (C:\\...), environment variables as $env:NAME. " + tips +
            "Each call is a fresh process. Native programs (python, uv, git) run directly; their "
            "stderr is captured separately, so warnings on stderr are not failures - judge by the exit "
            "code. A force-killed or timed-out command reports exit code 1, which means interrupted, "
            "not a command failure. Never assign automatic variables such as $HOME. Writes outside the "
            "workspace are blocked; a sandbox denial is policy: do not retry the same effect another "
            "way (a blocked command may be retried once with wider access after the user approves).")


def make_pwsh_tool(version: str = "") -> ToolSpec:
    return ToolSpec("pwsh", pwsh_description(version), PwshArgs, pwsh_handler, effect="exec",
                    timeout_s=1900, spill_chars=12_000)


def shell_tool(os_name=None, shell=None) -> ToolSpec:
    """The command tool for this host (dsh: bash on POSIX, a native pwsh tool on Windows).
    The bash-dialect rewrites in ``ps_rewrite`` stay underneath as a fallback."""
    os_name = os_name or current_os()
    if os_name != "windows":
        return BASH_TOOL
    shell = shell if shell is not None else select_shell(os_name)
    if shell is None or shell.kind not in ("pwsh", "powershell"):
        return BASH_TOOL
    return make_pwsh_tool(shell.version or ("5.1" if shell.kind == "powershell" else "7.0"))
