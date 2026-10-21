"""Core typed-tool interfaces for the Agent runtime."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel

from ...models.agent import AgentToolResult

ArgsT = TypeVar("ArgsT", bound=BaseModel)
DataT = TypeVar("DataT", bound=BaseModel)


@dataclass(frozen=True)
class AgentToolContext:
    conversation_id: str
    turn_id: str
    call_id: str
    dependencies: Any = None


@dataclass(frozen=True)
class AgentToolDefinition(Generic[ArgsT, DataT]):
    name: str
    version: str
    description: str
    args_model: type[ArgsT]
    data_model: type[DataT]
    risk: Literal["low", "medium", "high"]
    mutating: bool
    handler: Callable[[AgentToolContext, ArgsT], Awaitable[AgentToolResult[DataT]]]
    # Per-tool wall-clock limit; None picks a default by risk/mutation (registry.timeout_for).
    timeout_s: float | None = None

    @property
    def qualified_name(self) -> str:
        return f"{self.name}@{self.version}"
