"""The loop gate: tier decision → (ask) approval → allow or a fail-closed refusal.
Writes in a read-only session and exec without a sandbox are refused here too."""

from __future__ import annotations

import asyncio
from typing import Any

from ..sandbox.policy import SessionSandboxState
from ..tools.schema import ToolError, ToolSpec
from .approvals import ApprovalRequest, ApprovalService
from .network import unlisted_hosts
from .tiers import PermissionTable, command_needs_download_approval, command_text


def _detail(effect: str, arguments: dict[str, Any], hosts: list[str]) -> dict[str, Any]:
    """What the approval dialog shows: the exact command / arguments (long values clipped)."""
    detail: dict[str, Any] = {"effect": effect}
    cmd = command_text(arguments)
    if isinstance(cmd, str):
        detail["command"] = cmd[:2000]
        if arguments.get("argv") is not None:
            detail["argv"] = arguments["argv"]
        if arguments.get("cwd"):
            detail["cwd"] = arguments["cwd"]
        if arguments.get("env_refs"):
            detail["env_refs"] = arguments["env_refs"]
        for field in ("timeout_s", "estimated_s"):
            if arguments.get(field) is not None:
                detail[field] = arguments[field]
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
        # Inspect exactly the arguments the handler receives: ignored raw fields must not
        # shadow an argv/cmd with a harmless-looking `command` in policy matching.
        arguments = args.model_dump() if hasattr(args, "model_dump") else call.arguments
        decision, reason = self.table.decide(spec.name, spec.effect, arguments)
        run = session.services.get("repro_run")
        if (decision == "allow" and run is not None and spec.name in ("bash", "pwsh")
                and command_needs_download_approval(command_text(arguments))):
            decision, reason = "ask", "安装依赖或下载资源需要确认"
        if decision != "deny" and run is not None and spec.name in ("bash", "pwsh"):
            from ...repro.tools import LONG_RUN_S

            if arguments.get("timeout_s", 0) >= LONG_RUN_S:
                return ToolError("USE_VERIFIED_COMMAND", "长命令请用 run_and_verify，以便确认规模并保存日志")
        if decision != "deny" and run is not None and spec.name == "run_and_verify":
            if scale_error := run.check_scale_choice(args):
                return scale_error
            if decision == "allow" and args.long_run:
                decision, reason = "ask", "长时间运行需要确认具体命令与时限"
        install = None
        if decision != "deny" and getattr(run, "plan", None) and spec.effect == "exec":
            from ...repro.recovery import check_install, install_scope, validate_install_arguments

            install = await asyncio.to_thread(install_scope, run, arguments)
            if install is not None:
                if spec.name != "run_and_verify":
                    return ToolError("USE_VERIFIED_INSTALL_TOOL", "请通过 run_and_verify 安装，以便保留审批和日志。")
                if argument_error := validate_install_arguments(arguments, run=run):
                    return argument_error
                if install_error := check_install(run, install):
                    return install_error
                decision, reason = "ask", "安装依赖需要确认当前命令、来源及目标环境"
        if (decision == "allow" and spec.name == "paper_numbers"
                and arguments.get("source") != "readme"
                and getattr(run, "notebook_id", None)):
            decision, reason = "ask", "调用论文问答服务读取论文指标需要确认"
        sandbox: SessionSandboxState | None = session.services.get("sandbox_state")
        if decision != "deny" and spec.effect == "write" and sandbox is not None and sandbox.mode == "read-only":
            decision, reason = "ask", "当前会话为只读，写入文件需要你确认"
        hosts: list[str] = []
        if decision != "deny" and spec.effect == "exec":
            granted = session.services.get("net_granted_hosts") or set()
            hosts = [h for h in unlisted_hosts(command_text(arguments) or "")
                     if h not in granted]
            if hosts:
                host_reason = f"要访问白名单以外的主机：{'、'.join(hosts)}"
                decision, reason = "ask", f"{reason}；{host_reason}" if reason else host_reason
        if decision == "allow":
            return None
        if decision == "deny":
            return ToolError("PERMISSION_DENIED", reason or "denied by policy",
                             resolution="Choose a different, safer action")
        outcome = await self.approvals.request(ApprovalRequest(
            session.id, spec.name, call.id, reason or f"工具 {spec.name} 需要你确认后才能执行", "tool",
            _detail(spec.effect, arguments, hosts)))
        if outcome == "allowed-once":
            if install is not None:
                session.services["approved_install_scope"] = (call.id, install["fingerprint"])
            if sandbox is not None and sandbox.mode == "read-only" and spec.effect == "write":
                session.services["write_grant_once"] = call.id
            if hosts:  # egress grant for this call; the same host is not asked again in this session/run
                session.services["net_grant_once"] = (call.id, tuple(hosts))
                session.services.setdefault("net_granted_hosts", set()).update(hosts)
            return None
        if install is not None:
            from ...repro.recovery import record_install_result

            previous = run.recovery_state or {}
            attempt = {**install, "step_id": previous.get("step_id"), "answer_event_id": previous.get("answer_event_id")}
            run.recovery_attempts.append(attempt)
            record_install_result(run, attempt, {"category": "approval_declined"}, "declined")
            run._db_run()
        return ToolError("APPROVAL_" + outcome.upper().replace("-", "_"),
                         f"Not run: approval {outcome}",
                         resolution="Do not retry the same action; explain to the user or choose another way")
