"""Append-only persistence for typed ResearchArtifact versions."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, model_validator
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from ..models.evidence import ReportClaim
from ..models.research_artifact import (
    ArtifactPayload,
    ArtifactProvenance,
    ArtifactType,
    ResearchArtifact,
)
from .tables import ResearchArtifactTable


class ArtifactVersionConflict(RuntimeError):
    def __init__(self, task_id: str, artifact_type: ArtifactType) -> None:
        super().__init__(f"artifact version conflict: {task_id}/{artifact_type.value}")
        self.task_id = task_id
        self.artifact_type = artifact_type


class ArtifactCandidate(BaseModel):
    task_id: str
    artifact_type: ArtifactType
    schema_version: str = "1.0"
    payload: ArtifactPayload
    claims: list[ReportClaim] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    provenance: ArtifactProvenance
    created_at: datetime

    @model_validator(mode="after")
    def _validate_payload_match(self) -> "ArtifactCandidate":
        ResearchArtifact(
            id="candidate", task_id=self.task_id, artifact_type=self.artifact_type,
            version=1, schema_version=self.schema_version, payload=self.payload,
            claims=self.claims, evidence_ids=self.evidence_ids,
            provenance=self.provenance, created_at=self.created_at,
        )
        return self

    def to_artifact(self, *, version: int, supersedes_id: str | None) -> ResearchArtifact:
        return ResearchArtifact(
            id=uuid.uuid4().hex,
            version=version,
            supersedes_id=supersedes_id,
            **self.model_dump(),
        )


def _artifact_to_row(artifact: ResearchArtifact) -> ResearchArtifactTable:
    data = artifact.model_dump(mode="json")
    return ResearchArtifactTable(
        id=artifact.id, task_id=artifact.task_id,
        artifact_type=artifact.artifact_type.value, version=artifact.version,
        schema_version=artifact.schema_version, payload=data["payload"],
        claims=data["claims"], evidence_ids=data["evidence_ids"],
        provenance=data["provenance"], created_at=artifact.created_at,
        supersedes_id=artifact.supersedes_id,
    )


def _row_to_artifact(row: ResearchArtifactTable) -> ResearchArtifact:
    return ResearchArtifact.model_validate(
        {
            "id": row.id, "task_id": row.task_id,
            "artifact_type": row.artifact_type, "version": row.version,
            "schema_version": row.schema_version, "payload": row.payload,
            "claims": row.claims or [], "evidence_ids": row.evidence_ids or [],
            "provenance": row.provenance, "created_at": row.created_at,
            "supersedes_id": row.supersedes_id,
        }
    )


class ResearchArtifactRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create_next(
        self, candidate: ArtifactCandidate, *, expected_base_version: int | None = None,
    ) -> ResearchArtifact:
        latest = self.get_latest(candidate.task_id, candidate.artifact_type)
        latest_version = latest.version if latest is not None else 0
        if expected_base_version is not None and expected_base_version != latest_version:
            raise ArtifactVersionConflict(candidate.task_id, candidate.artifact_type)
        artifact = candidate.to_artifact(
            version=latest_version + 1,
            supersedes_id=latest.id if latest is not None else None,
        )
        try:
            self.session.add(_artifact_to_row(artifact))
            self.session.flush()
        except IntegrityError as exc:
            self.session.rollback()
            raise ArtifactVersionConflict(candidate.task_id, candidate.artifact_type) from exc
        return artifact

    def get_latest(self, task_id: str, artifact_type: ArtifactType) -> ResearchArtifact | None:
        row = self.session.exec(
            select(ResearchArtifactTable)
            .where(ResearchArtifactTable.task_id == task_id)
            .where(ResearchArtifactTable.artifact_type == artifact_type.value)
            .order_by(ResearchArtifactTable.version.desc())
        ).first()
        return _row_to_artifact(row) if row is not None else None

    def get_version(
        self, task_id: str, artifact_type: ArtifactType, version: int,
    ) -> ResearchArtifact | None:
        row = self.session.exec(
            select(ResearchArtifactTable)
            .where(ResearchArtifactTable.task_id == task_id)
            .where(ResearchArtifactTable.artifact_type == artifact_type.value)
            .where(ResearchArtifactTable.version == version)
        ).first()
        return _row_to_artifact(row) if row is not None else None

    def list_versions(self, task_id: str, artifact_type: ArtifactType) -> list[ResearchArtifact]:
        rows = self.session.exec(
            select(ResearchArtifactTable)
            .where(ResearchArtifactTable.task_id == task_id)
            .where(ResearchArtifactTable.artifact_type == artifact_type.value)
            .order_by(ResearchArtifactTable.version.desc())
        ).all()
        return [_row_to_artifact(row) for row in rows]

    def list_latest_set(self, task_id: str) -> dict[ArtifactType, ResearchArtifact]:
        result: dict[ArtifactType, ResearchArtifact] = {}
        for artifact_type in ArtifactType:
            artifact = self.get_latest(task_id, artifact_type)
            if artifact is not None:
                result[artifact_type] = artifact
        return result
