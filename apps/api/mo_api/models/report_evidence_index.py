"""Read-only evidence index contracts for immutable report snapshots."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from .enums import EvidenceStrength, SourceType
from .report_v3 import ArtifactReference, CanonicalSectionKey
from .research_artifact import ArtifactProvenance


class ReportEvidenceIndexItem(BaseModel):
    """One task-local evidence item as used by one exact report snapshot."""

    reader_ref: str
    evidence_id: str
    source_title: str
    source_type: SourceType
    source_uri: str
    locator: str | None = None
    strength: EvidenceStrength
    relationship: Literal["support", "contradiction", "gap"] = "support"
    excerpt: str
    captured_at: datetime
    affected_section_keys: list[CanonicalSectionKey] = Field(default_factory=list)
    affected_claim_ids: list[str] = Field(default_factory=list)
    artifact_references: list[ArtifactReference] = Field(default_factory=list)
    artifact_provenance: list[ArtifactProvenance] = Field(default_factory=list)
    also_used_in_report_versions: list[int] = Field(default_factory=list)


class UnresolvedEvidenceReference(BaseModel):
    """A historical citation whose excerpt was not frozen with the snapshot."""

    evidence_id: str
    reader_ref: str | None = None
    affected_section_keys: list[CanonicalSectionKey] = Field(default_factory=list)
    artifact_references: list[ArtifactReference] = Field(default_factory=list)
    availability: Literal["historical_unverifiable"] = "historical_unverifiable"


class ReportEvidenceIndexResponse(BaseModel):
    task_id: str
    report_version: int
    snapshot_id: str
    items: list[ReportEvidenceIndexItem] = Field(default_factory=list)
    unresolved_references: list[UnresolvedEvidenceReference] = Field(default_factory=list)
    prior_versions: list[int] = Field(default_factory=list)
    later_versions: list[int] = Field(default_factory=list)
