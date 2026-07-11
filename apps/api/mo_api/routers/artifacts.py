"""Side-effect-free ResearchArtifact version read APIs (PRD F-018/F-019)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlmodel import Session

from ..models.report_v3 import (
    ArtifactReference,
    ArtifactDifference,
    ArtifactProvenanceSummary,
    ArtifactSummary,
    ArtifactVersionDiffResponse,
    EvidenceCoverageSummary,
    RegenerateArtifactRequest,
    RegenerationResult,
)
from ..models.research_artifact import ArtifactType, ResearchArtifact
from ..storage.db import get_session
from ..storage.repositories import TaskRepository
from ..storage.repositories import EvidenceRepository
from ..storage.report_v3_repository import (
    ReportQualityEvaluationRepository,
    ReportSnapshotRepository,
)
from ..storage.research_artifact_repository import ResearchArtifactRepository
from ..services.artifact_validation import collect_artifact_evidence_ids
from ..services.report_v3_regeneration import (
    ReportV3Error,
    ResearchReportRegenerationService,
)


router = APIRouter(prefix="/api/tasks", tags=["artifacts"])


def _require_task(session: Session, task_id: str) -> None:
    if TaskRepository(session).get(task_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="task not found")


def _summary(
    artifact: ResearchArtifact,
    *,
    available_versions: list[int] | None = None,
    resolved_evidence_ids: set[str] | None = None,
    blocker_count: int = 0,
    current_snapshot_reference: ArtifactReference | None = None,
) -> ArtifactSummary:
    references = set(collect_artifact_evidence_ids(artifact))
    resolved = references & (resolved_evidence_ids or set())
    return ArtifactSummary(
        artifact_type=artifact.artifact_type,
        artifact_id=artifact.id,
        version=artifact.version,
        created_at=artifact.created_at,
        available_versions=available_versions or [artifact.version],
        provenance=ArtifactProvenanceSummary.from_provenance(artifact.provenance),
        evidence_coverage=EvidenceCoverageSummary(
            referenced_count=len(references),
            resolved_count=len(resolved),
            missing_count=len(references - resolved),
        ),
        blocker_count=blocker_count,
        current_snapshot_reference=current_snapshot_reference,
    )


def _compare(before: object, after: object, path: str) -> list[ArtifactDifference]:
    if isinstance(before, dict) and isinstance(after, dict):
        differences: list[ArtifactDifference] = []
        for key in sorted(before.keys() | after.keys()):
            child_path = f"{path}.{key}" if path else str(key)
            if key not in before:
                differences.append(
                    ArtifactDifference(
                        path=child_path, change_type="added", after=after[key]
                    )
                )
            elif key not in after:
                differences.append(
                    ArtifactDifference(
                        path=child_path, change_type="removed", before=before[key]
                    )
                )
            else:
                differences.extend(_compare(before[key], after[key], child_path))
        return differences
    if isinstance(before, list) and isinstance(after, list):
        differences = []
        for index in range(max(len(before), len(after))):
            child_path = f"{path}[{index}]"
            if index >= len(before):
                differences.append(
                    ArtifactDifference(
                        path=child_path, change_type="added", after=after[index]
                    )
                )
            elif index >= len(after):
                differences.append(
                    ArtifactDifference(
                        path=child_path, change_type="removed", before=before[index]
                    )
                )
            else:
                differences.extend(_compare(before[index], after[index], child_path))
        return differences
    if before != after:
        return [
            ArtifactDifference(
                path=path, change_type="changed", before=before, after=after
            )
        ]
    return []


@router.get("/{task_id}/artifacts", response_model=list[ArtifactSummary])
def list_artifacts(
    task_id: str, session: Session = Depends(get_session),
) -> list[ArtifactSummary]:
    _require_task(session, task_id)
    artifact_repo = ResearchArtifactRepository(session)
    artifacts = artifact_repo.list_latest_set(task_id)
    evidence_ids = {
        item.id for item in EvidenceRepository(session).list_by_task(task_id)
    }
    snapshot = ReportSnapshotRepository(session).get_latest(task_id)
    snapshot_references = {
        item.artifact_type: item
        for item in (snapshot.artifact_references if snapshot else [])
    }
    evaluation = (
        ReportQualityEvaluationRepository(session).get_for_snapshot(snapshot.id)
        if snapshot is not None
        else None
    )
    return [
        _summary(
            artifacts[kind],
            available_versions=[
                item.version for item in artifact_repo.list_versions(task_id, kind)
            ],
            resolved_evidence_ids=evidence_ids,
            blocker_count=sum(
                issue.artifact_type is kind
                for issue in (evaluation.blocking_issues if evaluation else [])
            ),
            current_snapshot_reference=snapshot_references.get(kind),
        )
        for kind in ArtifactType
        if kind in artifacts
    ]


@router.get(
    "/{task_id}/artifacts/{artifact_type}/versions",
    response_model=list[ArtifactSummary],
)
def list_artifact_versions(
    task_id: str,
    artifact_type: ArtifactType,
    session: Session = Depends(get_session),
) -> list[ArtifactSummary]:
    _require_task(session, task_id)
    evidence_ids = {
        item.id for item in EvidenceRepository(session).list_by_task(task_id)
    }
    versions = ResearchArtifactRepository(session).list_versions(
        task_id, artifact_type
    )
    return [
        _summary(
            item,
            available_versions=[version.version for version in versions],
            resolved_evidence_ids=evidence_ids,
        )
        for item in versions
    ]


@router.get(
    "/{task_id}/artifacts/{artifact_type}/compare",
    response_model=ArtifactVersionDiffResponse,
)
def compare_artifact_versions(
    task_id: str,
    artifact_type: ArtifactType,
    from_version: int = Query(ge=1),
    to_version: int = Query(ge=1),
    session: Session = Depends(get_session),
) -> ArtifactVersionDiffResponse:
    _require_task(session, task_id)
    repository = ResearchArtifactRepository(session)
    before = repository.get_version(task_id, artifact_type, from_version)
    after = repository.get_version(task_id, artifact_type, to_version)
    if before is None or after is None:
        raise ReportV3Error(
            "ARTIFACT_NOT_FOUND",
            "artifact version not found",
            status_code=404,
        )
    return ArtifactVersionDiffResponse(
        task_id=task_id,
        artifact_type=artifact_type,
        from_version=from_version,
        to_version=to_version,
        differences=_compare(
            before.payload.model_dump(mode="json"),
            after.payload.model_dump(mode="json"),
            "payload",
        ),
    )


@router.get("/{task_id}/artifacts/{artifact_type}", response_model=ResearchArtifact)
def get_artifact(
    task_id: str,
    artifact_type: ArtifactType,
    version: int | None = Query(default=None, ge=1),
    session: Session = Depends(get_session),
) -> ResearchArtifact:
    _require_task(session, task_id)
    repository = ResearchArtifactRepository(session)
    artifact = (
        repository.get_latest(task_id, artifact_type)
        if version is None
        else repository.get_version(task_id, artifact_type, version)
    )
    if artifact is None:
        raise ReportV3Error(
            "ARTIFACT_NOT_FOUND", "artifact not found", status_code=404
        )
    return artifact


@router.post(
    "/{task_id}/artifacts/{artifact_type}/regenerate",
    response_model=RegenerationResult,
)
async def regenerate_artifact(
    task_id: str,
    artifact_type: ArtifactType,
    payload: RegenerateArtifactRequest,
    session: Session = Depends(get_session),
) -> RegenerationResult:
    _require_task(session, task_id)
    return await ResearchReportRegenerationService(session).regenerate_artifact(
        task_id, artifact_type, payload
    )
