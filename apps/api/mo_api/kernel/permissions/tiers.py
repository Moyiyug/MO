"""Permission tiers: deny > ask > allow, matched by tool name and argument text.

Presets bundle a sandbox mode with an approval policy (dsh permission presets):
``read-only`` (read-only + ask), ``workspace-write`` (workspace-write + ask),
``danger-full-access`` (danger-full-access + never).
"""

from __future__ import annotations

import fnmatch
import json
import re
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

_INSTALL_COMMAND = re.compile(
    r"(?<![\w.-])(?:pip(?:3(?:\.\d+)?)?(?:\.exe)?[\s\"']+(?:[^\s]+\s+)*?(?:install|download)"
    r"|uv(?:\.exe)?[\s\"']+(?:sync|add|venv|tool\s+install|python\s+install)"
    r"|(?:npm|pnpm|yarn|conda|mamba|winget|choco)(?:\.(?:exe|cmd))?[\s\"']+(?:install|ci|add|create|update)"
    r"|git(?:\.exe)?[\s\"']+(?:clone|fetch|pull)|(?:curl|wget)(?:\.exe)?\b|Invoke-WebRequest\b)\b",
    re.I,
)


def command_text(arguments: dict[str, Any]) -> str | None:
    """Text for policy matching/display only. Never execute this joined argv as shell code."""
    cmd = arguments.get("command") if isinstance(arguments.get("command"), str) else arguments.get("cmd")
    if isinstance(cmd, str):
        return cmd
    argv = arguments.get("argv")
    if isinstance(argv, list) and argv and all(isinstance(part, str) for part in argv):
        return " ".join(argv)
    return None


def command_needs_download_approval(command: str | None) -> bool:
    return bool(command and _INSTALL_COMMAND.search(command))


@dataclass
class PermissionTable:
    rules: tuple[Rule, ...] = DEFAULT_RULES
    # effect class -> default decision when no rule matches
    effect_defaults: dict[str, Decision] = field(default_factory=lambda: {
        "read": "allow", "write": "allow", "exec": "allow", "network": "ask", "cost": "ask"})

    def decide(self, tool: str, effect: str, arguments: dict[str, Any]) -> tuple[Decision, str]:
        cmd = command_text(arguments)
        text = cmd if cmd is not None else json.dumps(arguments, ensure_ascii=False, sort_keys=True)
        found: tuple[Decision, str] | None = None
        rank = {"allow": 0, "ask": 1, "deny": 2}
        for rule in self.rules:
            value, pattern = (text.casefold(), rule.match.casefold()) if rule in DEFAULT_RULES else (text, rule.match)
            if fnmatch.fnmatchcase(tool, rule.tool) and fnmatch.fnmatchcase(value, pattern):
                if found is None or rank[rule.decision] > rank[found[0]]:
                    found = (rule.decision, rule.reason)
        if found is not None and found[0] != "allow":
            return found
        if tool == "run_and_verify" and command_needs_download_approval(cmd):
            return "ask", "安装依赖或下载资源需要确认"
        return found or (self.effect_defaults.get(effect, "ask"), "")
