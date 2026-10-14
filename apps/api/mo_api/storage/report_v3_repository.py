"""Repositories for immutable Report V3 state and generation operations."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import and_, exists, or_, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from ..models.report_v3 import ReportFeedback, ReportQualityEvaluation, ReportSnapshot
from ..models.report_operation import OperationCloseRejected
from ..models.research_generation import (
    GenerationOperationStatus,
    ResearchGenerationOperation,
    sanitize_generation_error_summary,
)
from ..models.report_generation_stage import (
    ReportGenerationStageResult,
    ReportGenerationStageStatus,
    sanitize_generation_stage_error_summary,
)
from .tables import (
    ReportFeedbackTable,
    ReportGenerationStageTable,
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


class ReportGenerationStageAmbiguous(RuntimeError):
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
        output_language=data["output_language"],
        support_manifest=snapshot.support_manifest,
        reader_contract_version=snapshot.reader_contract_version,
        publication_level=(
            snapshot.publication_level.value if snapshot.publication_level else None
        ),
        gap_summary=data["gap_summary"],
    )


def _stored_mechanism(provenance) -> dict:
    """The table has no mechanism column; the snapshot keeps it in usage_summary.

    Restore it on read and redraw the deterministic figures, so the page gets the
    interactive chapter and not only the Markdown copy."""
    usage = (provenance or {}).get("usage_summary") if isinstance(provenance, dict) else None
    raw = usage.get("mechanism") if isinstance(usage, dict) else None
    if not isinstance(raw, dict):
        return {}
    try:
        from ..models.mechanism import MechanismExplainer
        from ..services.mechanism.figure_layout import build_figures

        mechanism = MechanismExplainer.model_validate(raw)
        return {"mechanism": mechanism, "mechanism_figures": build_figures(mechanism)}
    except Exception:  # an old or damaged payload must not break the report read
        return {}


def _row_to_snapshot(row: ReportSnapshotTable) -> ReportSnapshot:
    return ReportSnapshot.model_validate(
        {
            **_stored_mechanism(row.provenance),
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
            "output_language": row.output_language,
            "support_manifest": row.support_manifest,
            "reader_contract_version": row.reader_contract_version,
            "publication_level": row.publication_level,
            "gap_summary": row.gap_summary,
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

    def requalify(
        self, snapshot_id: str, *, status: str, quality_evaluation_id: str, publication_level: str
    ) -> ReportSnapshot:
        """Re-point an unconfirmed snapshot at a fresh quality evaluation (no content change)."""
        row = self.session.get(ReportSnapshotTable, snapshot_id)
        if row is None or row.status == "confirmed":
            raise SnapshotVersionConflict(snapshot_id)
        row.status = status
        row.quality_evaluation_id = quality_evaluation_id
        row.publication_level = publication_level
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

    def replace_for_snapshot(self, evaluation: ReportQualityEvaluation) -> ReportQualityEvaluation:
        """Overwrite the snapshot's single evaluation row (re-check after rule changes)."""
        row = self.session.exec(
            select(ReportQualityEvaluationTable)
            .where(ReportQualityEvaluationTable.snapshot_id == evaluation.snapshot_id)
        ).first()
        if row is None:
            return self.add(evaluation)
        evaluation = evaluation.model_copy(update={"id": row.id})
        row.evaluator_version = evaluation.evaluator_version
        row.evaluation_data = evaluation.model_dump(mode="json")
        row.created_at = evaluation.created_at
        self.session.add(row)
        self.session.flush()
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

    def find_by_input_fingerprint(
        self, task_id: str, input_fingerprint: str,
    ) -> ResearchGenerationOperation | None:
        """Return the operation that already stored this research fingerprint."""
        row = self.session.exec(
            select(ResearchGenerationOperationTable)
            .where(ResearchGenerationOperationTable.task_id == task_id)
            .where(
                ResearchGenerationOperationTable.input_fingerprint
                == input_fingerprint
            )
            .order_by(ResearchGenerationOperationTable.started_at.desc())
        ).first()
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
        if row is None:
            raise GenerationOperationAmbiguous(operation_key)
        # 同一次提交已经把这份 snapshot 收成 completed 时，后来的 artifact id
        # 只补在同一行上，不能再报成另一次不确定的尝试。
        if row.status == GenerationOperationStatus.COMPLETED.value:
            if row.result_snapshot_id != result_snapshot_id:
                raise GenerationOperationAmbiguous(operation_key)
            row.result_artifact_ids = list(result_artifact_ids)
            row.completed_at = completed_at
            row.error_summary = None
            self.session.add(row)
            self.session.flush()
            return _row_to_operation(row)
        # 失败路径会先把同一次尝试记为 needs_review（含完成时间），若之后复用
        # 已提交产物重跑并成功，这里必须允许把它提升为 completed；否则合法的
        # 续跑会在收尾时报"结果不明确"。
        if row.status not in {
            GenerationOperationStatus.RUNNING.value,
            GenerationOperationStatus.NEEDS_REVIEW.value,
            GenerationOperationStatus.FAILED.value,
        }:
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
        if (
            row.status == GenerationOperationStatus.COMPLETED.value
            and row.result_snapshot_id
        ):
            raise OperationCloseRejected("report operation close rejected")
        row.status = GenerationOperationStatus.NEEDS_REVIEW.value
        row.completed_at = completed_at
        row.error_summary = sanitize_generation_error_summary(error_summary)
        self.session.add(row)
        self.session.flush()
        return _row_to_operation(row)

    def apply_terminal(
        self,
        operation_key: str,
        *,
        status: str,
        completed_at: datetime,
        result_snapshot_id: str | None = None,
        result_artifact_ids: list[str] | None = None,
        error_summary: str | None = None,
    ) -> None:
        """Flush one legal terminal transition. The caller commits."""
        values: dict[str, object] = {
            "status": status,
            "completed_at": completed_at,
        }
        if status == GenerationOperationStatus.COMPLETED.value:
            values["result_snapshot_id"] = result_snapshot_id
            if result_artifact_ids is not None:
                values["result_artifact_ids"] = list(result_artifact_ids)
            values["error_summary"] = None
            legal = or_(
                ResearchGenerationOperationTable.status.in_(
                    [
                        GenerationOperationStatus.RUNNING.value,
                        GenerationOperationStatus.NEEDS_REVIEW.value,
                        GenerationOperationStatus.FAILED.value,
                    ]
                ),
                (
                    (ResearchGenerationOperationTable.status == status)
                    & (
                        ResearchGenerationOperationTable.result_snapshot_id
                        == result_snapshot_id
                    )
                ),
            )
        else:
            if error_summary is not None:
                values["error_summary"] = sanitize_generation_error_summary(
                    error_summary
                )
            # Completed stays completed while its snapshot row still loads.
            snapshot_missing = ~exists(
                select(ReportSnapshotTable.id)
                .where(
                    ReportSnapshotTable.id
                    == ResearchGenerationOperationTable.result_snapshot_id
                )
                .where(
                    ReportSnapshotTable.task_id
                    == ResearchGenerationOperationTable.task_id
                )
                .correlate(ResearchGenerationOperationTable)
            )
            legal = or_(
                ResearchGenerationOperationTable.status.in_(
                    [
                        GenerationOperationStatus.RUNNING.value,
                        GenerationOperationStatus.NEEDS_REVIEW.value,
                        GenerationOperationStatus.FAILED.value,
                    ]
                ),
                and_(
                    ResearchGenerationOperationTable.status
                    == GenerationOperationStatus.COMPLETED.value,
                    snapshot_missing,
                ),
            )
        result = self.session.exec(
            update(ResearchGenerationOperationTable)
            .where(ResearchGenerationOperationTable.operation_key == operation_key)
            .where(legal)
            .values(**values)
        )
        if result.rowcount != 1:
            raise OperationCloseRejected("report operation close rejected")
        self.session.flush()


def _persisted_section_key(section_key: str | None) -> str:
    return section_key or ""


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _row_to_generation_stage(
    row: ReportGenerationStageTable,
) -> ReportGenerationStageResult:
    return ReportGenerationStageResult.model_validate(
        {
            "id": row.id,
            "operation_key": row.operation_key,
            "task_id": row.task_id,
            "plan_version": row.plan_version,
            "artifact_source_fingerprint": row.artifact_source_fingerprint,
            "stage_name": row.stage_name,
            "section_key": row.section_key or None,
            "input_fingerprint": row.input_fingerprint,
            "prompt_version": row.prompt_version,
            "logical_route": row.logical_route,
            "model_profile_id": row.model_profile_id,
            "status": row.status,
            "attempt_number": row.attempt_number,
            "structured_output": row.structured_output,
            "output_fingerprint": row.output_fingerprint,
            "error_summary": row.error_summary,
            "failure_data": row.failure_data,
            "created_at": _as_utc(row.created_at),
            "updated_at": _as_utc(row.updated_at),
        }
    )


class ReportGenerationStageRepository:
    """Persists reusable narrative output without treating it as domain truth."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, stage_id: str) -> ReportGenerationStageResult | None:
        row = self.session.get(ReportGenerationStageTable, stage_id)
        return _row_to_generation_stage(row) if row is not None else None

    def _content_query(
        self,
        *,
        task_id: str,
        plan_version: int,
        artifact_source_fingerprint: str,
        stage_name: str,
        section_key: str | None,
        input_fingerprint: str,
        prompt_version: str,
        logical_route: str,
        model_profile_id: str,
    ):
        return (
            select(ReportGenerationStageTable)
            .where(ReportGenerationStageTable.task_id == task_id)
            .where(ReportGenerationStageTable.plan_version == plan_version)
            .where(
                ReportGenerationStageTable.artifact_source_fingerprint
                == artifact_source_fingerprint
            )
            .where(ReportGenerationStageTable.stage_name == stage_name)
            .where(
                ReportGenerationStageTable.section_key
                == _persisted_section_key(section_key)
            )
            .where(ReportGenerationStageTable.input_fingerprint == input_fingerprint)
            .where(ReportGenerationStageTable.prompt_version == prompt_version)
            .where(ReportGenerationStageTable.logical_route == logical_route)
            .where(ReportGenerationStageTable.model_profile_id == model_profile_id)
        )

    def _find_row(
        self,
        *,
        task_id: str,
        plan_version: int,
        artifact_source_fingerprint: str,
        stage_name: str,
        section_key: str | None,
        input_fingerprint: str,
        prompt_version: str,
        logical_route: str,
        model_profile_id: str,
        attempt_number: int | None = None,
    ) -> ReportGenerationStageTable | None:
        statement = self._content_query(
            task_id=task_id,
            plan_version=plan_version,
            artifact_source_fingerprint=artifact_source_fingerprint,
            stage_name=stage_name,
            section_key=section_key,
            input_fingerprint=input_fingerprint,
            prompt_version=prompt_version,
            logical_route=logical_route,
            model_profile_id=model_profile_id,
        )
        if attempt_number is not None:
            statement = statement.where(
                ReportGenerationStageTable.attempt_number == attempt_number
            )
        return self.session.exec(statement).first()

    def _find_completed_row(
        self,
        *,
        task_id: str,
        plan_version: int,
        artifact_source_fingerprint: str,
        stage_name: str,
        section_key: str | None,
        input_fingerprint: str,
        prompt_version: str,
        logical_route: str,
        model_profile_id: str,
    ) -> ReportGenerationStageTable | None:
        statement = self._content_query(
            task_id=task_id,
            plan_version=plan_version,
            artifact_source_fingerprint=artifact_source_fingerprint,
            stage_name=stage_name,
            section_key=section_key,
            input_fingerprint=input_fingerprint,
            prompt_version=prompt_version,
            logical_route=logical_route,
            model_profile_id=model_profile_id,
        ).where(
            ReportGenerationStageTable.status
            == ReportGenerationStageStatus.COMPLETED.value
        ).order_by(ReportGenerationStageTable.attempt_number.desc())
        return self.session.exec(statement).first()

    def list_content_attempts(
        self,
        *,
        task_id: str,
        plan_version: int,
        artifact_source_fingerprint: str,
        stage_name: str,
        section_key: str | None,
        input_fingerprint: str,
        prompt_version: str,
        logical_route: str,
        model_profile_id: str,
    ) -> list[ReportGenerationStageResult]:
        statement = self._content_query(
            task_id=task_id,
            plan_version=plan_version,
            artifact_source_fingerprint=artifact_source_fingerprint,
            stage_name=stage_name,
            section_key=section_key,
            input_fingerprint=input_fingerprint,
            prompt_version=prompt_version,
            logical_route=logical_route,
            model_profile_id=model_profile_id,
        ).order_by(ReportGenerationStageTable.attempt_number.asc())
        return [
            _row_to_generation_stage(row)
            for row in self.session.exec(statement).all()
        ]

    def read_stored_input_fingerprint(self, stage_id: str, *, version: int) -> str:
        """Return the stored stage key for an explicit version. Do not recompute it."""
        if version not in {1, 2}:
            raise ValueError(f"unsupported fingerprint version: {version}")
        row = self.session.get(ReportGenerationStageTable, stage_id)
        if row is None:
            raise ValueError("stage not found")
        return row.input_fingerprint

    def claim(
        self, stage: ReportGenerationStageResult,
    ) -> ReportGenerationStageResult:
        if stage.status is not ReportGenerationStageStatus.RUNNING:
            raise ReportGenerationStageAmbiguous(stage.operation_key)
        identity = dict(
            task_id=stage.task_id,
            plan_version=stage.plan_version,
            artifact_source_fingerprint=stage.artifact_source_fingerprint,
            stage_name=stage.stage_name,
            section_key=stage.section_key,
            input_fingerprint=stage.input_fingerprint,
            prompt_version=stage.prompt_version,
            logical_route=stage.logical_route,
            model_profile_id=stage.model_profile_id,
        )
        completed = self._find_completed_row(**identity)
        if completed is not None:
            return _row_to_generation_stage(completed)
        existing = self._find_row(**identity, attempt_number=stage.attempt_number)
        if existing is not None:
            result = _row_to_generation_stage(existing)
            if result.status is ReportGenerationStageStatus.COMPLETED:
                return result
            raise ReportGenerationStageAmbiguous(stage.operation_key)
        row = ReportGenerationStageTable(
            id=stage.id,
            operation_key=stage.operation_key,
            task_id=stage.task_id,
            plan_version=stage.plan_version,
            artifact_source_fingerprint=stage.artifact_source_fingerprint,
            stage_name=stage.stage_name,
            section_key=_persisted_section_key(stage.section_key),
            input_fingerprint=stage.input_fingerprint,
            prompt_version=stage.prompt_version,
            logical_route=stage.logical_route,
            model_profile_id=stage.model_profile_id,
            status=stage.status.value,
            attempt_number=stage.attempt_number,
            structured_output=stage.structured_output,
            output_fingerprint=stage.output_fingerprint,
            error_summary=stage.error_summary,
            created_at=stage.created_at,
            updated_at=stage.updated_at,
        )
        try:
            with self.session.begin_nested():
                self.session.add(row)
                self.session.flush()
        except IntegrityError as exc:
            existing = self._find_row(**identity, attempt_number=stage.attempt_number)
            if existing is not None:
                result = _row_to_generation_stage(existing)
                if result.status is ReportGenerationStageStatus.COMPLETED:
                    return result
                raise ReportGenerationStageAmbiguous(stage.operation_key) from exc
            completed = self._find_completed_row(**identity)
            if completed is not None:
                return _row_to_generation_stage(completed)
            raise ReportGenerationStageAmbiguous(stage.operation_key) from exc
        return _row_to_generation_stage(row)

    def has_completed_chapter(
        self,
        *,
        task_id: str,
        artifact_source_fingerprint: str,
    ) -> bool:
        """Find a finished chapter by the fingerprint already stored on its row."""
        row = self.session.exec(
            select(ReportGenerationStageTable)
            .where(ReportGenerationStageTable.task_id == task_id)
            .where(
                ReportGenerationStageTable.artifact_source_fingerprint
                == artifact_source_fingerprint
            )
            .where(ReportGenerationStageTable.stage_name == "section_write")
            .where(
                ReportGenerationStageTable.status
                == ReportGenerationStageStatus.COMPLETED.value
            )
        ).first()
        return row is not None

    def find_reusable(
        self,
        *,
        task_id: str,
        plan_version: int,
        artifact_source_fingerprint: str,
        stage_name: str,
        section_key: str | None,
        input_fingerprint: str,
        prompt_version: str,
        logical_route: str,
        model_profile_id: str,
    ) -> ReportGenerationStageResult | None:
        row = self._find_completed_row(
            task_id=task_id,
            plan_version=plan_version,
            artifact_source_fingerprint=artifact_source_fingerprint,
            stage_name=stage_name,
            section_key=section_key,
            input_fingerprint=input_fingerprint,
            prompt_version=prompt_version,
            logical_route=logical_route,
            model_profile_id=model_profile_id,
        )
        if row is None or row.structured_output is None:
            return None
        return _row_to_generation_stage(row)

    def find_legacy_stage(
        self,
        *,
        task_id: str,
        plan_version: int,
        artifact_source_fingerprint: str,
        stage_name: str,
        section_key: str | None,
        legacy_input_fingerprint: str,
        prompt_version: str,
        logical_route: str,
        model_profile_id: str,
    ) -> ReportGenerationStageResult | None:
        """Read a stored stage key. A later attempt does not rewrite it."""
        rows = list(
            self.session.exec(
                self._content_query(
                    task_id=task_id,
                    plan_version=plan_version,
                    artifact_source_fingerprint=artifact_source_fingerprint,
                    stage_name=stage_name,
                    section_key=section_key,
                    input_fingerprint=legacy_input_fingerprint,
                    prompt_version=prompt_version,
                    logical_route=logical_route,
                    model_profile_id=model_profile_id,
                )
            ).all()
        )
        if not rows:
            return None
        completed = [
            row
            for row in rows
            if row.status == ReportGenerationStageStatus.COMPLETED.value
            and row.structured_output is not None
        ]
        chosen = completed[-1] if completed else rows[0]
        return _row_to_generation_stage(chosen)

    def list_for_operation(
        self, operation_key: str,
    ) -> list[ReportGenerationStageResult]:
        rows = self.session.exec(
            select(ReportGenerationStageTable)
            .where(ReportGenerationStageTable.operation_key == operation_key)
            .order_by(ReportGenerationStageTable.created_at.asc())
        ).all()
        return [_row_to_generation_stage(row) for row in rows]

    def complete(
        self,
        stage_id: str,
        *,
        structured_output: dict[str, object],
        output_fingerprint: str,
        completed_at: datetime,
    ) -> ReportGenerationStageResult:
        row = self.session.get(ReportGenerationStageTable, stage_id)
        if row is None or row.status != ReportGenerationStageStatus.RUNNING.value:
            raise ReportGenerationStageAmbiguous(stage_id)
        row.status = ReportGenerationStageStatus.COMPLETED.value
        row.structured_output = structured_output
        row.output_fingerprint = output_fingerprint
        row.error_summary = None
        row.failure_data = None
        row.updated_at = completed_at
        self.session.add(row)
        self.session.flush()
        return _row_to_generation_stage(row)

    def reopen_unsent(
        self, stage_id: str, *, updated_at: datetime,
    ) -> ReportGenerationStageResult:
        """Resume one unsent attempt. The stored fingerprint stays on the row."""
        row = self.session.get(ReportGenerationStageTable, stage_id)
        if row is None or row.status not in {
            ReportGenerationStageStatus.NEEDS_REVIEW.value,
            ReportGenerationStageStatus.RUNNING.value,
        }:
            raise ReportGenerationStageAmbiguous(stage_id)
        row.status = ReportGenerationStageStatus.RUNNING.value
        row.updated_at = updated_at
        self.session.add(row)
        self.session.flush()
        return _row_to_generation_stage(row)

    def mark_needs_review(
        self,
        stage_id: str,
        *,
        error_summary: str,
        updated_at: datetime,
        failure_data: dict[str, object] | None = None,
    ) -> ReportGenerationStageResult:
        row = self.session.get(ReportGenerationStageTable, stage_id)
        if row is None or row.status != ReportGenerationStageStatus.RUNNING.value:
            raise ReportGenerationStageAmbiguous(stage_id)
        row.status = ReportGenerationStageStatus.NEEDS_REVIEW.value
        row.error_summary = sanitize_generation_stage_error_summary(error_summary)
        row.failure_data = failure_data
        row.updated_at = updated_at
        self.session.add(row)
        self.session.flush()
        return _row_to_generation_stage(row)
