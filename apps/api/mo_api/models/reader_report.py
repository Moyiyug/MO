"""Reader-ready report planning and narrative projection contracts."""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .enums import ClaimLabel
from .report_v3 import (
    CANONICAL_SECTION_KEYS,
    CanonicalSectionKey,
    ReportConclusionStatus,
)
from .research_artifact import ArtifactType


class NarrativeSupportRelationship(str, Enum):
    SUPPORT = "support"
    CONTRADICTION = "contradiction"
    GAP = "gap"


class ReaderReportChapterPlan(BaseModel):
    section_key: CanonicalSectionKey
    purpose: str
    questions: list[str]
    concepts: list[str]
    allowed_artifact_types: list[ArtifactType]
    required_claim_ids: list[str]
    required_evidence_topics: list[str]
    planned_examples: list[str]
    previous_connection: str | None = None
    next_connection: str | None = None
    forbidden_overclaims: list[str]
    required_ideas: list[str]


class ReaderReportOutline(BaseModel):
    title: str
    audience_level: Literal["undergraduate_and_graduate"]
    learning_objectives: list[str]
    prerequisite_concepts: list[str]
    core_terms: list[str]
    central_question: str
    argument_thesis: str
    chapter_plans: list[ReaderReportChapterPlan]
    common_misconceptions: list[str]
    expected_conclusion_status: ReportConclusionStatus
    evidence_gap_summary: list[str]
    language: Literal["zh", "en"]

    @model_validator(mode="after")
    def _canonical_chapter_plan_order(self) -> "ReaderReportOutline":
        section_keys = [plan.section_key for plan in self.chapter_plans]
        if section_keys != list(CANONICAL_SECTION_KEYS):
            raise ValueError(
                "chapter plans must contain each canonical section exactly once "
                "in canonical order"
            )
        return self


class NarrativeParagraph(BaseModel):
    anchor: str
    text: str


class NarrativeClaimAnchor(BaseModel):
    paragraph_anchor: str
    claim_id: str
    evidence_ids: list[str] = Field(default_factory=list)
    label: ClaimLabel
    relationship: NarrativeSupportRelationship
    requires_user_review: bool = False

    @model_validator(mode="after")
    def _evidence_required(self) -> "NarrativeClaimAnchor":
        if self.label is not ClaimLabel.PENDING and not self.evidence_ids:
            raise ValueError("non-pending narrative claim anchor must have evidence_ids")
        return self


class NarrativeSectionDraft(BaseModel):
    section_key: CanonicalSectionKey
    title: str
    lead: str
    paragraphs: list[NarrativeParagraph]
    teaching_examples: list[str] = Field(default_factory=list)
    misconception_corrections: list[str] = Field(default_factory=list)
    project_implications: list[str] = Field(default_factory=list)
    claim_anchors: list[NarrativeClaimAnchor] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    follow_up_questions: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _paragraph_anchor_integrity(self) -> "NarrativeSectionDraft":
        paragraph_anchors = [paragraph.anchor for paragraph in self.paragraphs]
        if len(paragraph_anchors) != len(set(paragraph_anchors)):
            raise ValueError("paragraph anchors must be unique within a section")
        unknown_anchors = {
            anchor.paragraph_anchor
            for anchor in self.claim_anchors
            if anchor.paragraph_anchor not in paragraph_anchors
        }
        if unknown_anchors:
            raise ValueError("claim anchors must point at an existing paragraph")
        return self
