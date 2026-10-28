"""DemoMode 服务：幂等种子离线演示任务（F-014）。"""

from __future__ import annotations

from sqlmodel import Session

from ..demo.fixtures import (
    DEMO_TASK_ID,
    build_demo_bundle,
    build_demo_drafts,
    build_demo_outline,
)
from ..models.report_v3 import (
    CANONICAL_SECTION_KEYS,
    ReportConclusionStatus,
    ReportSnapshotProvenance,
    ReportSnapshotStatus,
)
from ..models.task import TaskCreateResponse
from ..storage.report_v3_repository import (
    ReportQualityEvaluationRepository,
    ReportSnapshotRepository,
)
from ..storage.repositories import (
    ComparisonRepository,
    EventRepository,
    EvidenceRepository,
    ReproducibilityRepository,
    ReportRepository,
    RepoCardRepository,
    TaskRepository,
)
from ..storage.research_artifact_repository import ResearchArtifactRepository
from ..storage.tables import TaskTable
from ..models.enums import TaskStatus
from .reader_report_renderer import ReaderReadyReportRenderer
from .report_service import ReportService
from .report_v3_orchestration import ResearchReportOrchestrationService
from .research_quality import ReportQualityGate
from .state_machine import ensure_transition


class DemoService:
    def __init__(self, session: Session) -> None:
        self.session = session

    async def seed_demo_task(self, confirm: bool = True) -> TaskCreateResponse:
        """幂等写入 demo 任务及关联产物，返回固定 demo task_id。"""
        existing = self.session.get(TaskTable, DEMO_TASK_ID)
        latest = ReportSnapshotRepository(self.session).get_latest(DEMO_TASK_ID)
        if (
            existing is not None
            and existing.status == TaskStatus.DONE.value
            and latest is not None
            and latest.status is ReportSnapshotStatus.CONFIRMED
            and latest.reader_ready
        ):
            return TaskCreateResponse(task_id=DEMO_TASK_ID, status=TaskStatus.DONE)

        bundle = build_demo_bundle()
        task_data = bundle["task"]

        row = self.session.get(TaskTable, DEMO_TASK_ID)
        if row is None:
            row = TaskTable(**task_data)
            self.session.add(row)
        else:
            for key, value in task_data.items():
                setattr(row, key, value)
            self.session.add(row)
        self.session.commit()

        evidence_repo = EvidenceRepository(self.session)
        for item in bundle["evidence"]:
            if evidence_repo.get(item.id) is None:
                evidence_repo.create(item)

        repo_repo = RepoCardRepository(self.session)
        for card in bundle["repo_cards"]:
            if repo_repo.get(card.id) is None:
                repo_repo.create(card)

        ComparisonRepository(self.session).upsert_by_task(bundle["comparison"])
        ReproducibilityRepository(self.session).upsert_by_task(bundle["reproducibility"])
        ReportRepository(self.session).upsert_by_task(bundle["report"])

        event_repo = EventRepository(self.session)
        existing = event_repo.list_since(DEMO_TASK_ID, 0)
        if not existing:
            for event in bundle["node_events"]:
                event_repo.append(event)

        await ResearchReportOrchestrationService(
            self.session,
            allow_legacy_reader_fallback=True,
        ).generate_for_workflow(DEMO_TASK_ID)

        self._complete_demo_reader_report()
        # The workflow / plan pages read the latest plan; the demo task had none ("plan not found").
        # Written after report generation: with a plan present the orchestrator would take the paid LLM path.
        from ..models.plan import Plan
        from ..storage.repositories import PlanRepository

        plans = PlanRepository(self.session)
        if plans.get_latest_by_task(DEMO_TASK_ID) is None:
            plans.create(
                plan=Plan(
                    id=f"{DEMO_TASK_ID}_plan",
                    task_id=DEMO_TASK_ID,
                    task_summary=str(task_data.get("goal") or task_data.get("title") or "Demo"),
                    approval_required=False,
                ),
                version=1,
                thread_id=f"{DEMO_TASK_ID}_plan",
                approved=True,
            )

        if not confirm:
            return TaskCreateResponse(
                task_id=DEMO_TASK_ID, status=TaskStatus.REVIEW_REQUIRED
            )
        new_status = ReportService(self.session).confirm_report(DEMO_TASK_ID)
        return TaskCreateResponse(task_id=DEMO_TASK_ID, status=new_status)

    def _complete_demo_reader_report(self) -> None:
        """用固定文本生成 reader_ready 快照并通过确定性质量门，任务推进到 REVIEW_REQUIRED。"""
        snapshot_repo = ReportSnapshotRepository(self.session)
        draft = snapshot_repo.get_latest(DEMO_TASK_ID)
        if draft is None:
            raise RuntimeError("demo seed: generate_for_workflow 没有生成快照")
        artifact_repo = ResearchArtifactRepository(self.session)
        artifacts = {
            ref.artifact_type: artifact_repo.get_version(
                DEMO_TASK_ID, ref.artifact_type, ref.version
            )
            for ref in draft.artifact_references
        }
        anchor_claim = next(
            claim
            for artifact in artifacts.values()
            for claim in artifact.claims
            if claim.evidence_ids
        )
        snapshot = ReaderReadyReportRenderer().render(
            task_id=DEMO_TASK_ID,
            template="method_selection",
            artifacts=artifacts,
            outline=build_demo_outline(),
            drafts=build_demo_drafts(anchor_claim.id, list(anchor_claim.evidence_ids)),
            conclusion_status=ReportConclusionStatus.CONDITIONAL,
            section_evidence_counts={key: 1 for key in CANONICAL_SECTION_KEYS},
            generation_provenance=ReportSnapshotProvenance(
                renderer_name="demo-fixture",
                renderer_version="1",
                source_fingerprint="sha256:demo",
                generation_reason="workflow",
            ),
        )
        evaluation = ReportQualityGate("deterministic-v1").evaluate(
            task_id=DEMO_TASK_ID,
            snapshot_id=snapshot.id,
            artifacts=artifacts,
            evidence_items=EvidenceRepository(self.session).list_by_task(DEMO_TASK_ID),
            snapshot=snapshot,
            output_language="zh",
        )
        if evaluation.is_blocked or not evaluation.deterministic_gate_passed:
            raise RuntimeError(
                f"demo seed: 质量门未通过 {evaluation.blocking_issue_codes}"
            )
        snapshot = snapshot.model_copy(update={"quality_evaluation_id": evaluation.id})
        snapshot_repo.create_next(snapshot)
        ReportQualityEvaluationRepository(self.session).add(evaluation)
        self.session.commit()

        task_repo = TaskRepository(self.session)
        current = task_repo.get(DEMO_TASK_ID).status
        if current is not TaskStatus.REVIEW_REQUIRED:
            ensure_transition(current, TaskStatus.REVIEW_REQUIRED)
            task_repo.update_status(DEMO_TASK_ID, TaskStatus.REVIEW_REQUIRED)
        self.session.commit()
