"""SQLModel tables for the durable Agent conversation runtime."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Column, UniqueConstraint
from sqlmodel import Field, SQLModel


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ConversationTable(SQLModel, table=True):
    __tablename__ = "conversations"
    id: str = Field(primary_key=True)
    title: str | None = None
    status: str = Field(index=True)
    last_message_seq: int = 0
    last_event_seq: int = 0
    active_turn_id: str | None = Field(default=None, index=True)
    created_at: datetime = Field(default_factory=_utcnow, index=True)
    updated_at: datetime = Field(default_factory=_utcnow, index=True)
    archived_at: datetime | None = Field(default=None, index=True)


class ConversationMessageTable(SQLModel, table=True):
    __tablename__ = "conversation_messages"
    __table_args__ = (
        UniqueConstraint("conversation_id", "seq", name="uq_conversation_messages_seq"),
        UniqueConstraint("conversation_id", "idempotency_key", name="uq_conversation_messages_idempotency"),
    )
    id: str = Field(primary_key=True)
    conversation_id: str = Field(index=True)
    seq: int = Field(index=True)
    role: str = Field(index=True)
    content: str
    turn_id: str | None = Field(default=None, index=True)
    tool_call_id: str | None = Field(default=None, index=True)
    task_id: str | None = Field(default=None, index=True)
    evidence_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    idempotency_key: str | None = Field(default=None, index=True)
    input_fingerprint: str | None = None
    created_at: datetime = Field(default_factory=_utcnow, index=True)


class AgentTurnTable(SQLModel, table=True):
    __tablename__ = "agent_turns"
    id: str = Field(primary_key=True)
    conversation_id: str = Field(index=True)
    user_message_id: str = Field(index=True, unique=True)
    status: str = Field(index=True)
    skill_id: str | None = Field(default=None, index=True)
    skill_version: str | None = None
    proposed_call_count: int = 0
    model_operation_status: str | None = Field(default=None, index=True)
    continuation: dict = Field(default_factory=dict, sa_column=Column(JSON))
    error_code: str | None = Field(default=None, index=True)
    created_at: datetime = Field(default_factory=_utcnow, index=True)
    updated_at: datetime = Field(default_factory=_utcnow)
    completed_at: datetime | None = None


class AgentToolCallTable(SQLModel, table=True):
    __tablename__ = "agent_tool_calls"
    __table_args__ = (
        UniqueConstraint("turn_id", "call_seq", name="uq_agent_tool_calls_seq"),
        UniqueConstraint("turn_id", "idempotency_key", name="uq_agent_tool_calls_idempotency"),
    )
    id: str = Field(primary_key=True)
    conversation_id: str = Field(index=True)
    turn_id: str = Field(index=True)
    call_seq: int = Field(index=True)
    skill_id: str = Field(index=True)
    skill_version: str
    tool_name: str = Field(index=True)
    tool_version: str
    arguments: dict = Field(default_factory=dict, sa_column=Column(JSON))
    input_fingerprint: str
    status: str = Field(index=True)
    result_summary: dict = Field(default_factory=dict, sa_column=Column(JSON))
    task_id: str | None = Field(default=None, index=True)
    evidence_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    latency_ms: int | None = None
    approval_id: str | None = Field(default=None, index=True)
    error_code: str | None = Field(default=None, index=True)
    idempotency_key: str = Field(index=True)
    created_at: datetime = Field(default_factory=_utcnow, index=True)
    updated_at: datetime = Field(default_factory=_utcnow)
    completed_at: datetime | None = None


class AgentApprovalTable(SQLModel, table=True):
    __tablename__ = "agent_approvals"
    __table_args__ = (
        UniqueConstraint("conversation_id", "decision_idempotency_key", name="uq_agent_approvals_decision_key"),
    )
    id: str = Field(primary_key=True)
    conversation_id: str = Field(index=True)
    turn_id: str = Field(index=True)
    tool_call_id: str = Field(index=True, unique=True)
    status: str = Field(index=True)
    reason: str
    impact: str
    required_action: str
    risk: str
    resume_token_hash: str = Field(index=True, unique=True)
    decision_idempotency_key: str | None = Field(default=None, index=True)
    created_at: datetime = Field(default_factory=_utcnow, index=True)
    resolved_at: datetime | None = None


class ConversationEventTable(SQLModel, table=True):
    __tablename__ = "conversation_events"
    __table_args__ = (
        UniqueConstraint("conversation_id", "seq", name="uq_conversation_events_seq"),
    )
    id: str = Field(primary_key=True)
    conversation_id: str = Field(index=True)
    seq: int = Field(index=True)
    event_type: str = Field(index=True)
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow, index=True)


from .types import apply_utc_datetime as _apply_utc_datetime  # noqa: E402

_apply_utc_datetime(SQLModel.metadata)
