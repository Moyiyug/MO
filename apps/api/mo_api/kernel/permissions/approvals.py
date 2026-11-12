"""Fail-closed approvals (dsh user-approval semantics, reimplemented).

Outcomes are a closed set; only ``allowed-once`` opens the gate, and only for the asked
action. Per-session policy ``ask`` dispatches to answerers (first owner answers; none →
``unavailable``), ``never`` rejects deterministically before any answerer runs. Every ask
emits ``approval/asked`` then ``approval/decided`` (log-only audit; not model-visible).
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Literal

from ..hooks import Event, HookBus

ApprovalOutcome = Literal["allowed-once", "rejected", "cancelled", "unavailable"]
ApprovalPolicy = Literal["ask", "never"]
OUTCOMES = frozenset({"allowed-once", "rejected", "cancelled", "unavailable"})


@dataclass(frozen=True)
class ApprovalRequest:
    session_id: str
    tool_name: str
    call_id: str | None = None
    reason: str = ""
    kind: str = "tool"  # tool | escalation | network
    detail: dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)


# An answerer returns an outcome when it owns the request, or None to pass it on.
Answerer = Callable[[ApprovalRequest], Awaitable[str | None]]


class ApprovalService:
    def __init__(self, hooks: HookBus, *, default_policy: ApprovalPolicy = "ask") -> None:
        self.hooks = hooks
        self.default_policy = default_policy
        self._policy: dict[str, ApprovalPolicy] = {}
        self._answerers: list[Answerer] = []

    def add_answerer(self, answerer: Answerer, *, prepend: bool = False) -> None:
        if prepend:
            self._answerers.insert(0, answerer)
        else:
            self._answerers.append(answerer)

    def policy(self, session_id: str) -> ApprovalPolicy:
        return self._policy.get(session_id, self.default_policy)

    async def set_policy(self, session_id: str, policy: ApprovalPolicy) -> None:
        if policy not in ("ask", "never"):
            raise ValueError(policy)
        self._policy[session_id] = policy
        await self.hooks.emit(Event("approval/decided", {"policy_set": policy}, session_id))

    async def request(self, req: ApprovalRequest, *, cancel: asyncio.Event | None = None) -> ApprovalOutcome:
        await self.hooks.emit(Event("approval/asked", {
            "approval_id": req.id, "tool": req.tool_name, "call_id": req.call_id,
            "kind": req.kind, "reason": req.reason, "detail": req.detail}, req.session_id))
        try:
            outcome = await self._decide(req, cancel)
        except asyncio.CancelledError:
            await self.hooks.emit(Event("approval/decided", {"approval_id": req.id, "outcome": "cancelled"}, req.session_id))
            raise
        await self.hooks.emit(Event("approval/decided", {
            "approval_id": req.id, "outcome": outcome}, req.session_id))
        return outcome

    async def _decide(self, req: ApprovalRequest, cancel: asyncio.Event | None) -> ApprovalOutcome:
        if self.policy(req.session_id) == "never":
            return "rejected"
        if cancel is not None and cancel.is_set():
            return "cancelled"
        for answerer in list(self._answerers):
            try:
                coro = answerer(req)
                if cancel is not None:
                    task = asyncio.ensure_future(coro)
                    waiter = asyncio.ensure_future(cancel.wait())
                    try:
                        done, _ = await asyncio.wait({task, waiter}, return_when=asyncio.FIRST_COMPLETED)
                        if task not in done:
                            return "cancelled"
                        answer = task.result()
                    finally:
                        if not task.done():
                            task.cancel()
                        waiter.cancel()
                        await asyncio.gather(task, waiter, return_exceptions=True)
                else:
                    answer = await coro
            except Exception:  # noqa: BLE001 - throwing answerer fails closed
                return "unavailable"
            if answer is None:
                continue
            return answer if answer in OUTCOMES else "unavailable"  # type: ignore[return-value]
        return "unavailable"
