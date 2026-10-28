"""Export the tool-call trace of a JSONL session: ``(step, tool, args summary, files, symbols)``
(plan §2.5 / task 3.4). Works for both event shapes on the bus:

* kernel loop: ``tool/before {tool, call_id, arguments}`` + ``tool/after {message: tool msg}``
* business adapter (AuditedRegistry): ``tool/before {tool, arguments, turn_id}`` +
  ``tool/after {tool, ok, error_code, ms, turn_id}``
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable

_PATH_KEYS = ("path", "file", "file_path", "filename", "paths", "files")
_SYMBOL_KEYS = ("symbol", "symbols", "function", "class_name", "name")
_FILE_RE = re.compile(r"(?<![\w/.-])((?:[\w.-]+/)*[\w.-]+\.(?:py|ts|tsx|js|jsx|go|rs|java|c|cc|cpp|h|hpp|md|yaml|yml|toml|json|sh|ipynb))\b")


@dataclass
class TraceStep:
    step: int
    tool: str
    args: str
    files: list[str] = field(default_factory=list)
    symbols: list[str] = field(default_factory=list)
    ok: bool | None = None
    error_code: str | None = None
    ms: int | None = None
    turn_id: str | None = None
    call_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value if isinstance(v, (str, int))]
    return [str(value)]


def _summary(arguments: Any, limit: int = 160) -> str:
    if not isinstance(arguments, dict):
        return str(arguments)[:limit]
    parts = []
    for key, value in arguments.items():
        if key == "idempotency_key":
            continue
        text = json.dumps(value, ensure_ascii=False, default=str)
        parts.append(f"{key}={text[:60]}")
    return ", ".join(parts)[:limit]


def _files_symbols(arguments: Any) -> tuple[list[str], list[str]]:
    files: list[str] = []
    symbols: list[str] = []
    if isinstance(arguments, dict):
        for key in _PATH_KEYS:
            files += _as_list(arguments.get(key))
        for key in _SYMBOL_KEYS:
            symbols += _as_list(arguments.get(key))
        for value in arguments.values():
            if isinstance(value, str):
                files += _FILE_RE.findall(value)
    return list(dict.fromkeys(f for f in files if f and not any(c in f for c in "*?["))), list(dict.fromkeys(s for s in symbols if s))


def _error_code(message: dict[str, Any]) -> str | None:
    try:
        body = json.loads(message.get("content") or "")
    except (TypeError, ValueError):
        return None
    err = body.get("error") if isinstance(body, dict) else None
    return err.get("code") if isinstance(err, dict) else None


def trace(events: Iterable[dict[str, Any]]) -> list[TraceStep]:
    steps: list[TraceStep] = []
    by_call: dict[str, TraceStep] = {}
    open_business: list[TraceStep] = []
    for ev in events:
        kind, p = ev.get("type"), ev.get("payload") or {}
        if kind == "tool/before":
            files, symbols = _files_symbols(p.get("arguments"))
            step = TraceStep(len(steps) + 1, str(p.get("tool") or "?"), _summary(p.get("arguments")),
                             files, symbols, turn_id=p.get("turn_id"), call_id=p.get("call_id"))
            steps.append(step)
            if step.call_id:
                by_call[step.call_id] = step
            else:
                open_business.append(step)
        elif kind == "tool/after":
            msg = p.get("message") if isinstance(p.get("message"), dict) else None
            if msg is not None and msg.get("tool_call_id") in by_call:
                step = by_call.pop(msg["tool_call_id"])
                step.error_code = _error_code(msg)
                step.ok = step.error_code is None
            else:
                match = next((s for s in open_business if s.tool == p.get("tool")), None)
                if match is not None:
                    open_business.remove(match)
                    match.ok, match.error_code, match.ms = bool(p.get("ok")), p.get("error_code"), p.get("ms")
    return steps
