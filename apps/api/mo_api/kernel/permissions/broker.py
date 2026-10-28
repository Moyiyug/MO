"""UI approval broker: holds kernel approval requests until the user answers in the app.

An answerer for :class:`ApprovalService`. Each request becomes a pending entry the web
client lists (``GET /kernel/approvals``) and answers (``POST /kernel/approvals/{id}``).
Fail-closed: no answer within ``timeout`` → ``unavailable``; only ``allowed-once`` and
``rejected`` are accepted from the client (``cancelled`` comes from the turn's cancel).
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

from .approvals import ApprovalRequest

CLIENT_OUTCOMES = frozenset({"allowed-once", "rejected"})


@dataclass
class _Pending:
    req: ApprovalRequest
    future: asyncio.Future
    asked_at: float


class ApprovalBroker:
    def __init__(self, *, timeout: float = 300.0) -> None:
        self.timeout = timeout
        self._pending: dict[str, _Pending] = {}

    async def answer(self, req: ApprovalRequest) -> str | None:
        fut = asyncio.get_running_loop().create_future()
        self._pending[req.id] = _Pending(req, fut, time.time())
        try:
            return await asyncio.wait_for(asyncio.shield(fut), self.timeout)
        except asyncio.TimeoutError:
            return "unavailable"
        finally:
            self._pending.pop(req.id, None)

    def list(self, session_id: str | None = None) -> list[dict]:
        return [
            {"id": p.req.id, "session_id": p.req.session_id, "tool": p.req.tool_name,
             "call_id": p.req.call_id, "kind": p.req.kind, "reason": p.req.reason,
             "detail": p.req.detail, "asked_at": p.asked_at}
            for p in self._pending.values()
            if session_id is None or p.req.session_id == session_id
        ]

    def resolve(self, approval_id: str, outcome: str) -> bool:
        if outcome not in CLIENT_OUTCOMES:
            raise ValueError(outcome)
        p = self._pending.get(approval_id)
        if p is None or p.future.done():
            return False
        p.future.get_loop().call_soon_threadsafe(_set, p.future, outcome)
        return True


def _set(fut: asyncio.Future, outcome: str) -> None:
    if not fut.done():
        fut.set_result(outcome)


_broker: ApprovalBroker | None = None


def get_broker() -> ApprovalBroker:
    global _broker
    if _broker is None:
        _broker = ApprovalBroker()
    return _broker
