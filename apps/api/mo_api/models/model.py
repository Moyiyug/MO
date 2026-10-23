"""ModelGateway 数据模型（PRD F-012）。"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class ModelRole(StrEnum):
    THINKING = "thinking"
    FAST = "fast"
    VISION = "vision"
    EMBEDDING = "embedding"


class ThinkingLevel(StrEnum):
    OFF = "off"
    LOW = "low"
    HIGH = "high"
    MAX = "max"


class ModelCapability(BaseModel):
    text: bool = True
    reasoning: bool = False
    vision: bool = False
    video: bool = False
    tool_calling: bool = False
    json_mode: bool = False
    long_context: bool = False


class ModelProfile(BaseModel):
    id: str
    provider: str
    model_name: str
    api_key_env: str
    base_url_env: str | None = None
    base_url: str | None = None
    capabilities: ModelCapability
    default_temperature: float | None = None
    reasoning_effort: str | None = None  # "low" | "medium" | "high" — 仅 deepseek thinking 模式


class ModelProfilesConfig(BaseModel):
    profiles: list[ModelProfile]
    # Legacy JSON field; ProfileStore.default_routes is derived from env roles.
    default_routes: dict[str, str] = Field(default_factory=dict)


class ModelProfilePublic(BaseModel):
    """对外暴露的 profile — 绝不包含 key 或 base_url 敏感值。"""

    id: str
    provider: str
    model_name: str
    capabilities: ModelCapability
    has_api_key: bool
    default_temperature: float | None = None


class ModelCapabilitiesResponse(BaseModel):
    profiles: list[ModelProfilePublic]
    default_routes: dict[str, str]
    roles: dict[str, str]


class ModelTestRequest(BaseModel):
    profile_id: str | None = None
    need_reasoning: bool = False
    need_vision: bool = False
    need_json: bool = False
    long_context: bool = False


class ModelTestResponse(BaseModel):
    ok: bool
    profile_id: str
    latency_ms: int | None = None
    message: str


class ModelToolDefinition(BaseModel):
    """Provider-neutral function tool schema."""

    name: str
    description: str
    parameters: dict[str, Any]

    def to_provider_schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ModelToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any]


class ModelAssistantTurn(BaseModel):
    content: str | None = None
    tool_calls: list[ModelToolCall] = Field(default_factory=list)
    # DeepSeek thinking mode: the reasoning behind a tool-call step must be sent back with
    # that step's assistant message in later requests of the same turn.
    reasoning_content: str | None = None
