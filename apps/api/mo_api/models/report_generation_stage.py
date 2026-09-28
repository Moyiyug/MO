"""Durable projection state for individual Report V3 narrative stages."""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field, field_validator

from .report_v3 import CanonicalSectionKey
from .research_generation import sanitize_generation_error_summary


class ReportGenerationStageStatus(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    NEEDS_REVIEW = "needs_review"


def sanitize_generation_stage_error_summary(value: str) -> str:
    """Do not persist provider diagnostics or narrative input in stage state."""
    sanitized = sanitize_generation_error_summary(value)
    safe_summaries = {"generation interrupted", "generation cancelled"}
    if sanitized.lower() in safe_summaries:
        return sanitized
    return "Narrative generation stage requires review"


class ReportGenerationStageResult(BaseModel):
    id: str
    operation_key: str
    task_id: str
    plan_version: int
    artifact_source_fingerprint: str
    stage_name: str
    section_key: CanonicalSectionKey | None = None
    input_fingerprint: str
    prompt_version: str
    logical_route: str
    model_profile_id: str
    status: ReportGenerationStageStatus
    attempt_number: int = Field(default=1, ge=1)
    structured_output: dict[str, object] | None = None
    output_fingerprint: str | None = None
    error_summary: str | None = Field(default=None, max_length=1000)
    failure_data: dict[str, object] | None = None
    created_at: datetime
    updated_at: datetime

    @field_validator("error_summary", mode="before")
    @classmethod
    def _sanitize_error_summary(cls, value: object) -> object:
        if isinstance(value, str):
            return sanitize_generation_stage_error_summary(value)
        return value
