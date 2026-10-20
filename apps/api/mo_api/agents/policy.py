"""Deterministic Agent policy and claim/evidence gates."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator

from ..models.agent import AgentToolError
from ..models.enums import ClaimLabel
from .skills.catalog import SkillDefinition
from .tools.contracts import AgentToolDefinition


class PolicyContext(BaseModel):
    proposed_call_count: int = Field(ge=0)
    task_id: str | None = None
    final_strong_recommendation: bool = False


class PolicyDecision(BaseModel):
    execute: bool
    requires_approval: bool = False
    error: AgentToolError | None = None


NOTEBOOK_EVIDENCE_SCOPE = "__notebook__"


class AgentResearchClaim(BaseModel):
    task_id: str = ""
    label: ClaimLabel
    text: str = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)
    claims_reproduction_success: bool = False

    @field_validator("task_id", mode="before")
    @classmethod
    def _none_task(cls, value: Any) -> Any:
        return "" if value is None else value

    @field_validator("evidence_ids", mode="before")
    @classmethod
    def _none_evidence(cls, value: Any) -> Any:
        return [] if value is None else value


class EvidenceDescriptor(BaseModel):
    id: str
    task_id: str
    source_type: str


def _error(
    code: str,
    message: str,
    resolution: str,
    retryable: bool = False,
) -> AgentToolError:
    return AgentToolError(
        code=code,
        message=message,
        resolution=resolution,
        retryable=retryable,
    )


class AgentPolicyGuard:
    def evaluate(
        self,
        skill: SkillDefinition,
        tool: AgentToolDefinition[Any, Any],
        arguments: BaseModel,
        context: PolicyContext,
    ) -> PolicyDecision:
        if context.proposed_call_count >= 6:
            return PolicyDecision(
                execute=False,
                error=_error(
                    "TOOL_CALL_LIMIT_REACHED",
                    "The turn consumed its six-call proposal budget",
                    "Ask the user to continue in a new turn",
                ),
            )
        if tool.qualified_name not in skill.allowed_tools:
            return PolicyDecision(
                execute=False,
                error=_error(
                    "TOOL_NOT_ALLOWED",
                    "The selected skill cannot call this tool",
                    "Select a tool declared by the current skill or ask for clarification",
                ),
            )
        if tool.risk == "high" or context.final_strong_recommendation:
            return PolicyDecision(execute=False, requires_approval=True)
        return PolicyDecision(execute=True)


def validate_assistant_claims(
    claims: list[AgentResearchClaim],
    *,
    evidence: dict[str, EvidenceDescriptor],
) -> list[AgentToolError]:
    errors: list[AgentToolError] = []
    for claim in claims:
        if claim.label is ClaimLabel.PENDING:
            continue
        resolved = [evidence.get(evidence_id) for evidence_id in claim.evidence_ids]
        if (
            not claim.evidence_ids
            or any(item is None for item in resolved)
            or any(
                item is not None
                and item.task_id != claim.task_id
                and item.task_id != NOTEBOOK_EVIDENCE_SCOPE
                for item in resolved
            )
        ):
            errors.append(
                _error(
                    "EVIDENCE_REQUIRED",
                    "A non-pending research claim lacks task-local evidence",
                    "Attach resolvable evidence IDs or label the claim pending",
                )
            )
            continue
        if claim.claims_reproduction_success and not any(
            item is not None and item.source_type == "run_log" for item in resolved
        ):
            errors.append(
                _error(
                    "RUN_LOG_REQUIRED",
                    "Reproduction success requires run-log evidence",
                    "Attach an approved run log or avoid claiming reproduction success",
                )
            )
    return errors
