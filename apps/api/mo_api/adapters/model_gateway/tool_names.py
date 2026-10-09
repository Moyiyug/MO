"""Provider-safe function tool names (GW tool-calling).

OpenAI-compatible providers such as DeepSeek only accept function names that
match ``^[a-zA-Z0-9_-]+$`` (max 64 chars). MO's typed tools use dotted names
such as ``task_manage.create_task``. This module encodes registered names for
the wire and maps provider replies back to the registered names.
"""

from __future__ import annotations

import copy
import hashlib
import re
from typing import Any

PROVIDER_TOOL_NAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
_INVALID = re.compile(r"[^a-zA-Z0-9_-]")
_MAX_LEN = 64


def _base_provider_name(name: str) -> str:
    if PROVIDER_TOOL_NAME_PATTERN.match(name):
        return name
    encoded = _INVALID.sub("__", name) or "tool"
    if len(encoded) > _MAX_LEN:
        digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:8]
        encoded = f"{encoded[: _MAX_LEN - 9]}_{digest}"
    return encoded


class ToolNameMap:
    """Bidirectional mapping between registered and provider tool names."""

    def __init__(self, names: list[str]) -> None:
        self._to_provider: dict[str, str] = {}
        self._to_registered: dict[str, str] = {}
        for name in names:
            self._add(name)

    def _add(self, name: str) -> str:
        existing = self._to_provider.get(name)
        if existing is not None:
            return existing
        candidate = _base_provider_name(name)
        if candidate in self._to_registered and self._to_registered[candidate] != name:
            digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:8]
            candidate = f"{candidate[: _MAX_LEN - 9]}_{digest}"
        self._to_provider[name] = candidate
        self._to_registered[candidate] = name
        return candidate

    def to_provider(self, name: str) -> str:
        return self._add(name)

    def to_registered(self, provider_name: str) -> str:
        return self._to_registered.get(provider_name, provider_name)

    def encode_tools(self, provider_tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
        encoded: list[dict[str, Any]] = []
        for tool in provider_tools:
            item = copy.deepcopy(tool)
            function = item.get("function")
            if isinstance(function, dict) and isinstance(function.get("name"), str):
                function["name"] = self.to_provider(function["name"])
            encoded.append(item)
        return encoded

    def encode_messages(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Rewrite tool names inside prior assistant tool_calls / tool messages."""
        encoded: list[dict[str, Any]] = []
        for message in messages:
            if not isinstance(message, dict):
                encoded.append(message)
                continue
            needs_copy = bool(message.get("tool_calls")) or (
                message.get("role") == "tool" and isinstance(message.get("name"), str)
            )
            if not needs_copy:
                encoded.append(message)
                continue
            item = copy.deepcopy(message)
            for call in item.get("tool_calls") or []:
                function = call.get("function") if isinstance(call, dict) else None
                if isinstance(function, dict) and isinstance(function.get("name"), str):
                    function["name"] = self.to_provider(function["name"])
            if item.get("role") == "tool" and isinstance(item.get("name"), str):
                item["name"] = self.to_provider(item["name"])
            encoded.append(item)
        return encoded
