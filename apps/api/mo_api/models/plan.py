"""PlanMode 数据模型（PRD F-002）。"""

from __future__ import annotations

from datetime import datetime, timezone

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from .enums import PlanStepStatus, PlanStepTool, RiskLevel
from .repo_discovery import RepoCandidate

DEFAULT_RUBRIC_WEIGHTS: dict[str, float] = {
    "reproducibility": 0.30,
    "documentation": 0.20,
    "research_value": 0.20,
    "engineering_fit": 0.20,
    "extensibility": 0.10,
}


class ClarifyingQuestion(BaseModel):
    id: str
    question: str
    options: list[str] = Field(default_factory=list)
    answer: str | None = None
    required: bool = False
    # Soft clarification: the default used when the user says 不知道, and why it matters.
    recommended_answer: str | None = None
    why: str | None = None
    # Where the answer is consumed: plan | execution | report
    affects: list[str] = Field(default_factory=list)
    # user | default (None while unanswered)
    answer_source: str | None = None


class PlanStep(BaseModel):
    id: str
    node_id: str  # 对应 ExecuteMode 图中 WorkflowNode 的节点 ID（F-002）
    title: str
    description: str
    tool: PlanStepTool
    risk_level: RiskLevel
    requires_approval: bool
    expected_outputs: list[str] = Field(default_factory=list)
    depends_on: list[str] = Field(default_factory=list)
    user_editable: bool = True
    status: PlanStepStatus = PlanStepStatus.PENDING


class ReportRubric(BaseModel):
    weights: dict[str, float] = Field(default_factory=lambda: dict(DEFAULT_RUBRIC_WEIGHTS))

    @model_validator(mode="after")
    def _weights_sum(self) -> ReportRubric:
        if any(value < 0 for value in self.weights.values()):
            raise ValueError("rubric weights must not be negative")
        total = sum(self.weights.values())
        if total <= 0:
            raise ValueError(f"rubric weights must sum to a positive number, got {total}")
        if abs(total - 1.0) > 0.01:
            # Normalize instead of rejecting: users set relative importance, not exact fractions.
            self.weights = {key: round(value / total, 4) for key, value in self.weights.items()}
        return self


class Plan(BaseModel):
    id: str
    task_id: str
    task_summary: str
    confirmed_context: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)
    clarifying_questions: list[ClarifyingQuestion] = Field(default_factory=list)
    proposed_steps: list[PlanStep] = Field(default_factory=list)
    report_rubric: ReportRubric = Field(default_factory=ReportRubric)
    risk_summary: list[str] = Field(default_factory=list)
    approval_required: bool = True
    # F-015：候选仓库清单（PlanMode 中供用户确认后写回 task.repo_urls）
    repo_candidates: list[RepoCandidate] = Field(default_factory=list)
    discovery_note: str | None = None
    research_mode: str = "repo"
    # Structured answers the execution and report actually read (focus, scope, must_cover, ...).
    research_directives: dict = Field(default_factory=dict)
    # Defaults the user did not confirm; surfaced in the brief and the report as assumptions.
    assumptions: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ClarificationAnswer(BaseModel):
    question_id: str
    answer: str = Field(min_length=1)
    # default = the user picked 不知道 → 采用默认值; the answer is recorded as an assumption.
    source: Literal["user", "default"] = "user"


class ClarificationsRequest(BaseModel):
    # May be empty: every unanswered question then takes its recommended default.
    answers: list[ClarificationAnswer] = Field(default_factory=list)


class ApprovePlanRequest(BaseModel):
    # Omitted only by legacy clients. New review UIs bind every approval.
    expected_plan_id: str | None = Field(default=None, min_length=1)
    rubric_weights: dict[str, float] | None = None
    disabled_step_ids: list[str] = Field(default_factory=list)

    @field_validator("rubric_weights")
    @classmethod
    def _validate_weights(cls, v: dict[str, float] | None) -> dict[str, float] | None:
        if v is None:
            return v
        # Same contract as ReportRubric and the plan page: relative weights, normalized here.
        return ReportRubric(weights=v).weights


class ReplanRequest(BaseModel):
    reason: str | None = None


class PlanResponse(Plan):
    """API 响应：与 Plan 相同。"""


class ApprovePlanResponse(BaseModel):
    plan: Plan
    status: str


class PlanGenerationStatusResponse(BaseModel):
    """Whether a task's plan is being generated (lets the UI tell "running" from "never started")."""

    task_id: str
    task_status: str
    # ready | running | failed | idle
    state: str
    has_plan: bool
    plan_version: int | None = None
    origin: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    elapsed_seconds: float | None = None
    error: str | None = None
    # Only on POST: whether this call started a run.
    started: bool | None = None
