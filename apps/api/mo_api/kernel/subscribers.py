"""Standard hook-bus subscribers: JSONL persistence and cache telemetry counters."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from .hooks import Event, HookBus
from .session.store import SessionStore


class SessionLogger:
    def __init__(self, store: SessionStore) -> None:
        self.store = store

    def __call__(self, event: Event) -> None:
        if event.session_id:
            self.store.append(event.session_id, event.type, event.payload, event.ts)


class CacheTelemetry:
    """Per-session token/cache counters (dsh treats per-step cache reads as the signal)."""

    def __init__(self) -> None:
        self.sessions: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        self.drift: dict[str, int] = defaultdict(int)

    def __call__(self, event: Event) -> None:
        sid = event.session_id or "-"
        if event.type == "request/usage":
            for key in ("prompt", "completion", "cache_hit", "cache_miss"):
                self.sessions[sid][key] += int(event.payload.get(key) or 0)
            self.sessions[sid]["requests"] += 1
        elif event.type == "request/start" and event.payload.get("tool_drift"):
            self.drift[sid] += 1

    def hit_rate(self, sid: str) -> float:
        s = self.sessions.get(sid) or {}
        total = s.get("cache_hit", 0) + s.get("cache_miss", 0)
        return s.get("cache_hit", 0) / total if total else 0.0


TELEMETRY = CacheTelemetry()


def attach_default_subscribers(bus: HookBus, store: SessionStore | None = None) -> dict[str, Any]:
    logger = SessionLogger(store or SessionStore())
    bus.on("*", logger)
    bus.on("request/usage", TELEMETRY)
    bus.on("request/start", TELEMETRY)
    return {"logger": logger, "telemetry": TELEMETRY}
