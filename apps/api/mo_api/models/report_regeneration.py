"""Server-owned regeneration preview. Approval is not execution."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .report_recovery import ApprovedBudget
from .research_artifact import ArtifactType


class RegenerationPlan(BaseModel):
    id: str
    task_id: str
    base_snapshot_version: int = Field(ge=1)
    base_artifact_version: int | None = Field(default=None, ge=1)
    contract_fingerprint: str
    target_kind: Literal["section", "artifact", "report"]
    target_key: str
    feedback_id: str
    feedback_category: str | None = None
    owner_artifact_type: ArtifactType | None = None
    artifact_types_to_rebuild: tuple[ArtifactType, ...] = ()
    changed_support_ids: tuple[str, ...] = ()
    rewrite_sections: tuple[str, ...] = ()
    revalidate_sections: tuple[str, ...] = ()
    reuse_sections: tuple[str, ...] = ()
    proposed_budget: ApprovedBudget
    fingerprint: str
    status: Literal["proposed", "approved", "claimed", "completed", "superseded"]
    claimed_idempotency_key: str | None = None


class RegenerationPlanCreate(BaseModel):
    base_version: int = Field(ge=1)
    artifact_base_version: int | None = Field(default=None, ge=1)
    target_kind: Literal["section", "artifact", "report"]
    target_key: str
    feedback: str = Field(min_length=1)
    feedback_category: str | None = None
    idempotency_key: str = Field(min_length=8)


class RegenerationPlanApprove(BaseModel):
    expected_fingerprint: str
    approved_budget: ApprovedBudget
    idempotency_key: str = Field(min_length=8)
    acknowledge_possible_duplicate_charge: bool = False
