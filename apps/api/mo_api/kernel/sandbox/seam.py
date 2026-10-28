"""Sandbox provider seam: wrap an argv so it runs confined, or fail closed.

A backend returns a ``ConfinedArgv`` with the replacement argv, the enforcement it really
achieves (``full``/``partial``), its own denial dialect (stderr substrings produced when
confinement blocks an effect) and runner-failure rules (evidence that the runner itself
failed before the command ran). Silent unconfined passthrough is never allowed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, Sequence

from .policy import Enforcement, SandboxPolicy


class SandboxUnavailable(Exception):
    code = "SANDBOX_UNAVAILABLE"


@dataclass(frozen=True)
class RunnerFailureRule:
    fatal_signatures: tuple[str, ...]
    allowed_exit_codes: tuple[int, ...] | None = None
    informational_lines: tuple[str, ...] = ()


@dataclass(frozen=True)
class ConfinedArgv:
    argv: list[str]
    enforcement: Enforcement
    denial_signatures: tuple[str, ...]
    runner_failure_rules: tuple[RunnerFailureRule, ...] = ()
    backend: str = ""
    env: dict[str, str] = field(default_factory=dict)
    # Some runtimes report a blocked write on stdout (Python prints PermissionError there on
    # Windows), so a backend may opt in to scanning stdout for its denial dialect too.
    denial_in_stdout: bool = False


class Backend(Protocol):
    name: str

    def available(self) -> bool: ...

    def confine(self, argv: Sequence[str], policy: SandboxPolicy) -> ConfinedArgv: ...


class SandboxProvider:
    """Chooses the first available backend (probed once, cached) and fails closed."""

    def __init__(self, backends: Sequence[Backend]) -> None:
        self.backends = list(backends)
        self._chosen: Backend | None = None
        self._probed = False

    @property
    def backend(self) -> Backend | None:
        if not self._probed:
            self._probed = True
            self._chosen = next((b for b in self.backends if _safe_available(b)), None)
        return self._chosen

    @property
    def available(self) -> bool:
        return self.backend is not None

    def describe(self) -> dict:
        b = self.backend
        return {"backend": b.name if b else None, "available": b is not None,
                "candidates": [x.name for x in self.backends]}

    def confine(self, argv: Sequence[str], policy: SandboxPolicy) -> ConfinedArgv:
        if not policy.confined:
            raise ValueError("danger-full-access is not confined; spawn the original argv")
        policy.validate()
        backend = self.backend
        if backend is None:
            raise SandboxUnavailable("no usable sandbox backend on this host")
        return backend.confine(list(argv), policy)


def _safe_available(backend: Backend) -> bool:
    try:
        return bool(backend.available())
    except Exception:  # noqa: BLE001 - a crashing probe means unavailable
        return False


def default_provider() -> SandboxProvider:
    """Platform chain: native OS backend first, Docker only as an optional fallback."""
    import sys

    from .bwrap import BwrapBackend
    from .landlock import LandlockBackend
    from .docker import DockerBackend
    from .seatbelt import SeatbeltBackend
    from .windows import WindowsRestrictedBackend

    if sys.platform.startswith("linux"):
        chain: list[Backend] = [BwrapBackend(), LandlockBackend(), DockerBackend()]
    elif sys.platform == "darwin":
        chain = [SeatbeltBackend(), DockerBackend()]
    elif sys.platform.startswith("win"):
        chain = [WindowsRestrictedBackend(), DockerBackend()]
    else:
        chain = [DockerBackend()]
    return SandboxProvider(chain)
