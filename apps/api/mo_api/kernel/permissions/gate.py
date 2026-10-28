"""The loop gate: tier decision → (ask) approval → allow or a fail-closed refusal.
Writes in a read-only session and exec without a sandbox are refused here too."""

from __future__ import annotations

from typing import Any

from ..sandbox.policy import SessionSandboxState
from ..tools.schema import ToolError, ToolSpec
from .approvals import ApprovalRequest, ApprovalService
from .network import unlisted_hosts
from .tiers import PermissionTable


def _detail(effect: str, arguments: dict[str, Any], hosts: list[str]) -> dict[str, Any]:
    """What the approval dialog shows: the exact command / arguments (long values clipped)."""
    detail: dict[str, Any] = {"effect": effect}
    cmd = arguments.get("command") if isinstance(arguments.get("command"), str) else arguments.get("cmd")
    if isinstance(cmd, str):
        detail["command"] = cmd[:2000]
    else:
        detail["args"] = {k: (v[:400] + "…" if isinstance(v, str) and len(v) > 400 else v)
                          for k, v in arguments.items()}
    if hosts:
        detail["network"] = hosts
    return detail


class PermissionGate:
    def __init__(self, approvals: ApprovalService, table: PermissionTable | None = None) -> None:
        self.approvals = approvals
        self.table = table or PermissionTable()

    async def __call__(self, session: Any, spec: ToolSpec, args: Any, call: Any) -> ToolError | None:
        arguments = call.arguments
        decision, reason = self.table.decide(spec.name, spec.effect, arguments)
        sandbox: SessionSandboxState | None = session.services.get("sandbox_state")
        if decision != "deny" and spec.effect == "write" and sandbox is not None and sandbox.mode == "read-only":
            decision, reason = "ask", "当前会话为只读，写入文件需要你确认"
        hosts: list[str] = []
        if decision == "allow" and spec.effect == "exec":
            granted = session.services.get("net_granted_hosts") or set()
            hosts = [h for h in unlisted_hosts(str(arguments.get("command") or arguments.get("cmd") or ""))
                     if h not in granted]
            if hosts:
                decision, reason = "ask", f"要访问白名单以外的主机：{'、'.join(hosts)}"
        if decision == "allow":
            return None
        if decision == "deny":
            return ToolError("PERMISSION_DENIED", reason or "denied by policy",
                             resolution="Choose a different, safer action")
        outcome = await self.approvals.request(ApprovalRequest(
            session.id, spec.name, call.id, reason or f"工具 {spec.name} 需要你确认后才能执行", "tool",
            _detail(spec.effect, arguments, hosts)))
        if outcome == "allowed-once":
            if sandbox is not None and sandbox.mode == "read-only" and spec.effect == "write":
                session.services["write_grant_once"] = call.id
            if hosts:  # egress grant for this call; the same host is not asked again in this session/run
                session.services["net_grant_once"] = (call.id, tuple(hosts))
                session.services.setdefault("net_granted_hosts", set()).update(hosts)
            return None
        return ToolError("APPROVAL_" + outcome.upper().replace("-", "_"),
                         f"Not run: approval {outcome}",
                         resolution="Do not retry the same action; explain to the user or choose another way")
