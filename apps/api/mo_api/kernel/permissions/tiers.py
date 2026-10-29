"""Permission tiers: deny > ask > allow, matched by tool name and argument text.

Presets bundle a sandbox mode with an approval policy (dsh permission presets):
``read-only`` (read-only + ask), ``workspace-write`` (workspace-write + ask),
``danger-full-access`` (danger-full-access + never).
"""

from __future__ import annotations

import fnmatch
import json
from dataclasses import dataclass, field
from typing import Any, Literal

from ..sandbox.policy import SandboxMode
from .approvals import ApprovalPolicy

Decision = Literal["allow", "ask", "deny"]

PRESETS: dict[str, tuple[SandboxMode, ApprovalPolicy]] = {
    "read-only": ("read-only", "ask"),
    "workspace-write": ("workspace-write", "ask"),
    "danger-full-access": ("danger-full-access", "never"),
}


@dataclass(frozen=True)
class Rule:
    tool: str            # glob over tool name
    decision: Decision
    match: str = "*"     # glob over the canonical argument text
    reason: str = ""


DEFAULT_RULES: tuple[Rule, ...] = (
    Rule("bash", "deny", "*rm -rf /*", "拒绝清空文件系统根目录"),
    Rule("bash", "deny", "*rm -rf ~*", "拒绝清空用户主目录"),
    Rule("bash", "deny", "*mkfs*", "拒绝格式化磁盘"),
    Rule("bash", "deny", "*:(){*", "拒绝 fork 炸弹"),
    Rule("bash", "ask", "*sudo *", "sudo 提权需要你明确确认"),
    Rule("bash", "deny", "*Format-Volume*", "拒绝格式化磁盘"),
    Rule("bash", "ask", "*-Verb*RunAs*", "以管理员身份运行需要你明确确认"),
)
# Tools that run a shell command under another name (e.g. repro run_and_verify) get the same rules.
SHELL_TOOLS = ("bash", "pwsh", "run_and_verify")
DEFAULT_RULES = tuple(Rule(t, r.decision, r.match, r.reason) for r in DEFAULT_RULES for t in SHELL_TOOLS)


@dataclass
class PermissionTable:
    rules: tuple[Rule, ...] = DEFAULT_RULES
    # effect class -> default decision when no rule matches
    effect_defaults: dict[str, Decision] = field(default_factory=lambda: {
        "read": "allow", "write": "allow", "exec": "allow", "network": "ask", "cost": "ask"})

    def decide(self, tool: str, effect: str, arguments: dict[str, Any]) -> tuple[Decision, str]:
        cmd = arguments.get("command") if isinstance(arguments.get("command"), str) else arguments.get("cmd")
        text = cmd if isinstance(cmd, str) else json.dumps(arguments, ensure_ascii=False, sort_keys=True)
        found: tuple[Decision, str] | None = None
        rank = {"allow": 0, "ask": 1, "deny": 2}
        for rule in self.rules:
            if fnmatch.fnmatchcase(tool, rule.tool) and fnmatch.fnmatchcase(text, rule.match):
                if found is None or rank[rule.decision] > rank[found[0]]:
                    found = (rule.decision, rule.reason)
        if found is not None:
            return found
        return self.effect_defaults.get(effect, "ask"), ""
