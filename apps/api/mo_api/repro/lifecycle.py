"""Scope of the approval attached to a v2 reproduction plan."""
from __future__ import annotations

from ..kernel.permissions.tiers import PermissionTable
from .execution_policy import scale_reason
from .tools import LONG_RUN_S
from .verification import command_matches, target_of


class ReviewPermissionTable:
    def __init__(self, run, base: PermissionTable) -> None:
        self.run = run
        self.base = base
        self.used = False

    def decide(self, tool, effect, arguments):
        decision, reason = self.base.decide(tool, effect, arguments)
        if self.run.mode == "diagnose" and effect in {"exec", "network", "write"}:
            return "deny", "此计划只批准诊断和读取"
        if decision != "allow" or effect != "exec":
            return decision, reason
        authorization = (getattr(self.run, "plan", None) or {}).get("authorization", {})
        mode = authorization.get("approval_mode")
        if mode is not None and (mode != "reviewed_plan" or not authorization.get("approved_command")):
            return "ask", "此命令需要单独确认"
        target = target_of(self.run)
        if (tool == "run_and_verify" and self.run.flow.stage in {"setup", "smoke", "experiment"} and not self.used
                and target is not None and not target.env_refs and not arguments.get("env_refs")
                and not arguments.get("long_run")
                and (mode is None or authorization["approved_command"] == {"argv": target.argv, "cwd": target.cwd})
                and scale_reason(estimated_s=arguments.get("estimated_s"), timeout_s=arguments["timeout_s"],
                                 previous_timeout=bool(self.run.execution_policy.get("previous_timeout")),
                                 long_run_s=LONG_RUN_S) is None
                and command_matches(target, arguments.get("cmd"), arguments.get("argv"), arguments.get("cwd", "."))
                and (self.run.approved_source_intact is None or self.run.approved_source_intact())):
            self.used = True
            return "allow", "此命令已随计划批准"
        return "ask", "此命令需要单独确认"
