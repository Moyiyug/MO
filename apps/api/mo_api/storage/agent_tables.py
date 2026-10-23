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
    # notebook | proposal (开题). A proposal is a notebook with the 开题 mentor and stage panel.
    kind: str = Field(default="notebook", index=True)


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
    # Assistant metadata: {"claims": [...labels after the R-003 gate...],
    # "citations": {"S1.2": {source_id, chunk_id, title, kind, page?}}} (P1-1 / P1-2).
    meta: dict = Field(default_factory=dict, sa_column=Column(JSON))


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


class NotebookSourceTable(SQLModel, table=True):
    """A notebook (conversation) source: task, web page, pasted text, or file."""

    __tablename__ = "notebook_sources"
    __table_args__ = (
        UniqueConstraint("conversation_id", "ordinal", name="uq_notebook_sources_ordinal"),
    )
    id: str = Field(primary_key=True)
    conversation_id: str = Field(index=True)
    ordinal: int = Field(index=True)
    kind: str = Field(index=True)
    title: str
    status: str = Field(default="ready", index=True)
    enabled: bool = True
    task_id: str | None = Field(default=None, index=True)
    url: str | None = None
    mime_type: str | None = None
    char_count: int = 0
    error_message: str | None = None
    meta: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow, index=True)
    updated_at: datetime = Field(default_factory=_utcnow)


class NotebookSourceChunkTable(SQLModel, table=True):
    __tablename__ = "notebook_source_chunks"
    __table_args__ = (
        UniqueConstraint("source_id", "chunk_index", name="uq_notebook_source_chunks_index"),
    )
    id: str = Field(primary_key=True)
    source_id: str = Field(index=True)
    conversation_id: str = Field(index=True)
    chunk_index: int
    text: str
    # Optional code location / section label: {"path","start_line","end_line","symbol","section","language"}
    meta: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow)


class NotebookNoteTable(SQLModel, table=True):
    __tablename__ = "notebook_notes"
    id: str = Field(primary_key=True)
    conversation_id: str = Field(index=True)
    title: str
    content: str
    origin: str = Field(default="manual")
    # Studio output kind (study_guide, principles, call_paths, glossary, faq, quiz) or None.
    kind: str | None = Field(default=None, index=True)
    status: str = Field(default="ready", index=True)
    # Studio structure (call-path graph, quiz items, stage, warnings, generation settings).
    meta: dict = Field(default_factory=dict, sa_column=Column(JSON))
    source_message_id: str | None = Field(default=None, index=True)
    evidence_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow, index=True)
    updated_at: datetime = Field(default_factory=_utcnow, index=True)


class NotebookDiscoveryRunTable(SQLModel, table=True):
    """Discover-sources dialog runs (PLAN §4): results never enter the chat prefix."""

    __tablename__ = "notebook_discovery_runs"
    id: str = Field(primary_key=True)
    conversation_id: str = Field(index=True)
    goal: str
    status: str = Field(default="running")  # running | done | failed
    result: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow, index=True)
    updated_at: datetime = Field(default_factory=_utcnow)


class NotebookSettingsTable(SQLModel, table=True):
    """Per-notebook learning goal and chat configuration (travels with the notebook)."""

    __tablename__ = "notebook_settings"
    conversation_id: str = Field(primary_key=True)
    settings: dict = Field(default_factory=dict, sa_column=Column(JSON))
    revision: int = 0
    updated_at: datetime = Field(default_factory=_utcnow)


class LearningPreferencesTable(SQLModel, table=True):
    """Singleton default lens copied into notebooks created after a change."""

    __tablename__ = "learning_preferences"
    id: str = Field(primary_key=True)
    lens: str
    level: str = "intermediate"
    response_length: str = "default"
    chat_mode: str = "default"
    revision: int = 0
    updated_at: datetime = Field(default_factory=_utcnow)


class NotebookConceptMasteryTable(SQLModel, table=True):
    """Per-notebook mastery of one concept, shared by flashcards, quiz and guided learning.

    ``concept_key`` is the normalized term (see ``notebook_mastery.concept_key``) so the same
    concept met in a glossary card, a quiz question or a guided-learning step lands on one row.
    """

    __tablename__ = "notebook_concept_mastery"
    __table_args__ = (
        UniqueConstraint("conversation_id", "concept_key", name="uq_notebook_concept_mastery_key"),
    )
    id: str = Field(primary_key=True)
    conversation_id: str = Field(index=True)
    concept_key: str
    term: str
    # "mastered" | "review"
    status: str = Field(default="review", index=True)
    attempts: int = 0
    mastered_count: int = 0
    review_count: int = 0
    # Where the last signal came from: "flashcard" | "quiz" | "guided".
    last_source: str | None = None
    last_note_id: str | None = None
    # 0..1 running estimate (flashcards, quiz and guided learning all feed it).
    score: float = 0.0
    # Short learner misconceptions noticed while grading (newest last, capped).
    misconceptions: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    last_seen: datetime = Field(default_factory=_utcnow)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class NotebookLearningSessionTable(SQLModel, table=True):
    """One guided-learning run in a notebook: goal, route, phase and the current step's working state.

    The phase machine lives in code (services/notebook_guided.py); the model only fills content.
    """

    __tablename__ = "notebook_learning_sessions"
    id: str = Field(primary_key=True)
    conversation_id: str = Field(index=True)
    # active | completed | abandoned
    status: str = Field(default="active", index=True)
    goal: str = ""
    level: str = "mainline"
    # planning | ready | teaching | checking | answered | revealed | done | failed
    phase: str = Field(default="planning")
    current_step: int = 0
    steps: list[dict] = Field(default_factory=list, sa_column=Column(JSON))
    state: dict = Field(default_factory=dict, sa_column=Column(JSON))
    summary: dict = Field(default_factory=dict, sa_column=Column(JSON))
    busy: str | None = None
    busy_since: datetime | None = None
    error: str | None = None
    # LensSnapshot JSON. Empty object means a session started before lenses existed.
    preference_snapshot: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class NotebookLearningEventTable(SQLModel, table=True):
    """Append-only log of a learning session (lessons, checks, answers, grades, hints, skips)."""

    __tablename__ = "notebook_learning_events"
    __table_args__ = (
        UniqueConstraint("session_id", "seq", name="uq_notebook_learning_events_seq"),
    )
    id: str = Field(primary_key=True)
    session_id: str = Field(index=True)
    conversation_id: str = Field(index=True)
    seq: int
    step_index: int = 0
    kind: str
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow)


from .types import apply_utc_datetime as _apply_utc_datetime  # noqa: E402

_apply_utc_datetime(SQLModel.metadata)


class NetworkSettingsTable(SQLModel, table=True):
    """Singleton outbound-network preferences (Settings → 网络). Overrides .env at call time."""

    __tablename__ = "network_settings"
    id: str = Field(primary_key=True)
    mode: str = "auto"
    proxy_url: str = ""
    trust_fake_ip: bool | None = None
    fake_ip_ranges: str = ""
    learned_fake_ip_ranges: str = ""
    updated_at: datetime = Field(default_factory=_utcnow)


class ProposalProjectTable(SQLModel, table=True):
    """One 开题 project inside a proposal notebook (services/proposal_service.py).

    The stage machine lives in code; ``state`` holds questions, landscape, directions, critiques,
    gaps, the knowledge map and contract versions as JSON (same pattern as guided learning).
    """

    __tablename__ = "proposal_projects"
    id: str = Field(primary_key=True)
    conversation_id: str = Field(index=True)
    # fast | deep
    depth: str = "fast"
    # intake | landscape | converge | vet | contract
    stage: str = "intake"
    status: str = Field(default="active", index=True)
    seed: str = ""
    round_count: int = 0
    state: dict = Field(default_factory=dict, sa_column=Column(JSON))
    busy: str | None = None
    busy_since: datetime | None = None
    error: str | None = None
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class ProposalEventTable(SQLModel, table=True):
    """Append-only log of a 开题 project (answers, stage moves, critiques, contracts, tasks)."""

    __tablename__ = "proposal_events"
    id: str = Field(primary_key=True)
    project_id: str = Field(index=True)
    conversation_id: str = Field(index=True)
    stage: str = ""
    kind: str
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow)
