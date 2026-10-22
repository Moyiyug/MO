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
    # Skills that do declare the tool, so a refusal can name the right entry point.
    tool_owner_skills: tuple[str, ...] = ()
    # Total proposals is only a runaway backstop; the useful budget counts productive calls.
    productive_call_count: int | None = Field(default=None, ge=0)


class PolicyDecision(BaseModel):
    execute: bool
    requires_approval: bool = False
    error: AgentToolError | None = None


NOTEBOOK_EVIDENCE_SCOPE = "__notebook__"
# Hard runaway stop on *all* proposals (mistakes included); the useful budget is 6.
PROPOSAL_BACKSTOP = 10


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

    @field_validator("claims_reproduction_success", mode="before")
    @classmethod
    def _none_flag(cls, value: Any) -> Any:
        # Models emit null here (seen in a truncated-envelope salvage that then crashed the turn).
        return False if value is None else value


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


def tool_not_allowed(
    skill_id: str, tool_name: str, owners: tuple[str, ...] | list[str] = ()
) -> AgentToolError:
    """Name the correct entry: a bare "not allowed" makes the model retry or give up."""
    if owners:
        where = f"It is available in skill(s): {', '.join(owners)}."
        resolution = (
            f"Do not call {tool_name} again in this turn. If the runtime has not switched "
            f"to {owners[0]}, tell the user in one or two short Chinese sentences what you "
            "can do here instead, or ask them to rephrase the request"
        )
    else:
        where = "No skill in this conversation can call it."
        resolution = (
            f"Do not call {tool_name} again. Tell the user in one or two short Chinese "
            "sentences what you can do here instead"
        )
    return AgentToolError(
        code="TOOL_NOT_ALLOWED",
        message=f"Skill {skill_id} cannot call {tool_name}. {where}",
        resolution=resolution,
        retryable=False,
        user_message="这一步需要的操作在当前模式里用不了，没有做任何改动。",
        user_next="换个说法再描述一次请求，例如「把某个任务报告的某一章改写成……」。",
    )


class AgentPolicyGuard:
    def evaluate(
        self,
        skill: SkillDefinition,
        tool: AgentToolDefinition[Any, Any],
        arguments: BaseModel,
        context: PolicyContext,
    ) -> PolicyDecision:
        used = (
            context.productive_call_count
            if context.productive_call_count is not None
            else context.proposed_call_count
        )
        if used >= 6 or context.proposed_call_count >= PROPOSAL_BACKSTOP:
            return PolicyDecision(
                execute=False,
                error=_error(
                    "TOOL_CALL_LIMIT_REACHED",
                    "The turn used its tool-call budget; this call was not executed",
                    "Answer the user now with what you already have, or say what is left "
                    "and that they can continue in a new message",
                ).model_copy(update={
                    "user_message": "这一轮能调用的工具次数用完了，后面的操作没有执行。",
                    "user_next": "可以发一条新消息让我接着做剩下的部分。",
                }),
            )
        if tool.qualified_name not in skill.allowed_tools:
            return PolicyDecision(execute=False, error=tool_not_allowed(
                skill.id, tool.qualified_name, context.tool_owner_skills
            ))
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
        resolved = [evidence.get(evidence_id) for evidence_id in claim.evidence_ids]
        # Reproduction is not waived by a pending label or by another evidence error.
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
        if claim.label is ClaimLabel.PENDING:
            continue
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
    return errors
