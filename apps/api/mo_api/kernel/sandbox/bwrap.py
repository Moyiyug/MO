"""Linux backend: bubblewrap mount namespace with a read-only root and writable binds.

Landlock is probed only to report kernel support; file effects are enforced by bwrap's
read-only bind of ``/`` plus explicit writable binds, which is ``full`` for the promised
file effects (writes outside the granted roots fail with EROFS).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from typing import Sequence

from .policy import SandboxPolicy
from .seam import ConfinedArgv, RunnerFailureRule

DENIALS = ("read-only file system", "permission denied", "operation not permitted")
RUNNER_RULES = (
    RunnerFailureRule(fatal_signatures=("bwrap: ",), informational_lines=()),
)


def landlock_supported() -> bool:
    try:
        with open("/sys/kernel/security/lsm", encoding="utf-8") as fh:
            return "landlock" in fh.read()
    except OSError:
        return False


class BwrapBackend:
    name = "bwrap"
    enforcement = "full"

    def __init__(self, binary: str | None = None) -> None:
        self.binary = binary or shutil.which("bwrap")

    def available(self) -> bool:
        if not self.binary:
            return False
        probe = subprocess.run([self.binary, "--ro-bind", "/", "/", "--dev", "/dev", "--", "true"],
                               capture_output=True, timeout=10)
        return probe.returncode == 0

    def confine(self, argv: Sequence[str], policy: SandboxPolicy) -> ConfinedArgv:
        assert self.binary
        tmp = os.path.join(tempfile.gettempdir(), f"mo-sbx-{policy.session_id or 'adhoc'}")
        os.makedirs(tmp, exist_ok=True)
        args = [self.binary, "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
                "--unshare-pid", "--die-with-parent", "--new-session"]
        if policy.mode == "workspace-write":
            # /tmp first so roots living under /tmp are bound on top of it
            args += ["--bind", tmp, "/tmp"]
            for root in (policy.workspace_root, *policy.extra_writable_roots):
                real = os.path.realpath(root)
                args += ["--bind", real, real]
        # read-only: the ro root already covers /tmp
        args += ["--chdir", os.path.realpath(policy.execution_cwd or policy.workspace_root), "--"]
        return ConfinedArgv(args + list(argv), "full", DENIALS, RUNNER_RULES, self.name,
                            {"TMPDIR": "/tmp"})
