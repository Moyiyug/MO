"""ReportContext 聚合：统一拉取报告生成所需的所有数据。"""

from __future__ import annotations

import hashlib
import json

from pydantic import BaseModel, Field

from ..models.comparison import ComparisonMatrix
from ..models.events import NodeEvent
from ..models.evidence import EvidenceItem
from ..models.plan import Plan
from ..models.repo import RepoCard
from ..models.report_seed import ReportSectionSeed
from ..models.reproducibility import ReproducibilityReport
from ..models.task import TaskResponse
from ..storage.repositories import (
    ComparisonRepository,
    EventRepository,
    EvidenceRepository,
    PlanRepository,
    ReportSectionSeedRepository,
    ReproducibilityRepository,
    RepoCardRepository,
    TaskRepository,
)


class ReportContext(BaseModel):
    """一次报告生成的全部输入数据。"""

    task: TaskResponse
    plan: Plan | None = None
    plan_version: int | None = None
    plan_approved: bool = False
    events: list[NodeEvent] = Field(default_factory=list)
    repo_cards: list[RepoCard] = Field(default_factory=list)
    evidence_items: list[EvidenceItem] = Field(default_factory=list)
    comparison: ComparisonMatrix | None = None
    reproducibility: ReproducibilityReport | None = None
    report_seeds: list[ReportSectionSeed] = Field(default_factory=list)

    def source_fingerprint(self, version: int | None = None) -> str:
        """Hash the research consumer payload. Version 1 is the historical algorithm."""
        return source_fingerprint(self.research_consumer_payload(version))

    def research_consumer_payload(self, version: int | None = None) -> dict[str, object]:
        selected = _CURRENT_FINGERPRINT_VERSION if version is None else version
        if selected == 1:
            return self._fingerprint_payload_v1()
        if selected == 2:
            return self._fingerprint_payload_v2()
        raise ValueError(f"unsupported fingerprint version: {selected}")

    def _fingerprint_payload_v1(self) -> dict[str, object]:
        task_input = _task_research_input(self)
        evidence = [
            {
                "id": item.id,
                "content_hash": source_fingerprint(item.model_dump(mode="json")),
            }
            for item in sorted(self.evidence_items, key=lambda item: item.id)
        ]
        return {
            "task": task_input,
            "plan": self.plan.model_dump(mode="json") if self.plan else None,
            "plan_version": self.plan_version,
            "plan_approved": self.plan_approved,
            "evidence": evidence,
            "repo_cards": [
                {
                    "id": card.id,
                    "content_hash": source_fingerprint(card.model_dump(mode="json")),
                }
                for card in sorted(self.repo_cards, key=lambda card: card.id)
            ],
            "comparison": (
                source_fingerprint(self.comparison.model_dump(mode="json"))
                if self.comparison
                else None
            ),
            "reproducibility": (
                source_fingerprint(self.reproducibility.model_dump(mode="json"))
                if self.reproducibility
                else None
            ),
            "report_seed_timestamps": [
                {
                    "id": seed.id,
                    "created_at": seed.created_at.isoformat(),
                    "updated_at": seed.updated_at.isoformat() if seed.updated_at else None,
                }
                for seed in sorted(self.report_seeds, key=lambda seed: seed.id)
            ],
        }

    def _fingerprint_payload_v2(self) -> dict[str, object]:
        seeds = [
            projected
            for projected in (
                _seed_research_content(seed)
                for seed in sorted(
                    self.report_seeds,
                    key=lambda seed: (seed.section_key, seed.node, seed.id),
                )
            )
            if projected is not None
        ]
        task_input = _task_research_input(self)
        if "experiment_design" in self.task.research_contract:
            task_input["experiment_design"] = self.task.research_contract["experiment_design"]
        return {
            "fingerprint_version": 2,
            "task": task_input,
            "plan": _plan_research_content(self.plan) if self.plan else None,
            "plan_version": self.plan_version,
            "plan_approved": self.plan_approved,
            "evidence": [
                _evidence_research_content(item)
                for item in sorted(self.evidence_items, key=lambda item: item.id)
            ],
            "repo_cards": [
                card.model_dump(mode="json")
                for card in sorted(self.repo_cards, key=lambda card: card.id)
            ],
            "comparison": (
                self.comparison.model_dump(mode="json", exclude={"generated_at"})
                if self.comparison
                else None
            ),
            "reproducibility": (
                self.reproducibility.model_dump(mode="json", exclude={"generated_at"})
                if self.reproducibility
                else None
            ),
            "report_seeds": seeds,
        }


_CURRENT_FINGERPRINT_VERSION = 2
_EXECUTION_STATUS_KEYS = frozenset(
    {"event_count", "completed_nodes", "failed_nodes", "status", "node_status", "node_statuses"}
)
_EVIDENCE_RESEARCH_FIELDS = {
    "id",
    "task_id",
    "source_type",
    "source_uri",
    "locator",
    "quote_or_summary",
    "strength",
    "material_type",
}


def source_fingerprint(payload: dict[str, object]) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return f"sha256:{hashlib.sha256(raw.encode('utf-8')).hexdigest()}"


def _canonical_research_payload(payload: dict[str, object]) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def stored_artifacts_describe_current_research(context: ReportContext, artifacts) -> bool:
    """True when stored artifacts still describe this research context.

    A captured payload must match ``research_consumer_payload(version=2)``.
    Rows written before that capture omit it. Those rows are reused only when
    the brief and evidence they already store still match. Version 1 is not
    recomputed, and the missing payload is not backfilled.
    """
    if not artifacts:
        return False
    current = _canonical_research_payload(context.research_consumer_payload(version=2))
    missing_payload = False
    for artifact in artifacts.values():
        stored = getattr(artifact.provenance, "research_consumer_payload", None)
        if not isinstance(stored, dict):
            missing_payload = True
            continue
        if _canonical_research_payload(stored) != current:
            return False
    if not missing_payload:
        return True
    return _recorded_research_still_matches(context, artifacts)


def _recorded_research_still_matches(context: ReportContext, artifacts) -> bool:
    """Compare the brief and evidence a pre-capture artifact already stored."""
    from ..models.research_artifact import ArtifactType

    brief = artifacts.get(ArtifactType.RESEARCH_BRIEF)
    evidence_map = artifacts.get(ArtifactType.EVIDENCE_MAP)
    if brief is None or evidence_map is None:
        return False
    if getattr(brief.payload, "research_question", None) != context.task.goal:
        return False
    if context.plan is not None and list(getattr(brief.payload, "objectives", [])) != [
        context.plan.task_summary
    ]:
        return False
    claims = {claim.id: claim.claim for claim in evidence_map.claims}
    evidence_ids = [item.id for item in context.evidence_items]
    if set(evidence_ids) != set(evidence_map.evidence_ids):
        return False
    return all(
        claims.get(f"source-{item.id}") == item.quote_or_summary
        for item in context.evidence_items
    )


def _task_research_input(context: ReportContext) -> dict[str, object]:
    task = context.task
    return {
        "goal": task.goal,
        "repo_urls": task.repo_urls,
        "paper_urls": task.paper_urls,
        "output_language": task.output_language.value,
        "template": task.template,
        "permissions": task.permissions.model_dump(mode="json"),
    }


def _plan_research_content(plan: Plan) -> dict[str, object]:
    payload = plan.model_dump(mode="json", exclude={"created_at"})
    payload["proposed_steps"] = [
        {key: value for key, value in step.items() if key != "status"}
        for step in payload.get("proposed_steps") or []
    ]
    return payload


def _evidence_research_content(item: EvidenceItem) -> dict[str, object]:
    return item.model_dump(mode="json", include=_EVIDENCE_RESEARCH_FIELDS)


def _seed_research_content(seed: ReportSectionSeed) -> dict[str, object] | None:
    """Writing seeds keep research content. execution_summary keeps source facts only."""
    if seed.section_key == "execution_summary":
        retained = {
            key: value
            for key, value in seed.structured_data.items()
            if key not in _EXECUTION_STATUS_KEYS
        }
        if not retained:
            return None
        return {
            "section_key": seed.section_key,
            "node": seed.node,
            "structured_data": retained,
        }
    return {
        "section_key": seed.section_key,
        "node": seed.node,
        "title": seed.title,
        "narrative_seed": seed.narrative_seed,
        "structured_data": seed.structured_data,
        "evidence_ids": list(seed.evidence_ids),
        "warnings": list(seed.warnings),
    }


class ReportContextService:
    """从各 Repository 聚合 ReportContext。"""

    def __init__(self, session) -> None:
        self.session = session

    def build(self, task_id: str) -> ReportContext:
        task_repo = TaskRepository(self.session)
        task = task_repo.get(task_id)
        if task is None:
            raise ValueError("task not found")
        plan_repo = PlanRepository(self.session)
        plan_row = plan_repo.get_latest_row(task_id)
        return ReportContext(
            task=task,
            plan=plan_repo.get_latest_by_task(task_id),
            plan_version=plan_row.version if plan_row else None,
            plan_approved=bool(plan_row.approved) if plan_row else False,
            events=EventRepository(self.session).list_since(task_id, 0),
            repo_cards=RepoCardRepository(self.session).list_by_task(task_id),
            evidence_items=EvidenceRepository(self.session).list_by_task(task_id),
            comparison=ComparisonRepository(self.session).get_by_task(task_id),
            reproducibility=ReproducibilityRepository(self.session).get_by_task(task_id),
            report_seeds=ReportSectionSeedRepository(self.session).list_by_task(task_id),
        )
