"""Freeze an approved plan into a ResearchContract. No model calls."""

from __future__ import annotations

from ..models.report_support import PlanFieldRef, ResearchContract
from ..services.report_context import ReportContext, source_fingerprint

_TEMPLATES = (
    "research_landscape",
    "reproduction_review",
    "method_selection",
    "experiment_planning",
)


class ResearchContractError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.issue_codes = (code,)


def goal_plan_field(contract: ResearchContract) -> PlanFieldRef:
    """Project contract.goal separately from time and permission constraints."""
    return PlanFieldRef(
        plan_id=contract.plan_id,
        plan_version=contract.plan_version,
        pointer="/goal",
        value_hash=source_fingerprint({"value": contract.goal}),
    )


def freeze_research_contract(context: ReportContext) -> ResearchContract:
    plan = context.plan
    if (
        plan is None
        or context.plan_version is None
        or context.plan_version < 1
        or not context.plan_approved
    ):
        raise ResearchContractError(
            "SUPPORT_PLAN_INVALID",
            "an approved plan version is required",
        )
    template = context.task.template or "research_landscape"
    if template not in _TEMPLATES:
        raise ResearchContractError(
            "SUPPORT_PLAN_INVALID",
            "report template is not a canonical research template",
        )
    language = context.task.output_language.value
    if language not in {"zh", "en"}:
        raise ResearchContractError("SUPPORT_PLAN_INVALID", "output language is invalid")
    constraints = tuple(
        PlanFieldRef(
            plan_id=plan.id,
            plan_version=context.plan_version,
            pointer=f"/confirmed_context/{index}",
            value_hash=source_fingerprint({"value": item}),
        )
        for index, item in enumerate(plan.confirmed_context)
    )
    approved = tuple(dict.fromkeys([*context.task.repo_urls, *context.task.paper_urls]))
    payload = {
        "task_id": context.task.task_id,
        "plan_id": plan.id,
        "plan_version": context.plan_version,
        "goal": context.task.goal,
        "template": template,
        "output_language": language,
        "approved_objects": list(approved),
        "confirmed_constraints": [item.model_dump(mode="json") for item in constraints],
        "unknowns": list(plan.unknowns),
    }
    return ResearchContract(
        task_id=context.task.task_id,
        plan_id=plan.id,
        plan_version=context.plan_version,
        goal=context.task.goal,
        template=template,  # type: ignore[arg-type]
        output_language=language,  # type: ignore[arg-type]
        approved_objects=approved,
        confirmed_constraints=constraints,
        unknowns=tuple(plan.unknowns),
        fingerprint=source_fingerprint(payload),
    )
