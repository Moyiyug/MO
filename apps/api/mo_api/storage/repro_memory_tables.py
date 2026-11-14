"""Tables for reproduction projects, long-term memory and the conversation session index.

Portable column types only (no SQLite-specific SQL here) so a Postgres backend stays possible;
the SQLite FTS5 index over ``memory_items`` lives purely in migration 0018 (triggers keep it
in sync, Postgres would use its own full-text index instead).
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Column, Text, UniqueConstraint
from sqlmodel import Field, SQLModel

from .types import UTCDateTime


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ts(**kw):
    return Field(default_factory=_now, sa_column=Column(UTCDateTime(), nullable=False, **kw))


class ReproProjectTable(SQLModel, table=True):
    __tablename__ = "repro_projects"
    id: str = Field(primary_key=True)
    notebook_id: str | None = Field(default=None, index=True)
    title: str
    repo_url: str
    paper_ref: str | None = None
    status: str = Field(default="draft", index=True)
    workspace_path: str | None = None
    env_snapshot: dict | None = Field(default=None, sa_column=Column(JSON))
    created_at: datetime = _ts()
    updated_at: datetime = _ts()


class ReproRunTable(SQLModel, table=True):
    __tablename__ = "repro_runs"
    __table_args__ = (UniqueConstraint("project_id", "attempt", name="uq_repro_runs_project_attempt"),)
    id: str = Field(primary_key=True)
    project_id: str = Field(foreign_key="repro_projects.id", index=True)
    attempt: int = 1
    status: str = Field(default="pending", index=True)
    stage: str = "read_repo"
    summary: str | None = Field(default=None, sa_column=Column(Text))
    started_at: datetime = _ts()
    finished_at: datetime | None = Field(default=None, sa_column=Column(UTCDateTime(), nullable=True))


class ReproStepTable(SQLModel, table=True):
    __tablename__ = "repro_steps"
    __table_args__ = (UniqueConstraint("run_id", "seq", name="uq_repro_steps_run_seq"),)
    id: str = Field(primary_key=True)
    run_id: str = Field(foreign_key="repro_runs.id", index=True)
    seq: int
    stage: str
    kind: str = "command"
    command: str | None = Field(default=None, sa_column=Column(Text))
    exit_code: int | None = None
    outcome: str | None = None
    evidence: dict | None = Field(default=None, sa_column=Column(JSON))
    started_at: datetime = _ts()
    finished_at: datetime | None = Field(default=None, sa_column=Column(UTCDateTime(), nullable=True))


class ReproArtifactTable(SQLModel, table=True):
    __tablename__ = "repro_artifacts"
    id: str = Field(primary_key=True)
    run_id: str = Field(foreign_key="repro_runs.id", index=True)
    step_id: str | None = Field(default=None, index=True)
    kind: str
    path: str
    sha256: str | None = None
    size_bytes: int | None = None
    meta: dict | None = Field(default=None, sa_column=Column(JSON))
    created_at: datetime = _ts()


class MemoryItemTable(SQLModel, table=True):
    __tablename__ = "memory_items"
    id: str = Field(primary_key=True)
    scope: str = Field(index=True)            # user | notebook | project
    scope_id: str | None = Field(default=None, index=True)
    kind: str = Field(index=True)             # preference | fact | episode | procedure
    content: str = Field(sa_column=Column(Text, nullable=False))
    source_ref: str | None = None
    status: str = Field(default="active", index=True)   # active | superseded | deleted
    superseded_by: str | None = None
    confidence: float = 1.0
    created_at: datetime = _ts()
    updated_at: datetime = _ts()


class MemoryAuditTable(SQLModel, table=True):
    __tablename__ = "memory_audit"
    id: str = Field(primary_key=True)
    item_id: str = Field(index=True)
    action: str                               # create | update | supersede | delete | restore
    actor: str = "agent"                      # agent | user
    before: dict | None = Field(default=None, sa_column=Column(JSON))
    after: dict | None = Field(default=None, sa_column=Column(JSON))
    created_at: datetime = _ts()


class SessionIndexTable(SQLModel, table=True):
    __tablename__ = "session_index"
    id: str = Field(primary_key=True)
    conversation_id: str = Field(index=True, unique=True)
    kind: str = Field(default="notebook", index=True)
    title: str | None = None
    summary: str | None = Field(default=None, sa_column=Column(Text))
    token_estimate: int = 0
    compacted_until_message_id: str | None = None
    last_message_at: datetime | None = Field(default=None, sa_column=Column(UTCDateTime(), nullable=True))
    updated_at: datetime = _ts()

class ReproCheckpointTable(SQLModel, table=True):
    """Durable public projection and execution ownership for each attempt."""

    __tablename__ = "repro_checkpoints"
    run_id: str = Field(primary_key=True, foreign_key="repro_runs.id")
    snapshot: dict = Field(sa_column=Column(JSON, nullable=False))
    reports: list = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    plan_hash: str | None = None
    owner: str | None = None
    heartbeat: float | None = None
    checkpoint: str = "created"


class ReproRequestTable(SQLModel, table=True):
    """Acceptance is committed together with the claimed round or inserted attempt."""

    __tablename__ = "repro_requests"
    source_run_id: str = Field(primary_key=True, foreign_key="repro_runs.id")
    request_id: str = Field(primary_key=True)
    input_hash: str
    receipt: dict = Field(sa_column=Column(JSON, nullable=False))


class ResearchExperimentTable(SQLModel, table=True):
    __tablename__ = "research_experiments"

    id: str = Field(primary_key=True)
    conversation_id: str = Field(foreign_key="conversations.id", index=True)
    request_hash: str
    revision: int = 1
    versions: list = Field(sa_column=Column(JSON, nullable=False))
    created_at: datetime = _ts()
