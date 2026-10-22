"""Deterministic Agent policy and evidence-gate tests (R-003/R-004)."""

from __future__ import annotations

from pydantic import BaseModel

from mo_api.agents.skills.catalog import SkillDefinition
from mo_api.agents.tools.contracts import AgentToolDefinition
from mo_api.models.agent import AgentToolResult
from mo_api.models.enums import ClaimLabel


class _Args(BaseModel):
    task_id: str


class _Data(BaseModel):
    status: str


async def _handler(context, args):
    return AgentToolResult[_Data](
        ok=True,
        data=_Data(status="ok"),
        task_id=args.task_id,
        evidence_ids=[],
    )


def _skill(*allowed: str) -> SkillDefinition:
    return SkillDefinition(
        id="task-workflow",
        version="1",
        purpose="test",
        allowed_tools=frozenset(allowed),
        stop_conditions=(),
        response_rules=(),
    )


def _tool(*, risk: str = "low") -> AgentToolDefinition:
    return AgentToolDefinition(
        name="execution_manage.start_execution",
        version="1",
        description="test",
        args_model=_Args,
        data_model=_Data,
        risk=risk,
        mutating=True,
        handler=_handler,
    )


def test_sixth_consumed_proposal_stops_before_execution() -> None:
    from mo_api.agents.policy import AgentPolicyGuard, PolicyContext

    tool = _tool()
    decision = AgentPolicyGuard().evaluate(
        _skill(tool.qualified_name),
        tool,
        _Args(task_id="task-1"),
        PolicyContext(proposed_call_count=6, task_id="task-1"),
    )

    assert decision.execute is False
    assert decision.error is not None
    assert decision.error.code == "TOOL_CALL_LIMIT_REACHED"


def test_tool_outside_skill_allowlist_is_denied() -> None:
    from mo_api.agents.policy import AgentPolicyGuard, PolicyContext

    tool = _tool()
    decision = AgentPolicyGuard().evaluate(
        _skill(),
        tool,
        _Args(task_id="task-1"),
        PolicyContext(proposed_call_count=1, task_id="task-1"),
    )

    assert decision.execute is False
    assert decision.error is not None
    assert decision.error.code == "TOOL_NOT_ALLOWED"


def test_high_risk_and_final_strong_recommendation_require_approval() -> None:
    from mo_api.agents.policy import AgentPolicyGuard, PolicyContext

    high_risk = _tool(risk="high")
    high_decision = AgentPolicyGuard().evaluate(
        _skill(high_risk.qualified_name),
        high_risk,
        _Args(task_id="task-1"),
        PolicyContext(proposed_call_count=1, task_id="task-1"),
    )
    low_risk = _tool(risk="low")
    recommendation_decision = AgentPolicyGuard().evaluate(
        _skill(low_risk.qualified_name),
        low_risk,
        _Args(task_id="task-1"),
        PolicyContext(
            proposed_call_count=1,
            task_id="task-1",
            final_strong_recommendation=True,
        ),
    )

    assert high_decision.requires_approval is True
    assert recommendation_decision.requires_approval is True
    assert high_decision.execute is False


def test_low_risk_allowed_tool_can_execute() -> None:
    from mo_api.agents.policy import AgentPolicyGuard, PolicyContext

    tool = _tool(risk="low")
    decision = AgentPolicyGuard().evaluate(
        _skill(tool.qualified_name),
        tool,
        _Args(task_id="task-1"),
        PolicyContext(proposed_call_count=1, task_id="task-1"),
    )

    assert decision.execute is True
    assert decision.requires_approval is False


def test_non_pending_claim_requires_resolvable_task_evidence() -> None:
    from mo_api.agents.policy import (
        AgentResearchClaim,
        EvidenceDescriptor,
        validate_assistant_claims,
    )

    missing = validate_assistant_claims(
        [
            AgentResearchClaim(
                task_id="task-1",
                label=ClaimLabel.FACT,
                text="The method is reproducible",
                evidence_ids=[],
            )
        ],
        evidence={},
    )
    wrong_task = validate_assistant_claims(
        [
            AgentResearchClaim(
                task_id="task-1",
                label=ClaimLabel.INFERENCE,
                text="The implementation is mature",
                evidence_ids=["evidence-2"],
            )
        ],
        evidence={
            "evidence-2": EvidenceDescriptor(
                id="evidence-2", task_id="task-2", source_type="repo_file"
            )
        },
    )

    assert missing[0].code == "EVIDENCE_REQUIRED"
    assert wrong_task[0].code == "EVIDENCE_REQUIRED"


def test_pending_claim_needs_no_evidence_but_reproduction_success_needs_run_log() -> None:
    from mo_api.agents.policy import (
        AgentResearchClaim,
        EvidenceDescriptor,
        validate_assistant_claims,
    )

    pending_errors = validate_assistant_claims(
        [
            AgentResearchClaim(
                task_id="task-1",
                label=ClaimLabel.PENDING,
                text="Reproduction status is unknown",
                evidence_ids=[],
            )
        ],
        evidence={},
    )
    no_run_log = validate_assistant_claims(
        [
            AgentResearchClaim(
                task_id="task-1",
                label=ClaimLabel.FACT,
                text="Reproduction succeeded",
                evidence_ids=["evidence-1"],
                claims_reproduction_success=True,
            )
        ],
        evidence={
            "evidence-1": EvidenceDescriptor(
                id="evidence-1", task_id="task-1", source_type="repo_file"
            )
        },
    )

    assert pending_errors == []
    assert no_run_log[0].code == "RUN_LOG_REQUIRED"


def test_pending_reproduction_flag_still_needs_a_run_log() -> None:
    from mo_api.agents.policy import (
        AgentResearchClaim,
        EvidenceDescriptor,
        validate_assistant_claims,
    )

    pending_flag = validate_assistant_claims(
        [
            AgentResearchClaim(
                task_id="",
                label=ClaimLabel.PENDING,
                text="已经复现成功",
                evidence_ids=["nbchunk:s1"],
                claims_reproduction_success=True,
            )
        ],
        evidence={
            "nbchunk:s1": EvidenceDescriptor(
                id="nbchunk:s1", task_id="__notebook__", source_type="notebook_source"
            )
        },
    )
    missing_and_flag = validate_assistant_claims(
        [
            AgentResearchClaim(
                task_id="task-1",
                label=ClaimLabel.FACT,
                text="已经复现成功",
                evidence_ids=[],
                claims_reproduction_success=True,
            )
        ],
        evidence={},
    )
    run_log = validate_assistant_claims(
        [
            AgentResearchClaim(
                task_id="task-1",
                label=ClaimLabel.FACT,
                text="已经复现成功",
                evidence_ids=["run-1"],
                claims_reproduction_success=True,
            )
        ],
        evidence={
            "run-1": EvidenceDescriptor(
                id="run-1", task_id="task-1", source_type="run_log"
            )
        },
    )

    assert any(error.code == "RUN_LOG_REQUIRED" for error in pending_flag)
    assert any(error.code == "RUN_LOG_REQUIRED" for error in missing_and_flag)
    assert run_log == []
    print("pending reproduction without run log refused")
    print("reproduction check survives other evidence errors")
    print("run log fact passes")
