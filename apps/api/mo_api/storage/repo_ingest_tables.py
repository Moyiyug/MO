"""SQLite manifest for one repo ingest attempt (F-004/F-009).

Source bytes are not stored here. ``canonical_source_uri`` is the unique
identity; a branch name in that URI is not a commit revision.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Column, UniqueConstraint
from sqlmodel import Field, SQLModel


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class RepoIngestRecordTable(SQLModel, table=True):
    __tablename__ = "repo_ingest_records"
    __table_args__ = (
        UniqueConstraint(
            "task_id",
            "plan_version",
            "canonical_source_uri",
            name="uq_repo_ingest_task_plan_source",
        ),
    )

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    plan_version: int = Field(index=True)
    source_uri: str
    canonical_source_uri: str
    input_config: dict = Field(default_factory=dict, sa_column=Column(JSON))
    config_hash: str
    digest_hash: str | None = None
    snapshot_ref: str | None = None
    selection: dict | None = Field(default=None, sa_column=Column(JSON))
    embedding_fingerprint: str | None = None
    stages: dict = Field(default_factory=dict, sa_column=Column(JSON))
    metric_summary: dict | None = Field(default=None, sa_column=Column(JSON))
    candidate_collection: str | None = None
    published_collection: str | None = None
    card_id: str | None = None
    card_output: dict | None = Field(default=None, sa_column=Column(JSON))
    card_input_hash: str | None = None
    owner_id: str | None = Field(default=None, index=True)
    attempt_id: str | None = Field(default=None, index=True)
    revision_counter: int = 0
    revision: str | None = None
    safe_error_code: str | None = None
    budget: dict | None = Field(default=None, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


from .types import apply_utc_datetime as _apply_utc_datetime  # noqa: E402

_apply_utc_datetime(SQLModel.metadata)
