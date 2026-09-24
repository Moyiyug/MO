"""Section, artifact, and full-report regeneration share the scope and closure gates."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlmodel import Session, select

from mo_api.models.enums import TaskStatus
from mo_api.models.report_recovery import ApprovedBudget
from mo_api.models.report_regeneration import RegenerationPlan
from mo_api.models.report_v3 import RegenerateArtifactRequest, RegenerateSectionRequest
from mo_api.models.research_artifact import ArtifactType
from mo_api.services.report_context import source_fingerprint
from mo_api.services.report_v3_regeneration import ReportV3Error, ResearchReportRegenerationService
from mo_api.storage.repositories import TaskRepository
from mo_api.storage.tables import ReportRegenerationPlanTable, TaskTable

NOW = datetime(2026, 9, 24, tzinfo=timezone.utc)


class _ForbiddenBuilder:
    async def build_one_enhanced(self, *args, **kwargs):
        raise AssertionError("artifact rebuild ran")

    async def build_all_enhanced(self, *args, **kwargs):
        raise AssertionError("full rebuild ran")


class _ForbiddenPipeline:
    def __init__(self, *args, **kwargs):
        raise AssertionError("reader pipeline ran")


def _service(session: Session) -> ResearchReportRegenerationService:
    return ResearchReportRegenerationService(
        session,
        builder_registry=_ForbiddenBuilder(),
        reader_pipeline_factory=_ForbiddenPipeline,
    )


def _task(session: Session, task_id: str, status: TaskStatus) -> None:
    session.add(
        TaskTable(
            id=task_id,
            goal="Compare methods",
            repo_urls=["https://github.com/owner/repo-a"],
            paper_urls=[],
            output_language="en",
            template="method_selection",
            permissions={},
            status=status.value,
            created_at=NOW,
        )
    )
    session.commit()


@pytest.mark.asyncio
async def test_three_entries_block_scope_change_before_rewrite(engine):
    task_id = "regen-scope"
    with Session(engine) as session:
        _task(session, task_id, TaskStatus.REVIEW_REQUIRED)
        service = _service(session)
        with pytest.raises(ReportV3Error) as section_error:
            await service.regenerate_section(
                task_id,
                "conclusion",
                RegenerateSectionRequest(
                    base_version=1,
                    feedback="Change the research scope.",
                    idempotency_key="section-scope-entry-01",
                ),
            )
        assert section_error.value.code == "RESEARCH_REPLAN_REQUIRED"
        assert TaskRepository(session).get(task_id).status is TaskStatus.REPLANNING

        with pytest.raises(ReportV3Error) as artifact_error:
            await service.regenerate_artifact(
                task_id,
                ArtifactType.DECISION_MEMO,
                RegenerateArtifactRequest(
                    base_version=1,
                    feedback="Redefine the research question.",
                    idempotency_key="artifact-scope-entry-01",
                ),
            )
        assert artifact_error.value.code == "RESEARCH_REPLAN_REQUIRED"

        with pytest.raises(ReportV3Error) as full_error:
            await service.regenerate_full(task_id)
        assert full_error.value.code == "RESEARCH_REPLAN_REQUIRED"
        assert TaskRepository(session).get(task_id).status is TaskStatus.REPLANNING


@pytest.mark.asyncio
async def test_targeted_entries_require_explicit_full_rebuild(engine):
    task_id = "regen-full-code"
    feedback = "Rebuild the entire report."
    with Session(engine) as session:
        _task(session, task_id, TaskStatus.REVIEW_REQUIRED)
        service = _service(session)
        with pytest.raises(ReportV3Error) as section_error:
            await service.regenerate_section(
                task_id,
                "conclusion",
                RegenerateSectionRequest(
                    base_version=1,
                    feedback=feedback,
                    idempotency_key="section-full-entry-01",
                ),
            )
        assert section_error.value.code == "FULL_REGENERATION_REQUIRED"
        with pytest.raises(ReportV3Error) as artifact_error:
            await service.regenerate_artifact(
                task_id,
                ArtifactType.METHOD_ASSESSMENT,
                RegenerateArtifactRequest(
                    base_version=1,
                    feedback=feedback,
                    idempotency_key="artifact-full-entry-01",
                ),
            )
        assert artifact_error.value.code == "FULL_REGENERATION_REQUIRED"
        assert TaskRepository(session).get(task_id).status is TaskStatus.REVIEW_REQUIRED


@pytest.mark.asyncio
async def test_expanded_closure_saves_candidate_and_stops(engine):
    task_id = "regen-expand"
    with Session(engine) as session:
        _task(session, task_id, TaskStatus.REVIEW_REQUIRED)
        approved = RegenerationPlan(
            id="plan-narrow",
            task_id=task_id,
            base_snapshot_version=1,
            contract_fingerprint="sha256:" + "a" * 64,
            target_kind="section",
            target_key="method_comparison",
            feedback_id="feedback-narrow",
            feedback_category="accuracy",
            owner_artifact_type=ArtifactType.METHOD_ASSESSMENT,
            artifact_types_to_rebuild=(ArtifactType.METHOD_ASSESSMENT,),
            rewrite_sections=("method_comparison",),
            revalidate_sections=(),
            reuse_sections=tuple(
                key for key in (
                    "conclusion",
                    "problem_framing",
                    "research_landscape",
                    "gaps_and_contradictions",
                    "experiment_plan",
                    "decision_path",
                    "limitations_and_references",
                )
            ),
            proposed_budget=ApprovedBudget(
                max_logical_calls=1,
                max_transport_attempts=1,
                max_wall_seconds=60,
            ),
            fingerprint="",
            status="approved",
        )
        approved = approved.model_copy(
            update={
                "fingerprint": source_fingerprint(
                    approved.model_dump(mode="json", exclude={"fingerprint"})
                )
            }
        )
        session.add(
            ReportRegenerationPlanTable(
                id=approved.id,
                task_id=task_id,
                idempotency_key="narrow-plan-0001",
                payload_hash=approved.fingerprint,
                plan=approved.model_dump(mode="json"),
                status="approved",
            )
        )
        session.commit()
        service = _service(session)
        with pytest.raises(ReportV3Error) as expanded:
            await service.regenerate_section(
                task_id,
                "method_comparison",
                RegenerateSectionRequest(
                    base_version=1,
                    feedback="Correct the comparison claim.",
                    feedback_category="accuracy",
                    idempotency_key="section-expand-0001",
                    approved_regeneration_plan_id=approved.id,
                    expected_plan_fingerprint=approved.fingerprint,
                ),
            )
        assert expanded.value.code == "REGENERATION_APPROVAL_REQUIRED"


class _RecordingBuilder:
    def __init__(self, session: Session) -> None:
        self.session = session
        self.built: list[ArtifactType] = []

    async def build_one_enhanced(self, artifact_type, request):
        from mo_api.storage.research_artifact_repository import (
            ArtifactCandidate,
            ResearchArtifactRepository,
        )

        self.built.append(artifact_type)
        latest = ResearchArtifactRepository(self.session).get_latest(
            request.context.task.task_id, artifact_type
        )
        assert latest is not None
        return ArtifactCandidate(
            task_id=latest.task_id,
            artifact_type=latest.artifact_type,
            schema_version=latest.schema_version,
            payload=latest.payload,
            claims=list(latest.claims),
            evidence_ids=list(latest.evidence_ids),
            provenance=latest.provenance,
            created_at=latest.created_at,
        )

    async def build_all_enhanced(self, *args, **kwargs):
        raise AssertionError("full rebuild ran")


class _RewritingPipeline:
    def __init__(self, session: Session, **kwargs) -> None:
        self.session = session
        self.kwargs = kwargs

    async def generate(self, task_id: str):
        import uuid

        from mo_api.models.report_v3 import (
            QualityDimension,
            QualityDimensionResult,
            ReportQualityEvaluation,
            ReportSnapshotStatus,
        )
        from mo_api.storage.report_v3_repository import (
            ReportQualityEvaluationRepository,
            ReportSnapshotRepository,
        )

        repository = ReportSnapshotRepository(self.session)
        base = repository.get_latest(task_id)
        assert base is not None
        rewritten = base.model_copy(
            update={
                "id": uuid.uuid4().hex,
                "sections": [
                    section.model_copy(update={"markdown": f"rewritten:{section.key}"})
                    for section in base.sections
                ],
                "markdown": "rewritten-all",
                "status": ReportSnapshotStatus.DRAFT,
                "created_at": NOW,
            }
        )
        saved = repository.create_next(
            rewritten,
            expected_base_version=self.kwargs.get("expected_snapshot_base_version"),
        )
        ReportQualityEvaluationRepository(self.session).add(
            ReportQualityEvaluation(
                id=uuid.uuid4().hex,
                snapshot_id=saved.id,
                task_id=task_id,
                evaluator_version="deterministic-v1",
                deterministic_gate_passed=True,
                dimensions=[
                    QualityDimensionResult(dimension=dimension, score=80)
                    for dimension in QualityDimension
                ],
                aggregate_score=80,
                created_at=NOW,
            )
        )
        self.session.commit()
        return saved


def _section_markdown(session: Session, task_id: str) -> dict[str, str]:
    from mo_api.storage.report_v3_repository import ReportSnapshotRepository

    snapshot = ReportSnapshotRepository(session).get_latest(task_id)
    assert snapshot is not None
    return {section.key: section.markdown for section in snapshot.sections}


@pytest.mark.asyncio
async def test_service_keeps_reuse_bytes_and_rechecks_comparison_consumers(engine):
    from mo_api.models.report_v3 import (
        ArtifactReference,
        ReportSectionV3,
        ReportSnapshot,
        ReportSnapshotProvenance,
        ReportSnapshotStatus,
    )
    from mo_api.services.report_v3_renderer import SECTION_ARTIFACT_OWNER
    from mo_api.storage.report_v3_repository import ReportSnapshotRepository
    from mo_api.tests.unit.test_reader_report_pipeline import _seed_approved_context
    from mo_api.tests.unit.test_report_support_v2 import _artifacts

    task_id = "t1"
    with Session(engine) as session:
        _seed_approved_context(session)
        _context, artifacts = _artifacts(session)
        ReportSnapshotRepository(session).create_next(
            ReportSnapshot(
                id="base-snapshot",
                task_id=task_id,
                version=1,
                report_template="method_selection",
                artifact_references=[
                    ArtifactReference(
                        artifact_type=kind,
                        artifact_id=artifact.id,
                        version=artifact.version,
                    )
                    for kind, artifact in artifacts.items()
                ],
                sections=[
                    ReportSectionV3(
                        key=key,  # type: ignore[arg-type]
                        title=key,
                        markdown=f"bytes:{key}",
                        primary_artifact_type=SECTION_ARTIFACT_OWNER[key],
                    )
                    for key in (
                        "conclusion",
                        "problem_framing",
                        "research_landscape",
                        "method_comparison",
                        "gaps_and_contradictions",
                        "experiment_plan",
                        "decision_path",
                        "limitations_and_references",
                    )
                ],
                markdown="base",
                status=ReportSnapshotStatus.DRAFT,
                provenance=ReportSnapshotProvenance(
                    renderer_name="test",
                    renderer_version="1",
                    source_fingerprint="sha256:base",
                ),
                created_at=NOW,
                reader_ready=True,
                quality_evaluation_id="base-eval",
            )
        )
        session.commit()
        builder = _RecordingBuilder(session)
        service = ResearchReportRegenerationService(
            session,
            builder_registry=builder,
            reader_pipeline_factory=_RewritingPipeline,
        )
        await service.regenerate_section(
            task_id,
            "conclusion",
            RegenerateSectionRequest(
                base_version=1,
                feedback="Remove the repeated wording.",
                feedback_category="repetition",
                idempotency_key="style-bytes-0001",
            ),
        )
        styled = _section_markdown(session, task_id)
        assert styled["conclusion"] == "rewritten:conclusion"
        assert styled["method_comparison"] == "bytes:method_comparison"
        assert styled["problem_framing"] == "bytes:problem_framing"
        assert builder.built == []

        comparison_builder = _RecordingBuilder(session)
        comparison = ResearchReportRegenerationService(
            session,
            builder_registry=comparison_builder,
            reader_pipeline_factory=_RewritingPipeline,
        )
        await comparison.regenerate_section(
            task_id,
            "method_comparison",
            RegenerateSectionRequest(
                base_version=2,
                feedback="Correct the comparison claim.",
                feedback_category="accuracy",
                idempotency_key="comparison-bytes-0001",
            ),
        )
        compared = _section_markdown(session, task_id)
        assert compared["method_comparison"] == "rewritten:method_comparison"
        assert compared["conclusion"] == "rewritten:conclusion"
        assert compared["decision_path"] == "rewritten:decision_path"
        assert compared["problem_framing"] == "bytes:problem_framing"
        assert compared["experiment_plan"] == "bytes:experiment_plan"
        assert comparison_builder.built == [ArtifactType.METHOD_ASSESSMENT]
