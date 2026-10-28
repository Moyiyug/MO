"""Windows backend (best effort): restricted, low-integrity token + job object via
``win_launch``. Reads stay unconfined and hard links are not governed, so enforcement is
always ``partial``.

The launcher is started by absolute script path (``python -I <win_launch.py>``), not
``-m mo_api...``: ``run_confined`` strips ``PYTHONPATH`` and runs in the workspace, so the
package is not importable in the child. ``available()`` runs a real self-probe (cached) so a
host where the restricted token cannot be created falls back to the next backend (Docker)
or reports no sandbox instead of claiming ``workspace-write``."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from typing import Sequence

from .policy import SandboxPolicy
from .seam import ConfinedArgv, RunnerFailureRule

LAUNCHER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "win_launch.py")

DENIALS = ("access is denied", "access denied", "permission denied", "permissionerror",
           "errno 13", "winerror 5")
RUNNER_RULES = (
    RunnerFailureRule(fatal_signatures=("mo-lowbox:",), allowed_exit_codes=(125,)),
    # The launcher itself could not start/import: the command never ran.
    RunnerFailureRule(fatal_signatures=("win_launch.py", "can't open file", "No module named 'mo_api"),
                      allowed_exit_codes=(1, 2)),
)

_probe: tuple[bool, str] | None = None


def launcher_argv(mode: str, roots: Sequence[str], argv: Sequence[str]) -> list[str]:
    return [sys.executable, "-I", LAUNCHER, mode, *roots, "--", *argv]


def self_probe(timeout_s: float = 20.0) -> tuple[bool, str]:
    """Run the launcher once (read-only, trivial child) and cache the verdict."""
    global _probe
    if _probe is None:
        try:
            r = subprocess.run(launcher_argv("read-only", [os.getcwd()], ["cmd", "/c", "exit", "0"]),
                               capture_output=True, timeout=timeout_s)
            err = r.stderr.decode("utf-8", "replace").strip()
            _probe = (r.returncode == 0, err or f"exit {r.returncode}")
        except Exception as exc:  # noqa: BLE001
            _probe = (False, f"{type(exc).__name__}: {exc}")
    return _probe


class WindowsRestrictedBackend:
    name = "windows-restricted"
    enforcement = "partial"

    def available(self) -> bool:
        if not (sys.platform.startswith("win") and shutil.which("icacls") is not None):
            return False
        return self_probe()[0]

    def confine(self, argv: Sequence[str], policy: SandboxPolicy) -> ConfinedArgv:
        launcher = launcher_argv(policy.mode, (policy.workspace_root, *policy.extra_writable_roots), argv)
        return ConfinedArgv(launcher, "partial", DENIALS, RUNNER_RULES, self.name, denial_in_stdout=True)
