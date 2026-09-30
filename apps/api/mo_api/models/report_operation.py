"""Durable report-generation operation state (F-019/R-004)."""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel


class OperationCloseRejected(RuntimeError):
    """The two operation rows were left unchanged."""


class ReportGenerationStatus(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    NEEDS_REVIEW = "needs_review"
    FAILED = "failed"


class ReportGenerationOperation(BaseModel):
    operation_key: str
    task_id: str
    owner_id: str
    status: ReportGenerationStatus
    started_at: datetime
    completed_at: datetime | None = None
    report_id: str | None = None
    error_summary: str | None = None
    reader_contract_version: str | None = None
