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

    def source_fingerprint(self) -> str:
        task_input = {
            "goal": self.task.goal,
            "repo_urls": self.task.repo_urls,
            "paper_urls": self.task.paper_urls,
            "output_language": self.task.output_language.value,
            "template": self.task.template,
            "permissions": self.task.permissions.model_dump(mode="json"),
        }
        evidence = [
            {
                "id": item.id,
                "content_hash": source_fingerprint(item.model_dump(mode="json")),
            }
            for item in sorted(self.evidence_items, key=lambda item: item.id)
        ]
        payload: dict[str, object] = {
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
        return source_fingerprint(payload)


def source_fingerprint(payload: dict[str, object]) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return f"sha256:{hashlib.sha256(raw.encode('utf-8')).hexdigest()}"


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
