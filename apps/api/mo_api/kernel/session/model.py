"""In-memory agent session: immutable header (profile, tool set, system prompt) plus the
model-visible surface (messages). Persistence is a hook-bus subscriber (session/store.py)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..messages import Message
from ..tools.registry import ToolSet


@dataclass
class AgentSession:
    system_prompt: str
    toolset: ToolSet
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    profile: str = "adhoc"
    model: str | None = None
    workspace: str | None = None
    artifact_dir: Path | None = None
    messages: list[Message] = field(default_factory=list)
    services: dict[str, Any] = field(default_factory=dict)
    parent_id: str | None = None

    def header(self) -> dict[str, Any]:
        return {"session_id": self.id, "profile": self.profile, "model": self.model,
                "toolset_hash": self.toolset.hash, "tools": self.toolset.names(),
                "system_prompt": self.system_prompt, "workspace": self.workspace,
                "parent_id": self.parent_id}

    def request_messages(self, *, keep_reasoning: bool = True) -> list[dict[str, Any]]:
        return [{"role": "system", "content": self.system_prompt},
                *(m.to_provider(keep_reasoning=keep_reasoning) for m in self.messages)]

    def open_tool_calls(self) -> list[str]:
        """Tool-call ids of the last assistant message that have no tool result yet."""
        for index in range(len(self.messages) - 1, -1, -1):
            msg = self.messages[index]
            if msg.role == "assistant":
                answered = {m.tool_call_id for m in self.messages[index + 1:] if m.role == "tool"}
                return [c.id for c in msg.tool_calls if c.id not in answered]
        return []
