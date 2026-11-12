"""Turn control: cancellation, interjection (steering) and idle waiting (dsh agent lifecycle)."""

from __future__ import annotations

import asyncio
from collections import deque


class Cancelled(Exception):
    """Raised inside the loop when its CancelToken fires."""


class CancelToken:
    def __init__(self) -> None:
        self._event = asyncio.Event()
        self.reason: str | None = None

    def cancel(self, reason: str = "user") -> None:
        if not self._event.is_set():
            self.reason = reason
            self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        if self.cancelled:
            raise Cancelled(self.reason or "cancelled")

    async def wait(self) -> None:
        await self._event.wait()

    async def race(self, awaitable):
        """Await ``awaitable`` unless cancellation fires first (then cancel it and raise)."""
        task = asyncio.ensure_future(awaitable)
        if self.cancelled:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            self.raise_if_cancelled()
        waiter = asyncio.ensure_future(self._event.wait())
        try:
            done, _ = await asyncio.wait({task, waiter}, return_when=asyncio.FIRST_COMPLETED)
            if task in done:
                return task.result()
            raise Cancelled(self.reason or "cancelled")
        finally:
            if not task.done():
                task.cancel()
            waiter.cancel()
            await asyncio.gather(task, waiter, return_exceptions=True)


class TurnControl:
    """Shared by the loop and its owner (API layer, parent agent, tests)."""

    def __init__(self) -> None:
        self.token = CancelToken()
        self._interjections: deque[str] = deque()
        self._idle = asyncio.Event()
        self._idle.set()

    def interject(self, text: str) -> None:
        """Queue a user message; the loop appends it at the next step boundary."""
        if text.strip():
            self._interjections.append(text)

    def drain_interjections(self) -> list[str]:
        items = list(self._interjections)
        self._interjections.clear()
        return items

    def mark_busy(self) -> None:
        self._idle.clear()

    def mark_idle(self) -> None:
        self._idle.set()

    @property
    def idle(self) -> bool:
        return self._idle.is_set()

    async def wait_idle(self, timeout: float | None = None) -> bool:
        try:
            await asyncio.wait_for(self._idle.wait(), timeout)
            return True
        except asyncio.TimeoutError:
            return False
