"""Recovery decision and explicit execution start contracts."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ApprovedBudget(BaseModel):
    max_logical_calls: int = Field(ge=0)
    max_transport_attempts: int = Field(ge=0)
    max_wall_seconds: int = Field(ge=0)


class ReportRecoveryRequest(BaseModel):
    interrupt_id: str
    idempotency_key: str = Field(min_length=8)
    expected_plan_version: int = Field(ge=1)
    expected_manifest_fingerprint: str
    action: Literal["approve_retry", "choose_bounded_report", "request_replan", "reject"]
    approved_budget: ApprovedBudget | None = None
    acknowledge_possible_duplicate_charge: bool = False


class ExecutionContext(BaseModel):
    interrupt_id: str
    expected_plan_version: int
    expected_input_fingerprint: str


class ReportRecoveryDecision(BaseModel):
    request_id: str
    status: Literal["resume_pending", "replan_required", "rejected"]
    task_status: str
    requires_explicit_execute: bool
    next_action: str
    execution_context: ExecutionContext | None = None
    approved_budget: ApprovedBudget | None = None
    grant_id: str | None = None


class ExecuteStartRequest(BaseModel):
    idempotency_key: str | None = None
    expected_plan_version: int | None = None
    interrupt_id: str | None = None
    expected_input_fingerprint: str | None = None
