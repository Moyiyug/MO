"""证据链领域模型（PRD F-009）。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from .enums import ClaimLabel, EvidenceStrength, MaterialType, SourceType


class EvidenceItem(BaseModel):
    """单条证据（PRD F-009）。"""

    id: str
    task_id: str
    source_type: SourceType
    source_uri: str
    locator: str | None = None
    quote_or_summary: str
    strength: EvidenceStrength = EvidenceStrength.MEDIUM
    material_type: MaterialType | None = None
    used_by: list[str] = Field(default_factory=list)
    created_at: datetime
    # Paper identity (P5). Set only on evidence that came from a paper card.
    paper_scoped: bool = False
    paper_title: str | None = None
    paper_role: str | None = None  # original | survey | benchmark | application | related
    repo_url: str | None = None  # the repo the paper is about, only when known (its own paper)
    model: str | None = None  # model / variant the number or sentence is about, e.g. YOLOv5x
    dataset: str | None = None
    metric: str | None = None
    setting: str | None = None


def paper_meta_of(item) -> dict | None:
    """Identity of paper-scoped evidence as a plain dict; None for repo-own evidence."""
    if not getattr(item, "paper_scoped", False):
        return None
    return {
        "paper_scoped": True,
        "paper_title": getattr(item, "paper_title", None),
        "paper_role": getattr(item, "paper_role", None),
        "repo_url": getattr(item, "repo_url", None),
        "model": getattr(item, "model", None),
        "dataset": getattr(item, "dataset", None),
        "metric": getattr(item, "metric", None),
        "setting": getattr(item, "setting", None),
    }


class ReportClaim(BaseModel):
    """报告论断（PRD F-009 / MO_Backend §4）。"""

    id: str
    claim: str
    label: ClaimLabel
    confidence: float = 0.5
    evidence_ids: list[str] = Field(default_factory=list)
    requires_user_review: bool = False

    @model_validator(mode="after")
    def _evidence_required(self) -> ReportClaim:
        if self.label is not ClaimLabel.PENDING and not self.evidence_ids:
            raise ValueError("non-pending claim must have evidence_ids")
        return self
