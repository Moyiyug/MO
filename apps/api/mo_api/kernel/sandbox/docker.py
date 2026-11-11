"""Optional Docker backend: used only when a Docker daemon is reachable. Workspace is
bind-mounted at the same path; the image is built from infra/sandbox/Dockerfile on first
use (``mo-sandbox:latest``)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Sequence

from .policy import SandboxPolicy
from .seam import ConfinedArgv, RunnerFailureRule

IMAGE = os.environ.get("MO_SANDBOX_IMAGE", "mo-sandbox:latest")
DENIALS = ("read-only file system", "permission denied")
RUNNER_RULES = (RunnerFailureRule(fatal_signatures=("docker: ", "error response from daemon",
                                                    "cannot connect to the docker daemon"),
                                  allowed_exit_codes=(125, 126, 127)),)
DOCKERFILE = Path(__file__).resolve().parents[5] / "infra" / "sandbox" / "Dockerfile"


class DockerBackend:
    name = "docker"
    enforcement = "full"

    def __init__(self, binary: str | None = None) -> None:
        self.binary = binary or shutil.which("docker")

    def available(self) -> bool:
        if not self.binary:
            return False
        return subprocess.run([self.binary, "info"], capture_output=True, timeout=10).returncode == 0

    def ensure_image(self) -> None:
        have = subprocess.run([self.binary, "image", "inspect", IMAGE], capture_output=True)
        if have.returncode != 0 and DOCKERFILE.exists():
            subprocess.run([self.binary, "build", "-t", IMAGE, str(DOCKERFILE.parent)], check=True)

    def confine(self, argv: Sequence[str], policy: SandboxPolicy) -> ConfinedArgv:
        root = os.path.realpath(policy.workspace_root)
        rw = "rw" if policy.mode == "workspace-write" else "ro"
        args = [self.binary or "docker", "run", "--rm", "-i", "--read-only", "--tmpfs", "/tmp",
                "-v", f"{root}:{root}:{rw}", "-w", os.path.realpath(policy.execution_cwd or root)]
        for extra in policy.extra_writable_roots if policy.mode == "workspace-write" else ():
            real = os.path.realpath(extra)
            args += ["-v", f"{real}:{real}:rw"]
        return ConfinedArgv([*args, IMAGE, *argv], "full", DENIALS, RUNNER_RULES, self.name)
