"""Hook bus: every loop step publishes typed events (dsh: session events + listeners).

Listeners may observe events; ``before_tool`` listeners may veto a call by returning a
string (the refusal reason). Listener errors never break the loop; they are counted and
re-published as ``hook/error`` so a broken subscriber cannot open a gate.
"""

from __future__ import annotations

import inspect
import logging
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

_LOG = logging.getLogger(__name__)

EVENT_TYPES = frozenset({
    "session/start", "session/end", "user/message", "assistant/message", "request/start",
    "request/usage", "tool/before", "tool/after", "tool/spill", "compaction/start",
    "compaction/summary", "compaction/end", "approval/asked", "approval/decided",
    "sandbox/result", "loop/cancel", "loop/interject", "loop/limit", "subagent/start",
    "subagent/end", "hook/error", "todo/update", "sandbox/configured",
})


@dataclass(frozen=True)
class Event:
    type: str
    payload: dict[str, Any] = field(default_factory=dict)
    session_id: str | None = None
    ts: float = field(default_factory=time.time)


Listener = Callable[[Event], Any | Awaitable[Any]]


class HookBus:
    def __init__(self) -> None:
        self._listeners: dict[str, list[Listener]] = defaultdict(list)
        self.errors = 0

    def on(self, event_type: str, listener: Listener) -> Callable[[], None]:
        if event_type != "*" and event_type not in EVENT_TYPES:
            raise ValueError(f"unknown event type: {event_type}")
        self._listeners[event_type].append(listener)

        def dispose() -> None:
            if listener in self._listeners[event_type]:
                self._listeners[event_type].remove(listener)

        return dispose

    def handlers(self, event_type: str) -> list[Listener]:
        return list(self._listeners.get(event_type, ()))

    async def emit(self, event: Event) -> list[Any]:
        results: list[Any] = []
        for listener in [*self._listeners.get(event.type, ()), *self._listeners.get("*", ())]:
            try:
                value = listener(event)
                if inspect.isawaitable(value):
                    value = await value
                results.append(value)
            except Exception:  # noqa: BLE001 - subscribers must not break the loop
                self.errors += 1
                _LOG.exception("hook listener failed for %s", event.type)
                if event.type != "hook/error":
                    await self.emit(Event("hook/error", {"for": event.type}, event.session_id))
        return results

    async def veto(self, event: Event) -> str | None:
        """First non-empty string returned by a listener is a refusal reason."""
        for value in await self.emit(event):
            if isinstance(value, str) and value:
                return value
        return None
