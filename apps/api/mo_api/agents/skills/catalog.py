"""Immutable version-1 Agent skill catalog (PRD F-017)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class SkillDefinition(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    version: str
    purpose: str
    allowed_tools: frozenset[str]
    stop_conditions: tuple[str, ...]
    response_rules: tuple[str, ...]


class SkillCatalog:
    def __init__(self, skills: list[SkillDefinition]) -> None:
        self._skills = {(skill.id, skill.version): skill for skill in skills}
        if len(self._skills) != len(skills):
            raise ValueError("duplicate skill id/version")

    def get(self, skill_id: str, version: str) -> SkillDefinition:
        try:
            return self._skills[(skill_id, version)]
        except KeyError as exc:
            raise LookupError(f"unknown skill: {skill_id}@{version}") from exc

    def all(self) -> list[SkillDefinition]:
        return list(self._skills.values())


_RESEARCH_READ = frozenset(
    {
        "research_read.list_evidence@1",
        "research_read.search_repositories@1",
        "research_read.get_artifacts@1",
        "research_read.get_artifact_version@1",
        "research_read.compare_artifact_versions@1",
    }
)


def build_skill_catalog() -> SkillCatalog:
    skills = [
        SkillDefinition(
            id="task-workflow",
            version="1",
            purpose="Create, explain, and advance fixed MO research tasks.",
            allowed_tools=frozenset(
                {
                    "task_manage.create_task@1",
                    "task_manage.get_task@1",
                    "task_manage.list_tasks@1",
                    "plan_manage.get_plan@1",
                    "plan_manage.submit_clarifications@1",
                    "plan_manage.approve_plan@1",
                    "plan_manage.request_replan@1",
                    "execution_manage.start_execution@1",
                    "execution_manage.get_execution_status@1",
                    "execution_manage.resolve_step_approval@1",
                }
            ),
            stop_conditions=(
                "required clarification is missing",
                "an approval is required",
                "the task state rejects the requested transition",
            ),
            response_rules=(
                "Never describe a proposed tool call as completed.",
                "Link created or changed tasks in the final response.",
            ),
        ),
        SkillDefinition(
            id="evidence-qa",
            version="1",
            purpose="Answer from persisted evidence and expose evidence gaps.",
            allowed_tools=_RESEARCH_READ,
            stop_conditions=("required evidence is missing",),
            response_rules=(
                "Non-pending research claims require evidence IDs.",
                "Describe missing evidence as a gap, not as a fact.",
            ),
        ),
        SkillDefinition(
            id="literature-scout",
            version="1",
            purpose="Inspect existing sources and plan bounded literature discovery.",
            allowed_tools=_RESEARCH_READ,
            stop_conditions=(
                "network or paid retrieval requires approval",
                "the research scope is ambiguous",
            ),
            response_rules=(
                "Do not claim an unexecuted search produced sources.",
                "Return a concrete next action when retrieval is unavailable.",
            ),
        ),
        SkillDefinition(
            id="research-design",
            version="1",
            purpose="Turn questions, evidence, and constraints into testable designs.",
            allowed_tools=_RESEARCH_READ
            | frozenset({"report_manage.get_quality@1"}),
            stop_conditions=("critical evidence or constraints are missing",),
            response_rules=(
                "Hypotheses must include falsification criteria.",
                "Distinguish inference and recommendation from fact.",
            ),
        ),
        SkillDefinition(
            id="report-critic",
            version="1",
            purpose="Critique report coverage, evidence, contradictions, and actionability.",
            allowed_tools=_RESEARCH_READ
            | frozenset(
                {
                    "report_manage.get_report@1",
                    "report_manage.get_quality@1",
                }
            ),
            stop_conditions=("the requested report version does not exist",),
            response_rules=(
                "Never bypass a Report V3 confirmation gate.",
                "Expose blocking quality issues before aggregate scores.",
            ),
        ),
    ]
    return SkillCatalog(skills)
