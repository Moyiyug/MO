"""报告生成与导出 API（PRD F-011 / §5）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import PlainTextResponse, Response
from sqlmodel import Session

from ..models.api_errors import (
    REPORT_ERROR_RESPONSES,
    HttpExceptionError,
    responses_using_http_exception,
)
from ..models.enums import TaskStatus
from ..models.report import Report
from ..models.report_evidence_index import ReportEvidenceIndexResponse
from ..models.report_progress import ReportGenerationProgress
from ..models.report_v3 import (
    ConfirmReportRequest,
    RegenerateArtifactRequest,
    RegenerationResult,
    RegenerateSectionRequest,
    ReportQualityEvaluation,
    ReportSnapshot,
    ReportSnapshotSummary,
)
from ..models.task import TaskResponse
from ..services.report_service import ReportNotReadyError, ReportService
from ..services.report_progress import ReportProgressService
from ..services.report_evidence_index import (
    ReportEvidenceIndexNotFound,
    ReportEvidenceIndexService,
)
from ..models.report_recovery import ReportRecoveryDecision, ReportRecoveryRequest
from ..models.report_regeneration import (
    RegenerationPlan,
    RegenerationPlanApprove,
    RegenerationPlanCreate,
)
from ..services.report_recovery_service import ReportRecoveryError, ReportRecoveryService
from ..services.report_regeneration_plan import ReportRegenerationPlanService
from ..services.report_v3_regeneration import (
    ReportV3Error,
    ResearchReportRegenerationService,
)
from ..storage.db import get_session, release_during_model_calls
from ..storage.repositories import TaskRepository
from ..storage.report_v3_repository import (
    ReportQualityEvaluationRepository,
    ReportSnapshotRepository,
)

router = APIRouter(prefix="/api/tasks", tags=["report"])


def get_report_service(session: Session = Depends(get_session)) -> ReportService:
    return ReportService(session)


def _get_task_or_404(session: Session, task_id: str) -> TaskResponse:
    task = TaskRepository(session).get(task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="task not found")
    return task


@router.get("/{task_id}/report/versions", response_model=list[ReportSnapshotSummary])
def list_report_versions(
    task_id: str,
    session: Session = Depends(get_session),
) -> list[ReportSnapshotSummary]:
    _get_task_or_404(session, task_id)
    quality_repo = ReportQualityEvaluationRepository(session)
    result: list[ReportSnapshotSummary] = []
    for snapshot in ReportSnapshotRepository(session).list_versions(task_id):
        evaluation = quality_repo.get_for_snapshot(snapshot.id)
        result.append(
            ReportSnapshotSummary(
                id=snapshot.id,
                task_id=snapshot.task_id,
                version=snapshot.version,
                status=snapshot.status,
                aggregate_score=evaluation.aggregate_score if evaluation else None,
                created_at=snapshot.created_at,
            )
        )
    return result


@router.get(
    "/{task_id}/report/versions/{version}/evidence-index",
    response_model=ReportEvidenceIndexResponse,
)
def get_report_evidence_index(
    task_id: str,
    version: int,
    session: Session = Depends(get_session),
) -> ReportEvidenceIndexResponse:
    _get_task_or_404(session, task_id)
    try:
        return ReportEvidenceIndexService(session).get(task_id, version)
    except ReportEvidenceIndexNotFound as exc:
        raise ReportV3Error(
            "REPORT_SNAPSHOT_NOT_FOUND",
            "report version not found",
            status_code=404,
        ) from exc


@router.get("/{task_id}/report/versions/{version}", response_model=ReportSnapshot)
def get_report_version(
    task_id: str,
    version: int,
    session: Session = Depends(get_session),
) -> ReportSnapshot:
    _get_task_or_404(session, task_id)
    snapshot = ReportSnapshotRepository(session).get_version(task_id, version)
    if snapshot is None:
        raise ReportV3Error(
            "REPORT_SNAPSHOT_NOT_FOUND",
            "report version not found",
            status_code=404,
        )
    return snapshot


@router.get("/{task_id}/report/quality", response_model=ReportQualityEvaluation)
def get_report_quality(
    task_id: str,
    session: Session = Depends(get_session),
) -> ReportQualityEvaluation:
    _get_task_or_404(session, task_id)
    evaluation = ReportQualityEvaluationRepository(session).get_latest_for_task(task_id)
    if evaluation is None:
        raise ReportV3Error(
            "GENERATION_NEEDS_REVIEW",
            "report quality evaluation not found",
        )
    return evaluation


@router.get(
    "/{task_id}/report/progress",
    response_model=ReportGenerationProgress,
    responses={
        404: {
            "model": HttpExceptionError,
            "description": "任务或资源不存在",
        }
    },
)
def get_report_progress(
    task_id: str,
    session: Session = Depends(get_session),
) -> ReportGenerationProgress:
    """Read durable generation progress without starting or retrying work."""

    _get_task_or_404(session, task_id)
    return ReportProgressService(session).get(task_id)


@router.get("/{task_id}/report", response_model=Report)
async def get_report(
    task_id: str,
    service: ReportService = Depends(get_report_service),
    session: Session = Depends(get_session),
) -> Report:
    """只读获取已缓存的报告。（F-011 / F-019: GET 无副作用）"""
    _get_task_or_404(session, task_id)
    try:
        cached = service.get_cached_report(task_id)
    except ReportNotReadyError:
        cached = None
    if cached is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="报告尚未生成。请使用 POST /api/tasks/{task_id}/generate-report 生成。",
        )
    return cached


@router.post(
    "/{task_id}/generate-report",
    response_model=Report,
    responses=responses_using_http_exception(404, 409),
)
async def generate_report(
    task_id: str,
    service: ReportService = Depends(get_report_service),
    session: Session = Depends(get_session),
) -> Report:
    """显式获取工作流报告并推进审阅。（F-011 / F-019）"""
    _get_task_or_404(session, task_id)
    try:
        with release_during_model_calls(session):
            return await service.generate_async(task_id)
    except ReportNotReadyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.post("/{task_id}/export", responses=responses_using_http_exception(404))
async def export_report(
    task_id: str,
    version: int | None = None,
    format: str = "md",
    service: ReportService = Depends(get_report_service),
    session: Session = Depends(get_session),
) -> Response:
    task = _get_task_or_404(session, task_id)
    from ..services.report_publication import (
        markdown_with_citation_footnotes,
        markdown_with_gap_markers,
    )
    from ..storage.repositories import EvidenceRepository
    from ..storage.report_v3_repository import ReportSnapshotRepository

    snapshots = ReportSnapshotRepository(session)
    if version is not None:
        snapshot = snapshots.get_version(task_id, version)
        if snapshot is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"报告版本 {version} 不存在。")
        markdown = snapshot.markdown
    else:
        try:
            cached = service.get_cached_report(task_id)
        except ReportNotReadyError:
            cached = None
        if cached is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="报告尚未生成。请先生成报告。",
            )
        snapshot = snapshots.get_latest(task_id)
        markdown = cached.markdown
    figures = getattr(snapshot, "mechanism_figures", None) if snapshot is not None else None
    if figures:
        from ..services.mechanism_render import refresh_figures

        # Figures are redrawn from the stored mechanism data on read; export those.
        markdown = refresh_figures(markdown, list(figures))
    evidence = {item.id: item for item in EvidenceRepository(session).list_by_task(task_id)}
    content = markdown_with_gap_markers(
        markdown_with_citation_footnotes(markdown, snapshot, evidence), snapshot
    )
    suffix = f"-v{version}" if version is not None else ""
    if format == "docx":
        from ..services.docx_writer import markdown_to_docx
        from ..services.notebook_service import task_title

        goal = getattr(task, "goal", "") or ""
        return Response(
            content=markdown_to_docx(content, title=task_title(goal) if goal else "MO 研究报告"),
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="mo-report-{task_id[:8]}{suffix}.docx"'},
        )
    filename = f"mo-report-{task_id[:8]}{suffix}.md"
    return PlainTextResponse(
        content=content,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post(
    "/{task_id}/regenerate-report",
    response_model=Report,
    responses=responses_using_http_exception(404, 409),
)
async def regenerate_report(
    task_id: str,
    payload: RegenerateArtifactRequest | None = None,
    service: ReportService = Depends(get_report_service),
    session: Session = Depends(get_session),
) -> Report:
    """Full regeneration; pass the approved regeneration plan (budget) in the body."""
    _get_task_or_404(session, task_id)
    try:
        with release_during_model_calls(session):
            return await service.regenerate_async(task_id, payload)
    except ReportNotReadyError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc


@router.post(
    "/{task_id}/report/recovery",
    response_model=ReportRecoveryDecision,
    deprecated=True,
    responses={
        **responses_using_http_exception(404, 409),
        422: {
            "model": HttpExceptionError,
            "description": "恢复预算或确认条件不足时 detail 为字符串",
        },
    },
)
def decide_report_recovery(
    task_id: str,
    payload: ReportRecoveryRequest,
    session: Session = Depends(get_session),
) -> ReportRecoveryDecision:
    _get_task_or_404(session, task_id)
    try:
        return ReportRecoveryService(session).decide(task_id, payload)
    except ReportRecoveryError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post(
    "/{task_id}/report/regeneration-plans",
    response_model=RegenerationPlan,
    responses=REPORT_ERROR_RESPONSES,
)
def create_regeneration_plan(
    task_id: str,
    payload: RegenerationPlanCreate,
    session: Session = Depends(get_session),
) -> RegenerationPlan:
    _get_task_or_404(session, task_id)
    return ReportRegenerationPlanService(session).create(task_id, payload)


@router.post(
    "/{task_id}/report/regeneration-plans/{plan_id}/approve",
    response_model=RegenerationPlan,
    responses=REPORT_ERROR_RESPONSES,
)
def approve_regeneration_plan(
    task_id: str,
    plan_id: str,
    payload: RegenerationPlanApprove,
    session: Session = Depends(get_session),
) -> RegenerationPlan:
    _get_task_or_404(session, task_id)
    return ReportRegenerationPlanService(session).approve(task_id, plan_id, payload)


@router.post(
    "/{task_id}/report/sections/{section_key}/regenerate",
    response_model=RegenerationResult,
    responses=REPORT_ERROR_RESPONSES,
)
async def regenerate_report_section(
    task_id: str,
    section_key: str,
    payload: RegenerateSectionRequest,
    session: Session = Depends(get_session),
) -> RegenerationResult:
    _get_task_or_404(session, task_id)
    with release_during_model_calls(session):
        return await ResearchReportRegenerationService(session).regenerate_section(
            task_id, section_key, payload
        )


@router.post(
    "/{task_id}/report/recheck-quality",
    responses=responses_using_http_exception(404),
)
def recheck_report_quality(
    task_id: str,
    service: ReportService = Depends(get_report_service),
    session: Session = Depends(get_session),
) -> dict[str, object]:
    """Re-run the deterministic gate on the latest snapshot. No model calls."""
    _get_task_or_404(session, task_id)
    result = service.recheck_quality(task_id)
    session.commit()
    return result


@router.post(
    "/{task_id}/confirm-report",
    responses=responses_using_http_exception(404),
)
def confirm_report(
    task_id: str,
    payload: ConfirmReportRequest | None = None,
    service: ReportService = Depends(get_report_service),
    session: Session = Depends(get_session),
) -> dict[str, str]:
    _get_task_or_404(session, task_id)
    try:
        new_status = service.confirm_report(
            task_id,
            snapshot_version=payload.snapshot_version if payload else None,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    return {"task_id": task_id, "status": new_status.value}
