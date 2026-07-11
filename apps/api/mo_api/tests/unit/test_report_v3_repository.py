from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlmodel import Session

from mo_api.models.report_v3 import (
    ArtifactReference,
    QualityDimension,
    QualityDimensionResult,
    ReportFeedback,
    ReportQualityEvaluation,
    ReportSnapshot,
    ReportSnapshotProvenance,
    ReportSnapshotStatus,
)
from mo_api.models.research_artifact import ArtifactType, AuthoringSource
from mo_api.models.research_generation import GenerationOperationStatus, ResearchGenerationOperation
from mo_api.storage.report_v3_repository import (
    GenerationOperationAmbiguous,
    ReportFeedbackRepository,
    ReportQualityEvaluationRepository,
    ReportSnapshotRepository,
    ResearchGenerationOperationRepository,
    SnapshotVersionConflict,
)


NOW = datetime.now(timezone.utc)


def _snapshot(task_id: str = "t1") -> ReportSnapshot:
    return ReportSnapshot(
        id=uuid.uuid4().hex, task_id=task_id, version=1, report_template="method_selection",
        artifact_references=[ArtifactReference(artifact_type=ArtifactType.RESEARCH_BRIEF, artifact_id="a1", version=1)],
        sections=[], markdown="# Report", status=ReportSnapshotStatus.DRAFT,
        provenance=ReportSnapshotProvenance(renderer_name="v3", renderer_version="1", source_fingerprint="sha256:x"),
        created_at=NOW,
    )


def _evaluation(snapshot_id: str = "s1") -> ReportQualityEvaluation:
    return ReportQualityEvaluation(
        id="q1", snapshot_id=snapshot_id, task_id="t1", evaluator_version="deterministic-v1",
        deterministic_gate_passed=True,
        dimensions=[QualityDimensionResult(dimension=item, score=80) for item in QualityDimension],
        aggregate_score=80, created_at=NOW,
    )


def _operation(status=GenerationOperationStatus.RUNNING, fingerprint="sha256:x"):
    return ResearchGenerationOperation(
        operation_key="operation-1", task_id="t1", owner="worker-1",
        target_kind="report", target_key="full", input_fingerprint=fingerprint,
        status=status, started_at=NOW,
    )


def test_snapshot_versions_append_and_reject_stale_base(engine):
    with Session(engine) as session:
        repo = ReportSnapshotRepository(session)
        first = repo.create_next(_snapshot())
        session.commit()
        second = repo.create_next(_snapshot(), expected_base_version=1)
        session.commit()
        assert [item.version for item in repo.list_versions("t1")] == [2, 1]
        assert second.supersedes_id == first.id
        with pytest.raises(SnapshotVersionConflict):
            repo.create_next(_snapshot(), expected_base_version=1)


def test_quality_feedback_and_operation_round_trip_without_internal_commit(engine):
    feedback = ReportFeedback(
        id="f1", task_id="t1", target_kind="artifact", target_key="research_brief",
        base_version=1, feedback="improve", idempotency_key="feedback-1",
        authoring_source=AuthoringSource.USER_REVISION, created_at=NOW,
    )
    with Session(engine) as session:
        quality_repo = ReportQualityEvaluationRepository(session)
        feedback_repo = ReportFeedbackRepository(session)
        operation_repo = ResearchGenerationOperationRepository(session)
        quality_repo.add(_evaluation())
        feedback_repo.add(feedback)
        operation_repo.claim(_operation())
        session.commit()
        assert quality_repo.get("q1").evaluator_version == "deterministic-v1"
        assert feedback_repo.get_by_idempotency_key("t1", "feedback-1").id == "f1"
        assert operation_repo.get("operation-1").status is GenerationOperationStatus.RUNNING


def test_completed_same_fingerprint_is_reused_and_ambiguous_attempt_is_blocked(engine):
    with Session(engine) as session:
        repo = ResearchGenerationOperationRepository(session)
        repo.claim(_operation())
        repo.complete("operation-1", result_artifact_ids=["a1"], result_snapshot_id="s1", completed_at=NOW)
        session.commit()
        reused = repo.claim(_operation(fingerprint="sha256:x"))
        assert reused.status is GenerationOperationStatus.COMPLETED
        assert reused.result_snapshot_id == "s1"
        with pytest.raises(GenerationOperationAmbiguous):
            repo.claim(_operation(fingerprint="sha256:other"))


def test_needs_review_operation_blocks_retry_before_model_work(engine):
    with Session(engine) as session:
        repo = ResearchGenerationOperationRepository(session)
        repo.claim(_operation())
        repo.mark_needs_review("operation-1", error_summary="gateway failed", completed_at=NOW)
        session.commit()
        with pytest.raises(GenerationOperationAmbiguous):
            repo.claim(_operation())


def test_needs_review_sanitizes_and_bounds_long_error_summary(engine):
    with Session(engine) as session:
        repo = ResearchGenerationOperationRepository(session)
        repo.claim(_operation())
        updated = repo.mark_needs_review(
            "operation-1",
            error_summary="gateway failed: " + ("x" * 5000),
            completed_at=NOW,
        )
        session.commit()

        assert updated.status is GenerationOperationStatus.NEEDS_REVIEW
        assert updated.error_summary is not None
        assert len(updated.error_summary) <= 1000
        assert repo.get("operation-1").status is GenerationOperationStatus.NEEDS_REVIEW
