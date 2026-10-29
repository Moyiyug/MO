"""Business-turn history compaction (replaces ``history_window_start`` on the kernel path).

dsh compaction-basic, applied to the stored conversation instead of an in-memory loop:

* checked at the step boundary before a turn's first request (within a turn only tool
  results grow and the legacy window never cut inside the current turn either);
* the cut is always on a stored *user* message at or before the current one, keeping a
  verbatim tail of ``retain`` tokens; tool results in the span are pruned head/tail before
  summarizing; a previous summary is folded into the next one (rolling);
* the result is a ledger record ``{cut_message_id, summary}`` written as
  ``compaction/start → compaction/summary → compaction/end`` (scope ``business``) on the
  JSONL log. Stored messages are immutable, so the request stays an append-extension of the
  previous one until the next compaction moves the cut (prefix cache);
* any failure (empty/oversized summary, provider error) leaves the ledger unchanged and the
  turn falls back to the legacy deterministic projection.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from ..hooks import Event, HookBus
from ..session.store import SessionStore
from .compaction import PRUNE_NOTE, SUMMARY_INSTRUCTION, SUMMARY_PREFIX, CompactionPolicy, estimate_tokens

Summarize = Callable[[list[dict[str, Any]]], Awaitable[str]]


@dataclass(frozen=True)
class LedgerEntry:
    cut_message_id: str
    summary: str


def _role(message: Any) -> str:
    return str(getattr(message.role, "value", message.role))


def _size(message: Any) -> int:
    return estimate_tokens(message.content or "") + 4


class HistoryCompactor:
    def __init__(self, hooks: HookBus, store: SessionStore | None = None,
                 policy: CompactionPolicy | None = None) -> None:
        self.hooks = hooks
        self.store = store or SessionStore()
        self.policy = policy or CompactionPolicy()

    # ---- ledger -------------------------------------------------------------------------
    def ledger(self, session_id: str) -> LedgerEntry | None:
        last = None
        try:
            for ev in self.store.read(session_id):
                p = ev.get("payload") or {}
                if ev.get("type") == "compaction/end" and p.get("scope") == "business" and p.get("ok"):
                    last = LedgerEntry(p["cut_message_id"], p["summary"])
        except ValueError:
            return None
        return last

    def projection(self, session_id: str, db_messages: list[Any], current_user_id: str | None) -> tuple[int, str] | None:
        entry = self.ledger(session_id)
        if entry is None:
            return None
        ids = [m.id for m in db_messages]
        if entry.cut_message_id not in ids:
            return None
        start = ids.index(entry.cut_message_id)
        if current_user_id in ids and start > ids.index(current_user_id):
            return None
        return start, SUMMARY_PREFIX + entry.summary

    def history(self, session_id: str) -> list[dict[str, Any]]:
        """Every successful business compaction (for the chat's 查看摘要 dividers)."""
        out: list[dict[str, Any]] = []
        try:
            for ev in self.store.read(session_id):
                p = ev.get("payload") or {}
                if ev.get("type") == "compaction/end" and p.get("scope") == "business" and p.get("ok"):
                    out.append({"cut_message_id": p["cut_message_id"], "summary": p["summary"],
                                "manual": bool(p.get("manual")), "at": ev.get("ts"),
                                "pressure_before": p.get("pressure_before"), "pressure_after": p.get("pressure_after")})
        except ValueError:
            return []
        return out

    # ---- compaction ---------------------------------------------------------------------
    def select_cut(self, db_messages: list[Any], start: int, current_user_id: str | None) -> int:
        ids = [m.id for m in db_messages]
        limit = ids.index(current_user_id) if current_user_id in ids else len(db_messages) - 1
        kept, cut = 0, 0
        for index in range(len(db_messages) - 1, start, -1):
            kept += _size(db_messages[index])
            if kept >= self.policy.retain:
                cut = index
                break
        if not cut:
            return 0
        # never split a turn: move forward to the next user message, never past the current one
        while cut <= limit and _role(db_messages[cut]) != "user":
            cut += 1
        if cut > limit or _role(db_messages[cut]) != "user":
            cut = max((i for i in range(start + 1, limit + 1) if _role(db_messages[i]) == "user"), default=0)
        return cut if cut > start else 0

    def _span_messages(self, previous: str | None, span: list[Any]) -> list[dict[str, Any]]:
        p = self.policy
        out: list[dict[str, Any]] = []
        if previous:
            out.append({"role": "user", "content": SUMMARY_PREFIX + previous})
        for m in span:
            text = m.content or ""
            if _role(m) == "tool" and len(text) > p.prune_threshold_chars:
                dropped = len(text) - p.prune_head_chars - p.prune_tail_chars
                text = text[:p.prune_head_chars] + PRUNE_NOTE.format(dropped=dropped) + text[-p.prune_tail_chars:]
            role = _role(m)
            out.append({"role": role if role in ("user", "assistant") else "user",
                        "content": text if role in ("user", "assistant") else f"[{role}] {text}"})
        out.append({"role": "user", "content": SUMMARY_INSTRUCTION})
        return out

    async def maybe_compact(self, session_id: str, db_messages: list[Any], current_user_id: str | None,
                            summarize: Summarize, flush: Callable[[list[Any]], Awaitable[None]] | None = None,
                            *, force: bool = False) -> bool:
        """``force`` (manual /compact): skip the threshold and keep only the latest turn
        verbatim (the cut is the last stored user message after the previous cut)."""
        entry = self.ledger(session_id)
        ids = [m.id for m in db_messages]
        start = ids.index(entry.cut_message_id) if entry and entry.cut_message_id in ids else 0
        previous = entry.summary if entry and start else None
        pressure = sum(_size(m) for m in db_messages[start:]) + (estimate_tokens(previous) if previous else 0)
        if not force and pressure < self.policy.threshold:
            return False
        if force:
            cut = max((i for i in range(start + 1, len(db_messages)) if _role(db_messages[i]) == "user"), default=0)
        else:
            cut = self.select_cut(db_messages, start, current_user_id)
        if not cut:
            return False
        span = db_messages[start:cut]
        if flush is not None:
            try:
                await flush(span)
            except Exception:  # noqa: BLE001 - flush is best effort
                pass
        await self.hooks.emit(Event("compaction/start", {"scope": "business", "pressure": pressure, "manual": force,
                                                         "threshold": self.policy.threshold,
                                                         "from_message_id": ids[start], "cut_message_id": ids[cut]},
                                    session_id))
        try:
            summary = (await summarize(self._span_messages(previous, span))).strip()
            span_tokens = sum(_size(m) for m in span) + (estimate_tokens(previous) if previous else 0)
            if not summary:
                raise ValueError("empty summary")
            if estimate_tokens(summary) >= span_tokens and not force:
                raise ValueError("summary does not shrink the span")
        except Exception as exc:  # noqa: BLE001 - fail safe: legacy projection this turn
            await self.hooks.emit(Event("compaction/end", {"scope": "business", "ok": False,
                                                           "error": f"{type(exc).__name__}: {exc}"[:300]}, session_id))
            return False
        await self.hooks.emit(Event("compaction/summary", {"scope": "business", "chars": len(summary)}, session_id))
        await self.hooks.emit(Event("compaction/end", {"scope": "business", "ok": True, "cut_message_id": ids[cut],
                                                       "covers_messages": cut, "summary": summary, "manual": force,
                                                       "pressure_before": pressure,
                                                       "pressure_after": pressure - span_tokens + estimate_tokens(summary)},
                                    session_id))
        return True
