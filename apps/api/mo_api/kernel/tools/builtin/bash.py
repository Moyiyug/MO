"""``bash`` tool: runs one command per call under the session's sandbox policy.

Flow (dsh bash-sandbox behaviour, reimplemented):
1. resolve the per-call policy from the session sandbox state;
2. no usable backend → fail closed (``SANDBOX_UNAVAILABLE``; the session is read-only);
3. run confined; classify runner failure before denial;
4. on denial, ask for an escalation (wider mode) through the approval service; only
   ``allowed-once`` triggers exactly one retry under the wider mode, never persisted.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from ...permissions.approvals import ApprovalRequest
from ...sandbox.platform import current_os, select_shell, shell_argv
from ...sandbox.policy import MODES, SessionSandboxState
from ...sandbox.runner import ExecResult, run_confined
from ...sandbox.seam import SandboxProvider
from ..schema import ToolContext, ToolError, ToolSpec


class BashArgs(BaseModel):
    command: str = Field(description="Shell command run in the workspace: bash on Linux/macOS, "
                                     "PowerShell on Windows")
    timeout_s: float = Field(120, ge=1, le=1800, description="Wall-clock limit in seconds")


def _payload(res: ExecResult, *, escalated_from: str | None = None) -> dict:
    out = {"exit_code": res.exit_code, "outcome": res.outcome, "mode": res.mode,
           "enforcement": res.enforcement, "backend": res.backend,
           "stdout": res.stdout, "stderr": res.stderr}
    if res.detail:
        out["detail"] = res.detail
    if escalated_from:
        out["escalated_from"] = escalated_from
    return out


async def bash_handler(ctx: ToolContext, args: BashArgs) -> dict:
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
    shell = select_shell(current_os())
    if shell is None:
        raise ToolError("SHELL_UNAVAILABLE", "No supported shell (bash/sh, or pwsh/powershell on Windows)")
    argv = shell_argv(shell, args.command)
    egress = ctx.services.get("egress")
    grant = ctx.services.pop("net_grant_once", None)
    extra = tuple(grant[1]) if grant and grant[0] == ctx.call_id else ()

    async def run(pol, hosts):
        if egress is None:
            return await run_confined(argv, pol, provider, timeout_s=args.timeout_s, token=token), []
        tok = egress.open_call(hosts)
        try:
            r = await run_confined(argv, pol, provider, timeout_s=args.timeout_s, token=token, env=egress.env(tok))
        finally:
            used = egress.close_call(tok)
        return r, sorted(set(used.denied))

    res, blocked = await run(policy, extra)
    approvals = ctx.services.get("approvals")
    if blocked and res.outcome != "runner_failure":
        # egress denial: same one-shot escalation shape as a sandbox denial
        if approvals is None:
            payload = _payload(res)
            payload["network_blocked"] = blocked
            return payload
        outcome = await approvals.request(ApprovalRequest(
            ctx.session_id, "bash", ctx.call_id,
            f"网络白名单拦截了：{'、'.join(blocked)}。是否仅本次放行这些主机并重试？",
            "escalation", {"network": blocked, "command": args.command}))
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
    if res.outcome == "runner_failure":
        raise ToolError("SANDBOX_RUNNER_FAILED", f"Sandbox runner failed before the command ran: {res.detail}",
                        resolution="This is an infrastructure problem, not a command error")
    if res.outcome != "denied":
        return _payload(res)
    wider = MODES[min(MODES.index(policy.mode) + 1, len(MODES) - 1)]
    if approvals is None or wider == policy.mode:
        return _payload(res)
    outcome = await approvals.request(ApprovalRequest(
        ctx.session_id, "bash", ctx.call_id,
        f"沙箱（{_MODE_ZH.get(policy.mode, policy.mode)}）拦截了这条命令：{res.detail}。是否仅本次以「{_MODE_ZH.get(wider, wider)}」权限重试？",
        "escalation", {"from": policy.mode, "to": wider, "command": args.command}))
    if outcome != "allowed-once":
        payload = _payload(res)
        payload["escalation"] = outcome
        return payload
    retry, _ = await run(state.resolve(ctx.session_id, override=wider), extra)
    return _payload(retry, escalated_from=policy.mode)


_MODE_ZH = {"read-only": "只读", "workspace-write": "工作区可写", "danger-full-access": "完全访问"}

BASH_TOOL = ToolSpec(
    "bash",
    "Run a shell command in the workspace sandbox. Writes outside the workspace are blocked; "
    "a blocked command may be retried once with wider access after the user approves.",
    BashArgs, bash_handler, effect="exec", timeout_s=1900, spill_chars=12_000)
