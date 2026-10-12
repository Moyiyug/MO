from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .report_recovery import ApprovedBudget, ReportRecoveryDecision


class DecisionRequest(BaseModel):
    decision_token: str = Field(min_length=10, max_length=4096)
    action: Literal["approve_retry", "choose_bounded_report", "request_replan", "reject"]
    budget: ApprovedBudget | None = None
    charge_ack: bool = False
    start_execution: bool = False
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=128)


class DecisionResponse(BaseModel):
    decision: ReportRecoveryDecision
    execution_started: bool = False
