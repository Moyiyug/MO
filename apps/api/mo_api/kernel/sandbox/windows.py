"""Windows backend (best effort): run under a low-integrity token via ``icacls``-granted
workspace and PowerShell ``Start-Process``-free launcher. Reads stay unconfined and hard
links are not governed, so enforcement is always reported ``partial``. Not exercised on
CI (Linux); callers that need an absolute boundary must reject ``partial``."""

from __future__ import annotations

import shutil
import sys
from typing import Sequence

from .policy import SandboxPolicy
from .seam import ConfinedArgv, RunnerFailureRule

DENIALS = ("access is denied", "access denied")
RUNNER_RULES = (RunnerFailureRule(fatal_signatures=("mo-lowbox:",)),)


class WindowsRestrictedBackend:
    name = "windows-restricted"

    def available(self) -> bool:
        return sys.platform.startswith("win") and shutil.which("icacls") is not None

    def confine(self, argv: Sequence[str], policy: SandboxPolicy) -> ConfinedArgv:
        # Launcher: python -m mo_api.kernel.sandbox.win_launch <mode> <root> -- argv
        launcher = [sys.executable, "-m", "mo_api.kernel.sandbox.win_launch", policy.mode,
                    policy.workspace_root, "--", *argv]
        return ConfinedArgv(launcher, "partial", DENIALS, RUNNER_RULES, self.name)
