"""Windows backend (best effort): restricted, low-integrity token + job object via
``win_launch``. Reads stay unconfined and hard links are not governed, so enforcement is
always ``partial``. UNVERIFIED: not exercised on real Windows (CI and dev box are Linux)."""

from __future__ import annotations

import shutil
import sys
from typing import Sequence

from .policy import SandboxPolicy
from .seam import ConfinedArgv, RunnerFailureRule

DENIALS = ("access is denied", "access denied")
RUNNER_RULES = (RunnerFailureRule(fatal_signatures=("mo-lowbox:",), allowed_exit_codes=(125,)),)


class WindowsRestrictedBackend:
    name = "windows-restricted"
    enforcement = "partial"

    def available(self) -> bool:
        return sys.platform.startswith("win") and shutil.which("icacls") is not None

    def confine(self, argv: Sequence[str], policy: SandboxPolicy) -> ConfinedArgv:
        # Launcher: python -m mo_api.kernel.sandbox.win_launch <mode> <root> -- argv
        launcher = [sys.executable, "-m", "mo_api.kernel.sandbox.win_launch", policy.mode,
                    *(policy.workspace_root, *policy.extra_writable_roots), "--", *argv]
        return ConfinedArgv(launcher, "partial", DENIALS, RUNNER_RULES, self.name)
