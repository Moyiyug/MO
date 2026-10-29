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
    # Only lines naming the launcher itself: a bare "can't open file" also matches the *child's*
    # own errors (python script.py, uv exits 2), which turned ordinary command failures into
    # SANDBOX_RUNNER_FAILED ToolErrors that hid stderr and bypassed the repeat guard.
    RunnerFailureRule(fatal_signatures=("win_launch.py': [errno", "win_launch.py\": [errno",
                                        "No module named 'mo_api"),
                      allowed_exit_codes=(1, 2)),
)

_probe: tuple[bool, str] | None = None


def launcher_argv(mode: str, roots: Sequence[str], argv: Sequence[str]) -> list[str]:
    return [sys.executable, "-I", LAUNCHER, mode, *roots, "--", *argv]


def probe_argv(root: str, shell_argv_prefix: Sequence[str] | None) -> list[str]:
    """What the real tool does: the selected shell, workspace-write, writing one file. The old
    probe ran ``cmd /c exit 0`` read-only, which passed on hosts where every real (PowerShell,
    labelled-root) command then failed (Windows 11 pygcn run: even `test shell` failed)."""
    if shell_argv_prefix:
        *head, prelude = shell_argv_prefix
        child = [*head, prelude + "Set-Content -LiteralPath probe.txt -Value ok; exit 0"]
    else:
        child = ["cmd", "/c", "echo ok> probe.txt"]
    return launcher_argv("workspace-write", [root], child)


def _decode(data: bytes | None) -> str:
    """icacls / launcher text on zh-CN Windows is OEM/ANSI (cp936), not UTF-8."""
    from .platform import decode_output

    return " ".join(decode_output(data or b"", "windows", None).split())


_labelable: dict[str, tuple[bool, str]] = {}


def root_labelable(root: str, run=subprocess.run) -> tuple[bool, str]:
    """Can *this* token set a Low mandatory label under ``root``? Creates ``root`` if needed,
    labels a fresh child dir with the same icacls call the launcher uses, then removes it.
    (The old probe labelled a %TEMP% dir, where the user has Full control, and reported the
    backend available while every real workspace on D: failed with 拒绝访问.)"""
    key = os.path.normcase(os.path.abspath(root))
    if key in _labelable:
        return _labelable[key]
    import shutil as _sh
    import uuid

    probe = os.path.join(root, f".mo-label-probe-{uuid.uuid4().hex[:8]}")
    try:
        os.makedirs(probe, exist_ok=True)
    except OSError as exc:
        res = (False, f"cannot create {root}: {exc}")
    else:
        try:
            r = run(["icacls", probe, "/setintegritylevel", "(OI)(CI)low"], capture_output=True, timeout=30)
            detail = " ".join(x for x in (_decode(r.stderr), _decode(r.stdout)) if x)
            res = (r.returncode == 0, "ok" if r.returncode == 0 else f"icacls exit {r.returncode}: {detail}".strip())
        except Exception as exc:  # noqa: BLE001
            res = (False, f"{type(exc).__name__}: {exc}")
        finally:
            _sh.rmtree(probe, ignore_errors=True)
    _labelable[key] = res
    return res


def reset_probe() -> None:
    global _probe
    _probe = None
    _labelable.clear()


def _probe_root() -> str | None:
    try:
        from ..workspace_root import effective_root

        root = effective_root()
        return str(root) if root else None
    except Exception:  # noqa: BLE001
        return None


def self_probe(timeout_s: float = 30.0, run=subprocess.run, shell=None, root: str | None = None) -> tuple[bool, str]:
    """Run the launcher once like a real call and cache the verdict (with stderr for the UI).
    Probes inside the *effective workspace root* (a fresh subdirectory, removed afterwards),
    falling back to a temp dir only when no root is configured at all."""
    global _probe
    if _probe is None:
        import shutil as _sh
        import tempfile
        import uuid

        if shell is None:
            from .platform import select_shell
            spec = select_shell("windows")
            shell = spec.argv_prefix if spec else None
        base = root if root is not None else _probe_root()
        try:
            if base:
                os.makedirs(base, exist_ok=True)
                d = os.path.join(base, f".mo-probe-{uuid.uuid4().hex[:8]}")
                os.makedirs(d)
            else:
                d = tempfile.mkdtemp(prefix="mo-probe-")
            try:
                r = run(probe_argv(d, shell), capture_output=True, timeout=timeout_s, cwd=d)
                err = _decode(r.stderr)
                wrote = os.path.exists(os.path.join(d, "probe.txt"))
                ok = r.returncode == 0 and wrote
                _probe = (ok, err or (f"exit {r.returncode}" + ("" if wrote else ", probe file not written")))
            finally:
                _sh.rmtree(d, ignore_errors=True)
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
