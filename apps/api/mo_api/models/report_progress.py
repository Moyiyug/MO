"""Safe reader-facing progress for long-running report generation."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from .report_v3 import CanonicalSectionKey


ReportProgressStatus = Literal[
    "not_started",
    "running",
    "needs_review",
    "completed",
]
ReportProgressWaitState = Literal[
    "idle",
    "active",
    "waiting_model",
    "long_running",
    "needs_review",
    "complete",
]


class SuggestedBudget(BaseModel):
    max_logical_calls: int = Field(ge=0)
    max_transport_attempts: int = Field(ge=0)
    max_wall_seconds: int = Field(ge=0)


class ActionDescriptor(BaseModel):
    action: Literal["approve_retry", "choose_bounded_report", "request_replan", "reject"]
    decision_token: str
    requires: list[Literal["budget", "charge_ack"]] = Field(default_factory=list)
    suggested_budget: SuggestedBudget | None = None
    charge_ack_message: str | None = None


class ReportRecoverySummary(BaseModel):
    interrupt_id: str
    expected_plan_version: int
    expected_manifest_fingerprint: str
    failure_code: str | None = None
    allowed_actions: list[str] = Field(
        default_factory=lambda: [
            "approve_retry",
            "choose_bounded_report",
            "request_replan",
            "reject",
        ]
    )
    requires_unknown_charge_ack: bool = False
    available_actions: list[ActionDescriptor] = Field(default_factory=list)


class ReportGenerationProgress(BaseModel):
    task_id: str
    status: ReportProgressStatus
    phase: str
    phase_label: str
    message: str
    progress_percent: int = Field(ge=0, le=100)
    phase_index: int = Field(ge=0)
    phase_count: int = Field(default=8, ge=1)
    phase_completed_items: int | None = Field(default=None, ge=0)
    phase_total_items: int | None = Field(default=None, ge=1)
    current_section_key: CanonicalSectionKey | None = None
    current_section_label: str | None = None
    started_at: datetime | None = None
    updated_at: datetime | None = None
    observed_at: datetime
    elapsed_seconds: int = Field(default=0, ge=0)
    stage_elapsed_seconds: int = Field(default=0, ge=0)
    estimated_remaining_seconds_low: int | None = Field(default=None, ge=0)
    estimated_remaining_seconds_high: int | None = Field(default=None, ge=0)
    wait_state: ReportProgressWaitState
    can_leave_page: bool
    recovery: ReportRecoverySummary | None = None
    blocker_reason: str | None = None
    next_action: str | None = None
    required_input: str | None = None
    ingest_note: str | None = None
    literature_note: str | None = None
    comparison_note: str | None = None

    @property
    def percent(self) -> int:
        return self.progress_percent
