"""Durable operation envelope for artifact and report generation."""

from __future__ import annotations

import re
from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator


_WINDOWS_PATH = re.compile(r"\b[A-Za-z]:[\\/](?:[^\s:]+[\\/]?)+")
_POSIX_PATH = re.compile(r"(?<![\w:/])/(?:[^/\s]+/)+[^/\s]+")
_CREDENTIAL = re.compile(
    r"(?i)\b(api[_-]?key|token|secret|password)\s*[:=]\s*\S+"
)
_AUTHORIZATION = re.compile(r"(?i)\bauthorization\s*:\s*bearer\s+\S+")


def sanitize_generation_error_summary(value: str) -> str:
    """Return a bounded diagnostic without stack, path, or credential data."""
    if "\n" in value or "\r" in value or "traceback" in value.lower():
        sanitized = "Generation failed; details were sanitized"
    else:
        sanitized = _WINDOWS_PATH.sub("<path>", value)
        sanitized = _POSIX_PATH.sub("<path>", sanitized)
        sanitized = _AUTHORIZATION.sub("authorization: <redacted>", sanitized)
        sanitized = _CREDENTIAL.sub(
            lambda match: f"{match.group(1)}=<redacted>", sanitized
        )
    return sanitized[:1000]


class GenerationOperationStatus(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    NEEDS_REVIEW = "needs_review"
    FAILED = "failed"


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

    @field_validator("error_summary", mode="before")
    @classmethod
    def _sanitize_error_summary(cls, value: object) -> object:
        if isinstance(value, str):
            return sanitize_generation_error_summary(value)
        return value
