"""Durable execution-control domain models (F-003/F-010)."""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel


class InterruptKind(str, Enum):
    STEP_APPROVAL = "step_approval"
    REPLAN = "replan"
    REPORT_RECOVERY = "report_recovery"


class InterruptStatus(str, Enum):
    REQUESTED = "requested"
    WAITING_USER = "waiting_user"
    RESUME_PENDING = "resume_pending"
    RESOLVED = "resolved"


class ExecutionLease(BaseModel):
    task_id: str
    owner_id: str
    acquired_at: datetime
    heartbeat_at: datetime
    expires_at: datetime


class PendingInterrupt(BaseModel):
    id: str
    task_id: str
    node: str
    kind: InterruptKind
    status: InterruptStatus
    reason: str
    required_action: str
    risk: str
    idempotency_key: str
    created_at: datetime
    resolved_at: datetime | None = None
    approval_scope: dict | None = None
