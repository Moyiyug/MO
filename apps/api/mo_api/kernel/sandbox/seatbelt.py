"""macOS backend: sandbox-exec with a generated SBPL profile (deny file writes except
granted roots). Untested on CI (Linux); enforcement reported as ``full`` for file writes."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from typing import Sequence

from .policy import SandboxPolicy
from .seam import ConfinedArgv, RunnerFailureRule

DENIALS = ("operation not permitted",)
RUNNER_RULES = (RunnerFailureRule(fatal_signatures=("sandbox-exec:",)),)


def _quote(path: str) -> str:
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def profile_for(policy: SandboxPolicy) -> str:
    rules = ["(version 1)", "(allow default)", "(deny file-write*)",
             '(allow file-write* (literal "/dev/null") (literal "/dev/tty"))']
    if policy.mode == "workspace-write":
        roots = [policy.workspace_root, *policy.extra_writable_roots, tempfile.gettempdir()]
        rules.append("(allow file-write* " + " ".join(f"(subpath {_quote(os.path.realpath(r))})" for r in roots) + ")")
    return "\n".join(rules)


class SeatbeltBackend:
    name = "seatbelt"
    enforcement = "full"

    def available(self) -> bool:
        return sys.platform == "darwin" and shutil.which("sandbox-exec") is not None

    def confine(self, argv: Sequence[str], policy: SandboxPolicy) -> ConfinedArgv:
        return ConfinedArgv(["sandbox-exec", "-p", profile_for(policy), *argv], "full",
                            DENIALS, RUNNER_RULES, self.name)
