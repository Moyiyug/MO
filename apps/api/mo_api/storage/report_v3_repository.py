"""Repositories for immutable Report V3 state and generation operations."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from ..models.report_v3 import ReportFeedback, ReportQualityEvaluation, ReportSnapshot
from ..models.research_generation import (
    GenerationOperationStatus,
    ResearchGenerationOperation,
    sanitize_generation_error_summary,
)
from .tables import (
    ReportFeedbackTable,
    ReportQualityEvaluationTable,
    ReportSnapshotTable,
    ResearchGenerationOperationTable,
)


class SnapshotVersionConflict(RuntimeError):
    pass


class QualityEvaluationConflict(RuntimeError):
    pass


class FeedbackIdempotencyConflict(RuntimeError):
    pass


class GenerationOperationAmbiguous(RuntimeError):
    pass


def _snapshot_to_row(snapshot: ReportSnapshot) -> ReportSnapshotTable:
    data = snapshot.model_dump(mode="json")
    return ReportSnapshotTable(
        id=snapshot.id, task_id=snapshot.task_id, version=snapshot.version,
        schema_version=snapshot.schema_version, report_template=snapshot.report_template,
        artifact_references=data["artifact_references"], sections=data["sections"],
        markdown=snapshot.markdown, pending_warnings=snapshot.pending_warnings,
        dependency_warnings=snapshot.dependency_warnings, status=snapshot.status.value,
        quality_evaluation_id=snapshot.quality_evaluation_id,
        provenance=data["provenance"], created_at=snapshot.created_at,
        confirmed_at=snapshot.confirmed_at, supersedes_id=snapshot.supersedes_id,
        conclusion_status=(
            snapshot.conclusion_status.value
            if snapshot.conclusion_status is not None
            else None
        ),
        reading_time_minutes=snapshot.reading_time_minutes,
        narrative_workflow_version=snapshot.narrative_workflow_version,
        reader_ready=snapshot.reader_ready,
    )


def _row_to_snapshot(row: ReportSnapshotTable) -> ReportSnapshot:
    return ReportSnapshot.model_validate(
        {
            "id": row.id, "task_id": row.task_id, "version": row.version,
            "schema_version": row.schema_version, "report_template": row.report_template,
            "artifact_references": row.artifact_references or [], "sections": row.sections or [],
            "markdown": row.markdown, "pending_warnings": row.pending_warnings or [],
            "dependency_warnings": row.dependency_warnings or [], "status": row.status,
            "quality_evaluation_id": row.quality_evaluation_id, "provenance": row.provenance,
            "created_at": row.created_at, "confirmed_at": row.confirmed_at,
            "supersedes_id": row.supersedes_id,
            "conclusion_status": row.conclusion_status,
            "reading_time_minutes": row.reading_time_minutes,
            "narrative_workflow_version": row.narrative_workflow_version,
            "reader_ready": bool(row.reader_ready),
        }
    )


class ReportSnapshotRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create_next(
        self, candidate: ReportSnapshot, *, expected_base_version: int | None = None,
    ) -> ReportSnapshot:
        latest = self.get_latest(candidate.task_id)
        latest_version = latest.version if latest is not None else 0
        if expected_base_version is not None and expected_base_version != latest_version:
            raise SnapshotVersionConflict(candidate.task_id)
        snapshot = candidate.model_copy(
            update={
                "version": latest_version + 1,
                "supersedes_id": latest.id if latest is not None else None,
            }
        )
        try:
            self.session.add(_snapshot_to_row(snapshot))
            self.session.flush()
        except IntegrityError as exc:
            self.session.rollback()
            raise SnapshotVersionConflict(candidate.task_id) from exc
        return snapshot

    def get_latest(self, task_id: str) -> ReportSnapshot | None:
        row = self.session.exec(
            select(ReportSnapshotTable)
            .where(ReportSnapshotTable.task_id == task_id)
            .order_by(ReportSnapshotTable.version.desc())
        ).first()
        return _row_to_snapshot(row) if row is not None else None

    def get_version(self, task_id: str, version: int) -> ReportSnapshot | None:
        row = self.session.exec(
            select(ReportSnapshotTable)
            .where(ReportSnapshotTable.task_id == task_id)
            .where(ReportSnapshotTable.version == version)
        ).first()
        return _row_to_snapshot(row) if row is not None else None

    def get_by_id(self, snapshot_id: str) -> ReportSnapshot | None:
        row = self.session.get(ReportSnapshotTable, snapshot_id)
        return _row_to_snapshot(row) if row is not None else None

    def list_versions(self, task_id: str) -> list[ReportSnapshot]:
        rows = self.session.exec(
            select(ReportSnapshotTable)
            .where(ReportSnapshotTable.task_id == task_id)
            .order_by(ReportSnapshotTable.version.desc())
        ).all()
        return [_row_to_snapshot(row) for row in rows]

    def confirm(self, snapshot_id: str, *, confirmed_at: datetime) -> ReportSnapshot:
        row = self.session.get(ReportSnapshotTable, snapshot_id)
        if row is None:
            raise SnapshotVersionConflict(snapshot_id)
        row.status = "confirmed"
        row.confirmed_at = confirmed_at
        self.session.add(row)
        self.session.flush()
        return _row_to_snapshot(row)


class ReportQualityEvaluationRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, evaluation: ReportQualityEvaluation) -> ReportQualityEvaluation:
        try:
            self.session.add(
                ReportQualityEvaluationTable(
                    id=evaluation.id, snapshot_id=evaluation.snapshot_id,
                    task_id=evaluation.task_id, evaluator_version=evaluation.evaluator_version,
                    evaluation_data=evaluation.model_dump(mode="json"),
                    created_at=evaluation.created_at,
                )
            )
            self.session.flush()
        except IntegrityError as exc:
            self.session.rollback()
            raise QualityEvaluationConflict(evaluation.snapshot_id) from exc
        return evaluation

    def get(self, evaluation_id: str) -> ReportQualityEvaluation | None:
        row = self.session.get(ReportQualityEvaluationTable, evaluation_id)
        return ReportQualityEvaluation.model_validate(row.evaluation_data) if row else None

    def get_for_snapshot(self, snapshot_id: str) -> ReportQualityEvaluation | None:
        row = self.session.exec(
            select(ReportQualityEvaluationTable)
            .where(ReportQualityEvaluationTable.snapshot_id == snapshot_id)
            .order_by(ReportQualityEvaluationTable.created_at.desc())
        ).first()
        return ReportQualityEvaluation.model_validate(row.evaluation_data) if row else None

    def get_latest_for_task(self, task_id: str) -> ReportQualityEvaluation | None:
        row = self.session.exec(
            select(ReportQualityEvaluationTable)
            .where(ReportQualityEvaluationTable.task_id == task_id)
            .order_by(ReportQualityEvaluationTable.created_at.desc())
        ).first()
        return ReportQualityEvaluation.model_validate(row.evaluation_data) if row else None


class ReportFeedbackRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, feedback: ReportFeedback) -> ReportFeedback:
        try:
            self.session.add(
                ReportFeedbackTable(
                    id=feedback.id, task_id=feedback.task_id,
                    target_kind=feedback.target_kind, target_key=feedback.target_key,
                    base_version=feedback.base_version,
                    idempotency_key=feedback.idempotency_key,
                    feedback_data=feedback.model_dump(mode="json"),
                    created_at=feedback.created_at,
                )
            )
            self.session.flush()
        except IntegrityError as exc:
            self.session.rollback()
            raise FeedbackIdempotencyConflict(feedback.idempotency_key) from exc
        return feedback

    def get_by_idempotency_key(self, task_id: str, key: str) -> ReportFeedback | None:
        row = self.session.exec(
            select(ReportFeedbackTable)
            .where(ReportFeedbackTable.task_id == task_id)
            .where(ReportFeedbackTable.idempotency_key == key)
        ).first()
        return ReportFeedback.model_validate(row.feedback_data) if row else None

    def list_for_task(self, task_id: str) -> list[ReportFeedback]:
        rows = self.session.exec(
            select(ReportFeedbackTable)
            .where(ReportFeedbackTable.task_id == task_id)
            .order_by(ReportFeedbackTable.created_at.desc())
        ).all()
        return [ReportFeedback.model_validate(row.feedback_data) for row in rows]

    def mark_applied(
        self,
        task_id: str,
        key: str,
        *,
        artifact_version: int | None,
        snapshot_version: int,
    ) -> ReportFeedback:
        row = self.session.exec(
            select(ReportFeedbackTable)
            .where(ReportFeedbackTable.task_id == task_id)
            .where(ReportFeedbackTable.idempotency_key == key)
        ).first()
        if row is None:
            raise FeedbackIdempotencyConflict(key)
        feedback = ReportFeedback.model_validate(row.feedback_data).model_copy(
            update={
                "applied_artifact_version": artifact_version,
                "applied_snapshot_version": snapshot_version,
            }
        )
        row.feedback_data = feedback.model_dump(mode="json")
        self.session.add(row)
        self.session.flush()
        return feedback


def _row_to_operation(row: ResearchGenerationOperationTable) -> ResearchGenerationOperation:
    return ResearchGenerationOperation.model_validate(
        {
            "operation_key": row.operation_key, "task_id": row.task_id,
            "owner": row.owner, "target_kind": row.target_kind,
            "target_key": row.target_key, "base_version": row.base_version,
            "input_fingerprint": row.input_fingerprint, "status": row.status,
            "result_artifact_ids": row.result_artifact_ids or [],
            "result_snapshot_id": row.result_snapshot_id,
            "started_at": row.started_at, "completed_at": row.completed_at,
            "error_summary": row.error_summary,
        }
    )


class ResearchGenerationOperationRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, operation_key: str) -> ResearchGenerationOperation | None:
        row = self.session.get(ResearchGenerationOperationTable, operation_key)
        return _row_to_operation(row) if row is not None else None

    def claim(self, operation: ResearchGenerationOperation) -> ResearchGenerationOperation:
        existing = self.get(operation.operation_key)
        if existing is not None:
            if (
                existing.status is GenerationOperationStatus.COMPLETED
                and existing.input_fingerprint == operation.input_fingerprint
            ):
                return existing
            raise GenerationOperationAmbiguous(operation.operation_key)
        row = ResearchGenerationOperationTable(
            operation_key=operation.operation_key, task_id=operation.task_id,
            owner=operation.owner, target_kind=operation.target_kind,
            target_key=operation.target_key, base_version=operation.base_version,
            input_fingerprint=operation.input_fingerprint, status=operation.status.value,
            result_artifact_ids=operation.result_artifact_ids,
            result_snapshot_id=operation.result_snapshot_id, started_at=operation.started_at,
            completed_at=operation.completed_at, error_summary=operation.error_summary,
        )
        try:
            self.session.add(row)
            self.session.flush()
        except IntegrityError as exc:
            self.session.rollback()
            raise GenerationOperationAmbiguous(operation.operation_key) from exc
        return operation

    def complete(
        self, operation_key: str, *, result_artifact_ids: list[str],
        result_snapshot_id: str, completed_at: datetime,
    ) -> ResearchGenerationOperation:
        row = self.session.get(ResearchGenerationOperationTable, operation_key)
        if row is None or row.status != GenerationOperationStatus.RUNNING.value:
            raise GenerationOperationAmbiguous(operation_key)
        row.status = GenerationOperationStatus.COMPLETED.value
        row.result_artifact_ids = list(result_artifact_ids)
        row.result_snapshot_id = result_snapshot_id
        row.completed_at = completed_at
        row.error_summary = None
        self.session.add(row)
        self.session.flush()
        return _row_to_operation(row)

    def mark_needs_review(
        self, operation_key: str, *, error_summary: str, completed_at: datetime,
    ) -> ResearchGenerationOperation:
        row = self.session.get(ResearchGenerationOperationTable, operation_key)
        if row is None:
            raise GenerationOperationAmbiguous(operation_key)
        row.status = GenerationOperationStatus.NEEDS_REVIEW.value
        row.completed_at = completed_at
        row.error_summary = sanitize_generation_error_summary(error_summary)
        self.session.add(row)
        self.session.flush()
        return _row_to_operation(row)
