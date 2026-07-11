"""Side-effect-free ResearchArtifact version read APIs (PRD F-018/F-019)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlmodel import Session

from ..models.report_v3 import (
    ArtifactDifference,
    ArtifactSummary,
    ArtifactVersionDiffResponse,
    RegenerateArtifactRequest,
    ReportSnapshot,
)
from ..models.research_artifact import ArtifactType, ResearchArtifact
from ..storage.db import get_session
from ..storage.repositories import TaskRepository
from ..storage.research_artifact_repository import ResearchArtifactRepository
from ..services.report_v3_regeneration import ResearchReportRegenerationService


router = APIRouter(prefix="/api/tasks", tags=["artifacts"])


def _require_task(session: Session, task_id: str) -> None:
    if TaskRepository(session).get(task_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="task not found")


def _summary(artifact: ResearchArtifact) -> ArtifactSummary:
    return ArtifactSummary(
        artifact_type=artifact.artifact_type,
        artifact_id=artifact.id,
        version=artifact.version,
        created_at=artifact.created_at,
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
    artifacts = ResearchArtifactRepository(session).list_latest_set(task_id)
    return [_summary(artifacts[kind]) for kind in ArtifactType if kind in artifacts]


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
    return [
        _summary(item)
        for item in ResearchArtifactRepository(session).list_versions(task_id, artifact_type)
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
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="artifact version not found")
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
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="artifact not found")
    return artifact


@router.post(
    "/{task_id}/artifacts/{artifact_type}/regenerate",
    response_model=ReportSnapshot,
)
async def regenerate_artifact(
    task_id: str,
    artifact_type: ArtifactType,
    payload: RegenerateArtifactRequest,
    session: Session = Depends(get_session),
) -> ReportSnapshot:
    _require_task(session, task_id)
    return await ResearchReportRegenerationService(session).regenerate_artifact(
        task_id, artifact_type, payload
    )
