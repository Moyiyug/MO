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
            purpose=(
                "Create, explain, and advance fixed MO research tasks from a natural-language "
                "goal. Extract repo URLs, problem boundary, and comparison targets before create."
            ),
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
                    "research_read.search_repositories@1",
                }
            ),
            stop_conditions=(
                "required clarification is missing",
                "an approval is required",
                "the task state rejects the requested transition",
            ),
            response_rules=(
                "Never describe a proposed tool call as completed.",
                "Before create_task, restate goal, repo_urls, problem boundary, and comparison targets for user confirmation.",
                "create_task requires user approval; wait for the approval card.",
                "Link created or changed tasks in the final response.",
            ),
        ),
        SkillDefinition(
            id="evidence-qa",
            version="1",
            purpose=(
                "Answer questions about a bound research report using only the evidence ledger. "
                "Cite ledger evidence; mark unsupported answers as 推断."
            ),
            allowed_tools=_RESEARCH_READ
            | frozenset(
                {
                    "report_manage.get_report@1",
                    "report_manage.get_quality@1",
                }
            ),
            stop_conditions=("required evidence is missing",),
            response_rules=(
                "Non-pending research claims require evidence IDs.",
                "In content, cite evidence as [E01]/[E02] matching list_evidence order when possible; otherwise list evidence_ids in claims.",
                "If a statement lacks resolvable task-local evidence, label it 「推断」 and use claim label pending.",
                "Describe missing evidence as a gap, not as a fact.",
                "Prefer the bound task_id when one is provided for the turn.",
            ),
        ),
        SkillDefinition(
            id="literature-scout",
            version="1",
            purpose=(
                "Fill an evidence gap for a bound task: inspect existing sources, run a bounded "
                "paper scout round into the ledger, then propose updating the related report section."
            ),
            allowed_tools=_RESEARCH_READ
            | frozenset(
                {
                    "research_read.scout_papers@1",
                    "report_manage.get_report@1",
                    "report_manage.get_quality@1",
                    "report_manage.request_regeneration@1",
                }
            ),
            stop_conditions=(
                "network or paid retrieval requires approval",
                "the research scope is ambiguous",
            ),
            response_rules=(
                "Do not claim an unexecuted search produced sources.",
                "scout_papers and request_regeneration require user approval.",
                "Return a concrete next action when retrieval is unavailable.",
                "After new evidence lands, name which section should be regenerated and why.",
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
            purpose=(
                "Critique report coverage, evidence gaps, comparison-table missing scores, and "
                "citation mismatches; propose a single-sentence rewrite via section regeneration."
            ),
            allowed_tools=_RESEARCH_READ
            | frozenset(
                {
                    "report_manage.get_report@1",
                    "report_manage.get_quality@1",
                    "report_manage.request_regeneration@1",
                    "report_manage.rewrite_sentence@1",
                }
            ),
            stop_conditions=("the requested report version does not exist",),
            response_rules=(
                "Never bypass a Report V3 confirmation gate.",
                "Expose blocking quality issues before aggregate scores.",
                "On the first user ask for a review: only read report/quality/evidence, then answer with "
                "a numbered critique. Do NOT call request_regeneration or rewrite_sentence in that first turn.",
                "For each flaw, quote the exact sentence, name the canonical section_key "
                "(conclusion|problem_framing|research_landscape|method_comparison|gaps_and_contradictions|"
                "experiment_plan|decision_path|limitations_and_references — never the Chinese title), "
                "and give a rewrite suggestion.",
                "Only after the user explicitly confirms one sentence, call report_manage.rewrite_sentence "
                "(preferred) or request_regeneration with target_kind=section and that section_key.",
                "rewrite_sentence / request_regeneration require user approval; do not claim the rewrite "
                "finished until the tool succeeds.",
            ),
        ),
    ]
    return SkillCatalog(skills)
