"""Wire sandbox + approvals + gate into one session.

No usable sandbox backend → the session is forced to ``read-only`` and bash fails closed
(dsh: no fallback to unconfined execution)."""

from __future__ import annotations

from typing import Any

from ..hooks import Event, HookBus
from ..sandbox.policy import SessionSandboxState
from ..sandbox.seam import SandboxProvider, default_provider
from .approvals import ApprovalService
from .gate import PermissionGate
from .tiers import PRESETS, PermissionTable


async def configure_session(session: Any, hooks: HookBus, *, preset: str = "workspace-write",
                            provider: SandboxProvider | None = None,
                            approvals: ApprovalService | None = None,
                            table: PermissionTable | None = None) -> PermissionGate:
    mode, policy = PRESETS[preset]
    provider = provider or default_provider()
    if mode != "danger-full-access" and not provider.available:
        mode = "read-only"
    approvals = approvals or ApprovalService(hooks)
    await approvals.set_policy(session.id, policy)
    session.services.update(sandbox_state=SessionSandboxState(mode, session.workspace),
                            sandbox_provider=provider, approvals=approvals)
    await hooks.emit(Event("sandbox/configured", {
        "preset": preset, "mode": mode, "backend": provider.describe()["backend"],
        "available": provider.available, "approval_policy": policy}, session.id))
    return PermissionGate(approvals, table)
