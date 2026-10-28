"""DB ↔ JSONL reconciliation (plan task 3.5). The DB stays the UI's source of truth; the
JSONL log is the kernel's audit trail. For each turn of a conversation:

* every JSONL ``tool/after`` must match a DB tool call with the same name and outcome
  (ok ⇔ ``completed``) — an unmatched JSONL call is ``extra_in_jsonl``;
* every DB ``completed`` call must appear in the JSONL log — else ``missing_in_jsonl``;
* DB ``failed`` calls without a JSONL counterpart were refused before invocation (guards,
  validation, repeats): reported as ``refused_before_invoke`` (informational, not a mismatch);
* a turn on the kernel path must have ``session/start`` (``no_session_start``).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterable

from .trace import trace


@dataclass
class TurnReport:
    turn_id: str
    missing_in_jsonl: list[str] = field(default_factory=list)
    extra_in_jsonl: list[str] = field(default_factory=list)
    refused_before_invoke: list[str] = field(default_factory=list)

    @property
    def consistent(self) -> bool:
        return not self.missing_in_jsonl and not self.extra_in_jsonl


@dataclass
class Report:
    session_id: str
    turns: list[TurnReport] = field(default_factory=list)
    no_session_start: list[str] = field(default_factory=list)

    @property
    def consistent(self) -> bool:
        return all(t.consistent for t in self.turns) and not self.no_session_start

    def to_dict(self) -> dict[str, Any]:
        return {"session_id": self.session_id, "consistent": self.consistent,
                "no_session_start": self.no_session_start,
                "turns": [{"turn_id": t.turn_id, "consistent": t.consistent, "missing_in_jsonl": t.missing_in_jsonl,
                           "extra_in_jsonl": t.extra_in_jsonl, "refused_before_invoke": t.refused_before_invoke}
                          for t in self.turns]}


def _status(call: Any) -> str:
    return str(getattr(call.status, "value", call.status))


def reconcile(session_id: str, db_turns: list[tuple[str, list[Any]]], events: Iterable[dict[str, Any]],
              *, kernel_turns: set[str] | None = None) -> Report:
    """``db_turns``: [(turn_id, [tool call records])]; ``kernel_turns``: turns expected on the
    kernel path (default: those that have any JSONL event)."""
    events = list(events)
    started = {(e.get("payload") or {}).get("turn_id") for e in events if e.get("type") == "session/start"}
    seen_turns = {(e.get("payload") or {}).get("turn_id") for e in events} - {None}
    steps = trace(events)
    report = Report(session_id)
    for turn_id, calls in db_turns:
        if turn_id not in seen_turns and (kernel_turns is None or turn_id not in kernel_turns):
            continue
        if turn_id not in started:
            report.no_session_start.append(turn_id)
        tr = TurnReport(turn_id)
        jsonl = Counter((s.tool, bool(s.ok)) for s in steps if s.turn_id == turn_id and s.ok is not None)
        for call in calls:
            name = f"{call.tool_name}@{call.tool_version}"
            status = _status(call)
            if status not in ("completed", "failed"):
                continue
            key = (name, status == "completed")
            if jsonl[key] > 0:
                jsonl[key] -= 1
            elif status == "completed":
                tr.missing_in_jsonl.append(name)
            else:
                tr.refused_before_invoke.append(f"{name}:{getattr(call, 'error_code', None)}")
        tr.extra_in_jsonl = [f"{n}:{'ok' if ok else 'failed'}" for (n, ok), c in jsonl.items() for _ in range(c)]
        report.turns.append(tr)
    return report


def reconcile_conversation(repository: Any, store: Any, conversation_id: str) -> Report:
    turns = repository.list_conversation_turns(conversation_id)
    db_turns = [(t.id, list(repository.list_tool_calls_for_turn(t.id))) for t in turns]
    return reconcile(conversation_id, db_turns, store.read(conversation_id))
