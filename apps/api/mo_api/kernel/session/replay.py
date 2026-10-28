"""Rebuild a session's message surface from its JSONL log (resume / audit)."""

from __future__ import annotations

from typing import Any, Iterable

from ..messages import Message

MESSAGE_EVENTS = {"user/message", "assistant/message", "tool/after"}


def replay(events: Iterable[dict[str, Any]]) -> list[Message]:
    surface: list[Message] = []
    for ev in events:
        kind, payload = ev.get("type"), ev.get("payload") or {}
        if kind in MESSAGE_EVENTS and isinstance(payload.get("message"), dict):
            surface.append(Message.from_json(payload["message"]))
        elif kind == "compaction/end" and payload.get("surface"):
            surface = [Message.from_json(m) for m in payload["surface"]]
    # A crash mid tool batch leaves open calls; close them so the history is valid.
    if surface and surface[-1].role in ("assistant", "tool"):
        answered = set()
        for index in range(len(surface) - 1, -1, -1):
            msg = surface[index]
            if msg.role == "tool":
                answered.add(msg.tool_call_id)
                continue
            if msg.role == "assistant" and msg.tool_calls:
                for call in msg.tool_calls:
                    if call.id not in answered:
                        surface.append(Message("tool", '{"error": {"code": "TOOL_INTERRUPTED", '
                                               '"message": "Not run: the session was interrupted"}}',
                                               tool_call_id=call.id))
            break
    return surface
