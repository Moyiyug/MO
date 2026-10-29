"""Unified tool specification (dsh: tool definition with a JSON-schema input).

``effect`` drives permissions: read tools run freely, write/exec/network/cost tools go
through the permission tier and, for exec, the sandbox seam.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Literal

from pydantic import BaseModel

Effect = Literal["read", "write", "exec", "network", "cost"]


class ToolError(Exception):
    def __init__(self, code: str, message: str, *, resolution: str = "", retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.resolution = resolution
        self.retryable = retryable

    def to_payload(self) -> dict[str, Any]:
        return {"ok": False, "error": {"code": self.code, "message": self.message,
                                       "resolution": self.resolution, "retryable": self.retryable}}


@dataclass
class ToolContext:
    session_id: str
    call_id: str
    workspace: str | None = None
    services: dict[str, Any] = field(default_factory=dict)


Handler = Callable[[ToolContext, Any], Awaitable[Any]]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Handler
    effect: Effect = "read"
    timeout_s: float = 120.0
    spill_chars: int = 8_000
    # Read-only tools may run concurrently within one batch (dsh tool pipeline).
    concurrent: bool | None = None
    # Called when the loop refuses the call without running the handler (INFRA_BROKEN,
    # REPEATED_FAILING_CALL): ``skipped(ctx, args, payload) -> payload | None``. Lets a wrapper
    # (repro repeat guard / step log) still count and record the call, or replace the refusal.
    # Not part of the provider schema, so it never changes the cached prefix.
    skipped: Callable[["ToolContext", Any, dict], dict | None] | None = field(default=None, compare=False)

    @property
    def parallel_safe(self) -> bool:
        return self.effect == "read" if self.concurrent is None else self.concurrent

    def json_schema(self) -> dict[str, Any]:
        return self.args_model.model_json_schema()

    def provider_schema(self) -> dict[str, Any]:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description, "parameters": self.json_schema()}}

    def fingerprint(self) -> str:
        return json.dumps(self.provider_schema(), ensure_ascii=False, sort_keys=True)
