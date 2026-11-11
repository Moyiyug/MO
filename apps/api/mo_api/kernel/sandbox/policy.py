"""File-effect sandbox policy, carried per call (dsh sandbox seam, reimplemented).

Modes govern file effects only: ``read-only`` denies writes except required sinks,
``workspace-write`` also allows the workspace root, explicit extra roots and a temp area,
``danger-full-access`` bypasses confinement (callers spawn the original argv).
Network is a separate policy (see permissions/network.py).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Literal

SandboxMode = Literal["read-only", "workspace-write", "danger-full-access"]
Enforcement = Literal["full", "partial"]
MODES: tuple[SandboxMode, ...] = ("read-only", "workspace-write", "danger-full-access")


def wider(a: SandboxMode, b: SandboxMode) -> bool:
    return MODES.index(a) > MODES.index(b)


@dataclass(frozen=True)
class SandboxPolicy:
    mode: SandboxMode
    workspace_root: str
    extra_writable_roots: tuple[str, ...] = ()
    session_id: str | None = None
    # Execution location is independent of the filesystem permission grant.
    execution_cwd: str | None = None

    @property
    def confined(self) -> bool:
        return self.mode != "danger-full-access"

    def validate(self) -> None:
        if not os.path.isabs(self.workspace_root):
            raise ValueError("workspace_root must be absolute")
        if self.execution_cwd is not None:
            root = os.path.normcase(os.path.realpath(self.workspace_root))
            cwd = os.path.normcase(os.path.realpath(self.execution_cwd))
            if not os.path.isabs(self.execution_cwd) or os.path.commonpath((root, cwd)) != root:
                raise ValueError("execution_cwd must resolve inside the workspace root")
        for root in self.extra_writable_roots:
            if not os.path.isabs(root) or os.path.islink(root) or not os.path.isdir(root):
                raise ValueError(f"extra writable root must be an existing real directory: {root}")


@dataclass
class SessionSandboxState:
    """Per-session mode; an approved escalation is a one-shot override, never stored here."""
    mode: SandboxMode = "workspace-write"
    workspace_root: str = field(default_factory=os.getcwd)
    extra_writable_roots: tuple[str, ...] = ()

    def resolve(self, session_id: str | None = None, override: SandboxMode | None = None) -> SandboxPolicy:
        return SandboxPolicy(override or self.mode, os.path.realpath(self.workspace_root),
                             self.extra_writable_roots, session_id)
