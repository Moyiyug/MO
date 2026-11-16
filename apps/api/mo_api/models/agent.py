"""Agent conversation schemas and enums (PRD F-016/F-017)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Generic, Literal, TypeVar

from pydantic import BaseModel, Field, StringConstraints, model_validator

from .learning_preferences import LensSnapshot

NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
IdempotencyKey = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]


class ConversationStatus(StrEnum):
    IDLE = "idle"
    RESPONDING = "responding"
    WAITING_USER = "waiting_user"
    FAILED = "failed"
    ARCHIVED = "archived"


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"
    SYSTEM = "system"


class TurnStatus(StrEnum):
    ACCEPTED = "accepted"
    RUNNING = "running"
    WAITING_USER = "waiting_user"
    COMPLETED = "completed"
    FAILED = "failed"


class ToolCallStatus(StrEnum):
    PROPOSED = "proposed"
    WAITING_USER = "waiting_user"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    REJECTED = "rejected"


class ApprovalStatus(StrEnum):
    WAITING_USER = "waiting_user"
    APPROVED = "approved"
    REJECTED = "rejected"


class ApprovalDecision(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"


class ConversationEventType(StrEnum):
    MESSAGE_ACCEPTED = "message.accepted"
    TURN_STATUS = "turn.status"
    MODEL_STATUS = "model.status"
    TOOL_PROPOSED = "tool.proposed"
    TOOL_RUNNING = "tool.running"
    TOOL_COMPLETED = "tool.completed"
    TOOL_FAILED = "tool.failed"
    WAITING_USER = "waiting_user"
    ASSISTANT_DELTA = "assistant.delta"
    ASSISTANT_COMPLETED = "assistant.completed"
    TURN_FAILED = "turn.failed"


class AgentToolError(BaseModel):
    """``message``/``resolution`` are for the model (English, actionable). ``user_message`` and
    ``user_next`` are the Chinese copy shown to the user; they are never sent to the model
    (dsh ToolErrorInfo.reason)."""

    code: NonBlank
    message: NonBlank
    resolution: NonBlank
    retryable: bool
    user_message: str | None = None
    user_next: str | None = None


T = TypeVar("T")


class AgentToolResult(BaseModel, Generic[T]):
    ok: bool
    data: T | None = None
    task_id: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    requires_approval: bool = False
    next_action: str | None = None
    error: AgentToolError | None = None

    @model_validator(mode="after")
    def _validate_outcome(self) -> "AgentToolResult[T]":
        if self.ok and self.error is not None:
            raise ValueError("successful tool result cannot include an error")
        if not self.ok and self.error is None and not self.requires_approval:
            raise ValueError("failed tool result requires an error or approval")
        return self


class ConversationCreateRequest(BaseModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None


class MessageCreateRequest(BaseModel):
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50_000)]
    idempotency_key: IdempotencyKey
    preferred_skill_id: Annotated[
        str | None, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)
    ] = None
    bound_task_id: Annotated[
        str | None, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)
    ] = None


class ApprovalDecisionRequest(BaseModel):
    decision: ApprovalDecision
    idempotency_key: IdempotencyKey
    # Only for a rejection: why / what to do instead. With a comment the agent continues and
    # adapts; without one the turn ends (Claude Code "No + comment" vs "No").
    comment: str | None = Field(default=None, max_length=500)


class Conversation(BaseModel):
    id: str
    title: str | None = None
    kind: str = "notebook"
    status: ConversationStatus
    last_message_seq: int = 0
    last_event_seq: int = 0
    active_turn_id: str | None = None
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None = None
    pending_approval: "AgentApprovalPresentation | None" = None
    pending_approvals: "list[AgentApprovalPresentation]" = Field(default_factory=list)
    failure: "AgentTurnFailurePresentation | None" = None
    active_turn_preference_snapshot: LensSnapshot | None = None


class AgentToolCallPresentation(BaseModel):
    """Safe read projection. Deliberately excludes arguments and raw results."""

    tool_call_id: str
    skill_id: str
    skill_version: str
    tool_name: str
    tool_version: str
    status: ToolCallStatus
    task_id: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    latency_ms: int | None = None
    error_code: str | None = None
    summary: str
    next_action: str | None = None
    choices: list["AgentToolChoicePresentation"] = Field(default_factory=list)
    repro_run_id: str | None = None


class AgentToolChoicePresentation(BaseModel):
    """Selectable candidate surfaced by a read tool (e.g. find_tasks)."""

    kind: Literal["task"] = "task"
    task_id: str
    title: str
    status: str
    updated_at: datetime | None = None
    has_report: bool = False
    detail: str | None = None


class AgentApprovalDetailPresentation(BaseModel):
    label: str
    value: str
    kind: str = "text"


class AgentApprovalPresentation(BaseModel):
    id: str
    tool_call_id: str
    status: ApprovalStatus
    reason: str
    impact: str
    required_action: str
    risk: Literal["low", "medium", "high"]
    action_title: str | None = None
    details: list[AgentApprovalDetailPresentation] = Field(default_factory=list)


class AgentTurnFailurePresentation(BaseModel):
    turn_id: str
    error_code: str
    message: str
    resolution: str
    retryable: bool


class ConversationMessage(BaseModel):
    id: str
    conversation_id: str
    seq: int
    role: MessageRole
    content: str
    turn_id: str | None = None
    tool_call_id: str | None = None
    task_id: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    idempotency_key: str | None = None
    input_fingerprint: str | None = None
    created_at: datetime
    tool_presentation: AgentToolCallPresentation | None = None
    meta: dict[str, Any] = Field(default_factory=dict)
    preference_snapshot: LensSnapshot | None = None


class AgentTurn(BaseModel):
    id: str
    conversation_id: str
    user_message_id: str
    status: TurnStatus
    skill_id: str | None = None
    skill_version: str | None = None
    proposed_call_count: int = 0
    model_operation_status: str | None = None
    continuation: dict[str, Any] = Field(default_factory=dict)
    error_code: str | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class AgentToolCall(BaseModel):
    id: str
    conversation_id: str
    turn_id: str
    call_seq: int
    skill_id: str
    skill_version: str
    tool_name: str
    tool_version: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    input_fingerprint: str
    status: ToolCallStatus
    result_summary: dict[str, Any] = Field(default_factory=dict)
    task_id: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    latency_ms: int | None = None
    approval_id: str | None = None
    error_code: str | None = None
    idempotency_key: str
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class AgentApproval(BaseModel):
    id: str
    conversation_id: str
    turn_id: str
    tool_call_id: str
    status: ApprovalStatus
    reason: str
    impact: str
    required_action: str
    risk: Literal["low", "medium", "high"]
    created_at: datetime
    resolved_at: datetime | None = None


class ConversationEvent(BaseModel):
    id: str
    conversation_id: str
    seq: int
    event_type: ConversationEventType
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class ConversationPage(BaseModel):
    items: list[Conversation]
    next_cursor: str | None = None


class MessagePage(BaseModel):
    items: list[ConversationMessage]
    next_cursor: str | None = None


class ConversationEventPage(BaseModel):
    items: list[ConversationEvent]


class MessageAcceptedResponse(BaseModel):
    conversation_id: str
    message_id: str
    turn_id: str
    status: TurnStatus
    preference_snapshot: LensSnapshot | None = None


class ApprovalDecisionResponse(BaseModel):
    conversation_id: str
    approval_id: str
    turn_id: str
    status: ApprovalStatus
