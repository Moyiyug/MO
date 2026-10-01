"""Frozen research-support contracts. Servers fill every identity and hash."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .enums import ClaimLabel
from .evidence import EvidenceItem
from .report_v3 import (
    ArtifactReference,
    CanonicalSectionKey,
    ReportConclusionStatus,
)
from .reader_report import AllowedNumericObservation, NarrativeParagraph, NarrativeSentenceLocation
from .research_artifact import ArtifactType


class FrozenDTO(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PlanFieldRef(FrozenDTO):
    plan_id: str
    plan_version: int = Field(ge=1)
    pointer: str
    value_hash: str


class EvidenceRef(FrozenDTO):
    evidence_id: str
    content_hash: str


class ResearchContract(FrozenDTO):
    contract_version: Literal["research-contract-v2"] = "research-contract-v2"
    task_id: str
    plan_id: str
    plan_version: int = Field(ge=1)
    goal: str
    template: Literal[
        "research_landscape",
        "reproduction_review",
        "method_selection",
        "experiment_planning",
    ]
    output_language: Literal["zh", "en"]
    approved_objects: tuple[str, ...]
    confirmed_constraints: tuple[PlanFieldRef, ...]
    unknowns: tuple[str, ...]
    fingerprint: str


class SupportOrigin(FrozenDTO):
    artifact: ArtifactReference | None = None
    plan_field: PlanFieldRef | None = None
    pointer: str
    value_hash: str

    @model_validator(mode="after")
    def _exactly_one_source(self) -> "SupportOrigin":
        if (self.artifact is None) == (self.plan_field is None):
            raise ValueError("support origin requires exactly one source")
        return self


class SupportEntry(FrozenDTO):
    support_id: str
    kind: Literal["claim", "source_observation", "constraint", "proposal", "gap"]
    origin: SupportOrigin
    claim_id: str | None = None
    label: ClaimLabel | None = None
    text: str
    evidence_refs: tuple[EvidenceRef, ...]
    depends_on: tuple[str, ...]
    allowed_uses: tuple[
        Literal["assertion", "source_attribution", "scope", "planned_action", "gap_notice"],
        ...,
    ]
    affected_requirement_ids: tuple[str, ...] = ()
    requires_user_review: bool = True
    object_refs: tuple[str, ...] = ()
    criterion_id: str | None = None


class SupportRelation(FrozenDTO):
    relation_id: str
    kind: Literal["support", "contradiction", "gap", "condition_for"]
    origin: SupportOrigin
    subject_support_ids: tuple[str, ...]
    evidence_refs: tuple[EvidenceRef, ...]
    affected_requirement_ids: tuple[str, ...]
    description: str


class SupportCatalog(FrozenDTO):
    catalog_version: Literal["support-catalog-v2"] = "support-catalog-v2"
    task_id: str
    contract_fingerprint: str
    entries: tuple[SupportEntry, ...]
    relations: tuple[SupportRelation, ...]
    fingerprint: str


class ChapterRequirement(FrozenDTO):
    requirement_id: str
    purpose: str
    required_use: Literal[
        "assertion", "source_attribution", "scope", "planned_action", "gap_notice"
    ]
    support_ids: tuple[str, ...]
    gap_ids: tuple[str, ...]
    status: Literal["supported", "bounded", "gap", "needs_user"]


class ChapterSupportPlan(FrozenDTO):
    section_key: CanonicalSectionKey
    owner_artifact_type: ArtifactType
    requirements: tuple[ChapterRequirement, ...]
    support_ids: tuple[str, ...]
    conclusion_ceiling: ReportConclusionStatus
    dependency_fingerprint: str
    # Stored default stays blocked. compile_chapter_support sets the real value.
    write_disposition: Literal["write", "bounded_gap", "block"] = "block"
    blocking_codes: tuple[str, ...] = ()


class ReportPreflightResult(FrozenDTO):
    disposition: Literal["ready", "bounded", "waiting_user", "invalid"]
    issue_codes: tuple[str, ...]
    chapters: tuple[ChapterSupportPlan, ...]
    fingerprint: str


class SentenceBindingV2(FrozenDTO):
    location: NarrativeSentenceLocation
    sentence_hash: str
    kind: Literal[
        "assertion", "source_attribution", "scope", "proposal", "gap", "structural"
    ]
    support_ids: tuple[str, ...]
    structural_reason: Literal["heading", "transition", "question"] | None = None


class NumericSupportBinding(FrozenDTO):
    """Points at one AllowedNumericObservation. It does not copy the number."""

    observation_fingerprint: str
    support_id: str
    quantity_kind: Literal["observed", "evaluated", "planned", "constraint"]


class SectionEvidencePacketV2(FrozenDTO):
    schema_version: Literal["section-packet-v2"] = "section-packet-v2"
    task_id: str
    section_key: CanonicalSectionKey
    contract_fingerprint: str
    chapter_plan: ChapterSupportPlan
    selected_support_entries: tuple[SupportEntry, ...]
    evidence: tuple[EvidenceItem, ...]
    relations: tuple[SupportRelation, ...]
    allowed_numeric_observations: tuple[AllowedNumericObservation, ...]
    numeric_support_bindings: tuple[NumericSupportBinding, ...] = ()
    fingerprint: str


class NarrativeSectionDraftV2(FrozenDTO):
    schema_version: Literal["section-draft-v2"] = "section-draft-v2"
    section_key: CanonicalSectionKey
    title: str
    lead: str
    paragraphs: tuple[NarrativeParagraph, ...]
    teaching_examples: tuple[str, ...]
    misconception_corrections: tuple[str, ...]
    project_implications: tuple[str, ...]
    limitations: tuple[str, ...]
    follow_up_questions: tuple[str, ...]
    bindings: tuple[SentenceBindingV2, ...]
