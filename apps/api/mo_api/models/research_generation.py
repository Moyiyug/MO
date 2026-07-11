"""Durable operation envelope for artifact and report generation."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class GenerationOperationStatus(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    NEEDS_REVIEW = "needs_review"


class ResearchGenerationOperation(BaseModel):
    operation_key: str = Field(min_length=8, max_length=200)
    task_id: str
    owner: str
    target_kind: Literal["artifact", "section", "report"]
    target_key: str
    base_version: int | None = Field(default=None, ge=1)
    input_fingerprint: str
    status: GenerationOperationStatus
    result_artifact_ids: list[str] = Field(default_factory=list)
    result_snapshot_id: str | None = None
    started_at: datetime
    completed_at: datetime | None = None
    error_summary: str | None = Field(default=None, max_length=1000)

