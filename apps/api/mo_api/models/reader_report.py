"""Reader-ready report planning and narrative projection contracts."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, PrivateAttr, ValidationError, field_validator, model_validator
from pydantic_core import PydanticCustomError

from .enums import ClaimLabel, SourceType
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


class NarrativeSentenceField(str, Enum):
    TITLE = "title"
    LEAD = "lead"
    PARAGRAPH = "paragraph"
    TEACHING_EXAMPLE = "teaching_example"
    MISCONCEPTION_CORRECTION = "misconception_correction"
    PROJECT_IMPLICATION = "project_implication"
    LIMITATION = "limitation"
    FOLLOW_UP_QUESTION = "follow_up_question"


class NarrativeSentenceKind(str, Enum):
    CLAIM = "claim"
    RUNTIME_CLAIM = "runtime_claim"
    SOURCE_ATTRIBUTED_CLAIM = "source_attributed_claim"
    TEACHING = "teaching"
    TRANSITION = "transition"
    QUESTION = "question"
    LIMITATION = "limitation"
    PROPOSAL = "proposal"


class NarrativeSentenceLocation(BaseModel):
    field: NarrativeSentenceField
    paragraph_anchor: str | None = None
    item_index: int | None = Field(default=None, ge=0)
    sentence_index: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _field_coordinates(self) -> "NarrativeSentenceLocation":
        if self.field is NarrativeSentenceField.PARAGRAPH:
            if not self.paragraph_anchor or self.item_index is not None:
                raise ValueError(
                    "paragraph locations require paragraph_anchor and no item_index"
                )
        elif self.field in {
            NarrativeSentenceField.TITLE,
            NarrativeSentenceField.LEAD,
        }:
            if self.paragraph_anchor is not None or self.item_index is not None:
                raise ValueError(
                    "title and lead locations do not accept paragraph or item coordinates"
                )
        elif self.paragraph_anchor is not None or self.item_index is None:
            raise ValueError(
                "list locations require item_index and no paragraph_anchor"
            )
        return self


class NarrativeSentence(BaseModel):
    location: NarrativeSentenceLocation
    text: str = Field(min_length=1, max_length=800)
    kind: NarrativeSentenceKind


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


class ReaderReportOutlineChapterRepair(BaseModel):
    """A bounded patch for one outline chapter's teaching contract."""

    section_key: CanonicalSectionKey
    required_ideas: list[str] | None = Field(default=None, min_length=3, max_length=3)
    covered_learning_objectives: list[str] = Field(default_factory=list, max_length=3)
    required_claim_ids: list[str] | None = Field(
        default=None,
        min_length=1,
        max_length=3,
    )


class ReaderReportOutlineRepair(BaseModel):
    """Small model-authored patch; all other outline fields remain server-frozen."""

    central_question: str | None = None
    chapter_repairs: list[ReaderReportOutlineChapterRepair] = Field(
        default_factory=list,
        max_length=len(CANONICAL_SECTION_KEYS),
    )

    @model_validator(mode="before")
    @classmethod
    def _drop_unknown_chapters(cls, data: object) -> object:
        """A repair entry naming no canonical chapter is unusable, not fatal: drop it
        (normalizing case/whitespace/ordinal prefixes first) and keep the first per key."""
        if not isinstance(data, dict) or not isinstance(data.get("chapter_repairs"), list):
            return data
        keys = list(CANONICAL_SECTION_KEYS)
        kept: list[dict] = []
        seen: set[str] = set()
        for item in data["chapter_repairs"]:
            if not isinstance(item, dict):
                continue
            raw = str(item.get("section_key") or "").strip().lower().replace("-", "_").replace(" ", "_")
            raw = raw.lstrip("0123456789._")
            key = raw if raw in keys else None
            if key is None and str(item.get("section_key") or "").strip().isdigit():
                n = int(str(item["section_key"]).strip())
                key = keys[n - 1] if 1 <= n <= len(keys) else None
            if key is None or key in seen:
                continue
            seen.add(key)
            kept.append({**item, "section_key": key})
        return {**data, "chapter_repairs": kept}

    @model_validator(mode="after")
    def _unique_chapter_repairs(self) -> "ReaderReportOutlineRepair":
        keys = [repair.section_key for repair in self.chapter_repairs]
        if len(keys) != len(set(keys)):
            raise ValueError("outline repair chapter keys must be unique")
        return self


class SectionEvidenceItem(BaseModel):
    """An ephemeral, reader-facing reference to source evidence."""

    evidence_id: str
    reader_ref: str
    source_type: SourceType
    source_uri: str
    locator: str | None = None
    quote_or_summary: str
    paper_meta: dict | None = None  # identity of paper-scoped evidence (models.evidence.paper_meta_of)


class NumericObservationContext(BaseModel):
    """Structured context that can be checked without copying source prose."""

    metric: str | None = None
    condition_terms: list[str] = Field(default_factory=list)
    sample: str | None = None
    version: str | None = None

    @model_validator(mode="after")
    def _has_context(self) -> "NumericObservationContext":
        if not (
            self.metric
            or self.condition_terms
            or self.sample
            or self.version
        ):
            raise ValueError("numeric observation context cannot be empty")
        return self


class AllowedNumericObservation(BaseModel):
    """A numeric observation with explicit unit, context, and provenance."""

    value: str
    unit: str
    context: NumericObservationContext | str
    sample_or_version: str | None = None
    captured_at: datetime | None = None
    evidence_ids: list[str]


class ForbiddenClaim(BaseModel):
    """A chapter claim or observation that must not enter reader prose."""

    claim_id: str | None = None
    topic: str | None = None
    reason: str
    evidence_ids: list[str] = Field(default_factory=list)


class SectionEvidenceRelationship(BaseModel):
    """A typed support, contradiction, or gap projected for one chapter."""

    relationship: NarrativeSupportRelationship
    topic: str
    claim_id: str | None = None
    claim_label: ClaimLabel | None = None
    claim_requires_user_review: bool | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    left_summary: str | None = None
    right_summary: str | None = None
    reason: str | None = None
    required_evidence: list[str] = Field(default_factory=list)
    controls_decision: bool | None = None
    affected_claim_ids: list[str] = Field(default_factory=list)


class SectionArtifactProvenance(BaseModel):
    artifact_id: str
    artifact_type: ArtifactType
    version: int
    source_fingerprint: str


class SectionEvidencePacket(BaseModel):
    """Chapter-scoped evidence and provenance for a reader-ready draft."""

    task_id: str
    section_key: CanonicalSectionKey
    research_question: str
    scope: list[str]
    evidence: list[SectionEvidenceItem] = Field(default_factory=list)
    support_relationships: list[SectionEvidenceRelationship] = Field(default_factory=list)
    contradiction_relationships: list[SectionEvidenceRelationship] = Field(default_factory=list)
    gap_relationships: list[SectionEvidenceRelationship] = Field(default_factory=list)
    allowed_numeric_observations: list[AllowedNumericObservation] = Field(default_factory=list)
    forbidden_claims: list[ForbiddenClaim] = Field(default_factory=list)
    artifact_provenance: list[SectionArtifactProvenance] = Field(default_factory=list)
    fingerprint: str

    @property
    def relationships(self) -> list[SectionEvidenceRelationship]:
        return [
            *self.support_relationships,
            *self.contradiction_relationships,
            *self.gap_relationships,
        ]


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
            raise PydanticCustomError(
                "canonical_chapter_plan_order",
                "chapter plans must contain each canonical section exactly once "
                "in canonical order",
            )
        return self


class NarrativeParagraph(BaseModel):
    anchor: str = Field(min_length=1, max_length=80)
    text: str = Field(min_length=1, max_length=800)


class NarrativeClaimAnchor(BaseModel):
    paragraph_anchor: str | None = None
    sentence_index: int = Field(default=0, ge=0)
    location: NarrativeSentenceLocation | None = None
    sentence_content_hash: str | None = Field(
        default=None,
        pattern=r"^sha256:[0-9a-f]{64}$",
    )
    section_draft_fingerprint: str | None = Field(
        default=None,
        pattern=r"^sha256:[0-9a-f]{64}$",
    )
    claim_id: str = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)
    label: ClaimLabel
    relationship: NarrativeSupportRelationship
    requires_user_review: bool = False

    @model_validator(mode="after")
    def _evidence_required(self) -> "NarrativeClaimAnchor":
        if self.label is not ClaimLabel.PENDING and not self.evidence_ids:
            raise ValueError("non-pending narrative claim anchor must have evidence_ids")
        return self


class NarrativeAnchorRepair(BaseModel):
    """A bounded model response that can only add anchors to frozen prose."""

    claim_anchors: list[NarrativeClaimAnchor] = Field(default_factory=list)


class NarrativeAnchorBinding(BaseModel):
    """Compact model-authored evidence binding for one generated sentence."""

    claim_id: str = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)
    label: ClaimLabel
    relationship: NarrativeSupportRelationship
    requires_user_review: bool = False

    @model_validator(mode="after")
    def _evidence_required(self) -> "NarrativeAnchorBinding":
        if self.label is not ClaimLabel.PENDING and not self.evidence_ids:
            raise ValueError("non-pending narrative binding must have evidence_ids")
        return self


class NarrativeAnchorRepairByIdItem(BaseModel):
    sentence_id: str = Field(pattern=r"^[0-9a-f]{12}$")
    anchors: list[NarrativeAnchorBinding] = Field(min_length=1, max_length=2)


class NarrativeAnchorRepairById(BaseModel):
    """Anchor repair keyed by server-owned sentence_id; the server maps ids to locations."""

    bindings: list[NarrativeAnchorRepairByIdItem] = Field(default_factory=list, max_length=16)


class NarrativeSentenceBinding(BaseModel):
    location: NarrativeSentenceLocation
    kind: NarrativeSentenceKind
    # Some providers occasionally preserve the sentence coordinate but omit its
    # compact anchors. Accept that intermediate shape so the existing bounded
    # anchor-repair stage can bind the frozen prose; the final draft validator
    # still rejects any sentence that remains unanchored.
    anchors: list[NarrativeAnchorBinding] = Field(default_factory=list, max_length=2)


class NarrativeSectionProse(BaseModel):
    """P1-20 prose-only section output; the server attaches support by sentence_id."""

    section_key: CanonicalSectionKey
    title: str = Field(min_length=1, max_length=160)
    lead: str = Field(min_length=1, max_length=500)
    paragraphs: list[NarrativeParagraph] = Field(max_length=4)
    teaching_examples: list[str] = Field(default_factory=list, max_length=2)
    misconception_corrections: list[str] = Field(default_factory=list, max_length=2)
    project_implications: list[str] = Field(default_factory=list, max_length=2)
    limitations: list[str] = Field(default_factory=list, max_length=2)
    follow_up_questions: list[str] = Field(default_factory=list, max_length=2)


class GlossaryEntry(BaseModel):
    term: str = Field(min_length=1, max_length=60)
    definition: str = Field(min_length=1, max_length=200)


class NarrativeSectionCited(NarrativeSectionProse):
    """Write-first output: free prose carrying inline [E#] / [T] markers (2026-10-12)."""

    key_takeaway: str | None = Field(default=None, max_length=200)
    glossary: list[GlossaryEntry] = Field(default_factory=list, max_length=4)

    @model_validator(mode="before")
    @classmethod
    def _forgiving_shape(cls, data):
        """Trim over-long lists/strings instead of failing the call (format errors cost money)."""
        if not isinstance(data, dict):
            return data
        data = dict(data)
        for name, limit in (("title", 160), ("lead", 500), ("key_takeaway", 200)):
            if isinstance(data.get(name), str):
                data[name] = data[name][:limit]
        paragraphs = data.get("paragraphs")
        if isinstance(paragraphs, list):
            fixed = []
            for index, item in enumerate(paragraphs[:4], start=1):
                if isinstance(item, str):
                    item = {"anchor": f"p{index}", "text": item}
                if isinstance(item, dict) and isinstance(item.get("text"), str) and item["text"].strip():
                    fixed.append({"anchor": str(item.get("anchor") or f"p{index}")[:80], "text": item["text"][:800]})
            anchors = [p["anchor"] for p in fixed]
            if len(set(anchors)) != len(anchors):
                fixed = [{**p, "anchor": f"p{i}"} for i, p in enumerate(fixed, start=1)]
            data["paragraphs"] = fixed
        for name in ("teaching_examples", "misconception_corrections", "project_implications",
                     "limitations", "follow_up_questions"):
            value = data.get(name)
            if isinstance(value, str):
                value = [value]
            if isinstance(value, list):
                data[name] = [str(v)[:800] for v in value if isinstance(v, str) and v.strip()][:2]
            elif value is None:
                data[name] = []
        glossary = data.get("glossary")
        if isinstance(glossary, list):
            data["glossary"] = [
                {"term": str(g.get("term"))[:60], "definition": str(g.get("definition"))[:200]}
                for g in glossary
                if isinstance(g, dict) and g.get("term") and g.get("definition")
            ][:4]
        elif glossary is not None:
            data["glossary"] = []
        return data


class NarrativeSectionGeneration(BaseModel):
    """Compact model output materialized into a full server-owned draft."""

    section_key: CanonicalSectionKey
    title: str = Field(min_length=1, max_length=160)
    lead: str = Field(min_length=1, max_length=500)
    paragraphs: list[NarrativeParagraph] = Field(max_length=4)
    teaching_examples: list[str] = Field(default_factory=list, max_length=2)
    misconception_corrections: list[str] = Field(default_factory=list, max_length=2)
    project_implications: list[str] = Field(default_factory=list, max_length=2)
    limitations: list[str] = Field(default_factory=list, max_length=2)
    follow_up_questions: list[str] = Field(default_factory=list, max_length=2)
    sentence_bindings: list[NarrativeSentenceBinding] = Field(
        default_factory=list,
        max_length=16,
    )
    # Accepted only to resume older persisted/test responses; new prompts never emit
    # these duplicated fields.
    claim_anchors: list[NarrativeClaimAnchor] = Field(
        default_factory=list,
        max_length=24,
        exclude=True,
    )
    sentence_annotations: list[NarrativeSentence] = Field(
        default_factory=list,
        max_length=16,
        exclude=True,
    )
    _binding_rejections: list[str] = PrivateAttr(default_factory=list)

    @model_validator(mode="wrap")
    @classmethod
    def _lenient_sentence_bindings(cls, data, handler):
        """Drop invalid bindings one by one instead of rejecting the whole section."""
        rejected: list[str] = []
        if isinstance(data, dict) and isinstance(data.get("sentence_bindings"), list):
            raw = data["sentence_bindings"]
            kept = []
            for index, item in enumerate(raw):
                try:
                    NarrativeSentenceBinding.model_validate(item)
                except ValidationError as exc:
                    errors = exc.errors(include_url=False, include_input=False, include_context=False)
                    rejected.append(f"{index}:{errors[0]['type'] if errors else 'invalid'}")
                    continue
                kept.append(item)
            if raw and not kept:
                # Nothing usable: keep the original payload so the detailed
                # schema errors drive the existing contract retry.
                return handler(data)
            if len(kept) > 16:
                rejected.extend(f"{index}:too_many" for index in range(16, len(kept)))
                kept = kept[:16]
            data = {**data, "sentence_bindings": kept}
        instance = handler(data)
        instance._binding_rejections = rejected
        return instance

    @model_validator(mode="after")
    def _paragraph_anchor_integrity(self) -> "NarrativeSectionGeneration":
        anchors = [paragraph.anchor for paragraph in self.paragraphs]
        if len(anchors) != len(set(anchors)):
            raise ValueError("paragraph anchors must be unique within a section")
        return self


class NarrativeSectionDraft(BaseModel):
    section_key: CanonicalSectionKey
    title: str = Field(min_length=1, max_length=160)
    lead: str = Field(min_length=1, max_length=500)
    paragraphs: list[NarrativeParagraph] = Field(max_length=4)
    teaching_examples: list[str] = Field(default_factory=list, max_length=2)
    misconception_corrections: list[str] = Field(default_factory=list, max_length=2)
    project_implications: list[str] = Field(default_factory=list, max_length=2)
    claim_anchors: list[NarrativeClaimAnchor] = Field(default_factory=list, max_length=24)
    limitations: list[str] = Field(default_factory=list, max_length=2)
    follow_up_questions: list[str] = Field(default_factory=list, max_length=2)
    sentence_annotations: list[NarrativeSentence] = Field(
        default_factory=list,
        max_length=40,
    )

    @model_validator(mode="after")
    def _paragraph_anchor_integrity(self) -> "NarrativeSectionDraft":
        paragraph_anchors = [paragraph.anchor for paragraph in self.paragraphs]
        if len(paragraph_anchors) != len(set(paragraph_anchors)):
            raise ValueError("paragraph anchors must be unique within a section")
        unknown_anchors = {
            anchor.paragraph_anchor
            for anchor in self.claim_anchors
            if (
                anchor.location is None
                and anchor.paragraph_anchor not in paragraph_anchors
            )
            or (
                anchor.location is not None
                and anchor.location.field is NarrativeSentenceField.PARAGRAPH
                and anchor.location.paragraph_anchor not in paragraph_anchors
            )
        }
        if unknown_anchors:
            raise ValueError("claim anchors must point at an existing paragraph")
        return self


class ReviewSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class GroundingReviewIssue(BaseModel):
    issue_code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{2,63}$")
    severity: ReviewSeverity
    section_key: CanonicalSectionKey
    paragraph_anchor: str | None = None
    claim_id: str | None = None
    revision_instruction: str = Field(min_length=1, max_length=500)
    message: str = Field(min_length=1, max_length=1_000)
    evidence_ids: list[str] = Field(default_factory=list)
    issue_fingerprint: str | None = Field(default=None, min_length=8, max_length=128)


class GroundingBindingAssessment(BaseModel):
    """Grounding judgment for one exact server-bound narrative anchor."""

    section_key: CanonicalSectionKey | None = None
    location: NarrativeSentenceLocation
    sentence_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    claim_id: str = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)
    relationship: NarrativeSupportRelationship
    status: Literal["supported", "unsupported"]
    rationale: str = Field(min_length=1, max_length=500)


class GroundingReview(BaseModel):
    review_kind: Literal["grounding"] = "grounding"
    review_stage: Literal["pre_edit", "post_edit"] = "pre_edit"
    status: Literal["pass", "needs_revision"]
    summary: str = Field(min_length=1, max_length=1_000)
    issues: list[GroundingReviewIssue] = Field(default_factory=list)
    resolved_issue_fingerprints: list[str] = Field(default_factory=list)
    draft_fingerprint: str | None = Field(
        default=None,
        pattern=r"^sha256:[0-9a-f]{64}$",
    )
    reviewed_sentence_hashes: list[str] = Field(default_factory=list)
    binding_assessments: list[GroundingBindingAssessment] = Field(
        default_factory=list
    )


class GroundingBindingJudgment(BaseModel):
    """Compact judgment; indexed review requires the server-issued coordinate."""

    review_index: int | None = Field(default=None, ge=0, strict=True)
    status: Literal["supported", "unsupported"]
    rationale: str = Field(min_length=1, max_length=300)


class GroundingReviewGeneration(BaseModel):
    """Compact grounding output with backward-compatible legacy fields."""

    review_kind: Literal["grounding"] = "grounding"
    review_stage: Literal["pre_edit", "post_edit"] = "pre_edit"
    status: Literal["pass", "needs_revision"]
    summary: str = Field(min_length=1, max_length=1_000)
    issues: list[GroundingReviewIssue] = Field(default_factory=list, max_length=32)
    resolved_issue_fingerprints: list[str] = Field(default_factory=list)
    binding_judgments: list[GroundingBindingJudgment] = Field(
        default_factory=list,
        max_length=96,
    )
    # Legacy fields remain input-compatible for resumed stages and tests. New
    # prompts omit them because the server owns every identifier and hash.
    draft_fingerprint: str | None = Field(
        default=None,
        pattern=r"^sha256:[0-9a-f]{64}$",
        exclude=True,
    )
    reviewed_sentence_hashes: list[str] = Field(default_factory=list, exclude=True)
    binding_assessments: list[GroundingBindingAssessment] = Field(
        default_factory=list,
        exclude=True,
    )


class PedagogyReviewIssue(BaseModel):
    issue_code: str = Field(pattern=r"^[A-Z][A-Z0-9_]{2,63}$")
    severity: ReviewSeverity
    section_key: CanonicalSectionKey
    paragraph_anchor: str | None = None
    revision_instruction: str = Field(min_length=1, max_length=500)
    message: str = Field(min_length=1, max_length=1_000)


class PedagogyReview(BaseModel):
    review_kind: Literal["pedagogy"] = "pedagogy"
    status: Literal["pass", "needs_revision"]
    summary: str = Field(min_length=1, max_length=1_000)
    issues: list[PedagogyReviewIssue] = Field(default_factory=list)


class GlobalEditResult(BaseModel):
    edited_section_drafts: list[NarrativeSectionDraft]
    change_summary: str = Field(min_length=1, max_length=2_000)
    warnings: list[str] = Field(default_factory=list)


class NarrativeSentenceEdit(BaseModel):
    section_key: CanonicalSectionKey
    location: NarrativeSentenceLocation
    replacement_text: str = Field(min_length=1, max_length=800)


class GlobalEditGeneration(BaseModel):
    """Compact sentence patches materialized against server-owned drafts."""

    sentence_edits: list[NarrativeSentenceEdit] = Field(
        default_factory=list,
        max_length=16,
    )
    change_summary: str = Field(min_length=1, max_length=2_000)
    warnings: list[str] = Field(default_factory=list, max_length=16)
    # Backward-compatible input for persisted/test outputs from the previous
    # full-draft editor contract. New prompts omit this field.
    edited_section_drafts: list[NarrativeSectionDraft] = Field(
        default_factory=list,
        exclude=True,
    )

    @model_validator(mode="after")
    def _unique_sentence_edits(self) -> "GlobalEditGeneration":
        keys = [
            (edit.section_key, edit.location.model_dump_json())
            for edit in self.sentence_edits
        ]
        if len(keys) != len(set(keys)):
            raise ValueError("global editor sentence locations must be unique")
        return self


class ClaimStanceJudgment(BaseModel):
    """One judged (claim, evidence) pair; the server binds it by pair_index."""

    pair_index: int = Field(ge=0, strict=True)
    label: Literal["supports", "refutes", "neutral"]
    confidence: float = Field(ge=0.0, le=1.0)


class ClaimStanceResponse(BaseModel):
    judgments: list[ClaimStanceJudgment] = Field(default_factory=list, max_length=64)
    _rejected: list[str] = PrivateAttr(default_factory=list)

    @model_validator(mode="wrap")
    @classmethod
    def _lenient_judgments(cls, data, handler):
        """Drop malformed judgments one by one; they simply stay unverified."""
        rejected: list[str] = []
        if isinstance(data, dict) and isinstance(data.get("judgments"), list):
            kept = []
            for index, item in enumerate(data["judgments"][:64]):
                try:
                    ClaimStanceJudgment.model_validate(item)
                except ValidationError as exc:
                    errors = exc.errors(include_url=False, include_input=False, include_context=False)
                    rejected.append(f"{index}:{errors[0]['type'] if errors else 'invalid'}")
                    continue
                kept.append(item)
            data = {**data, "judgments": kept}
        instance = handler(data)
        instance._rejected = rejected
        return instance


_SENTENCE_END = ("。", "！", "？", ".", "!", "?", "」", "”", "）", ")")


class SlotSentence(BaseModel):
    """Slot flow (2026-10-12): one model sentence and the server slots it verbalizes."""

    text: str = ""
    slot_ids: list[str] = Field(default_factory=list)

    @field_validator("slot_ids", mode="before")
    @classmethod
    def _ids(cls, value):
        if value is None:
            return []
        if isinstance(value, str):
            return [value] if value else []
        return value


def _salvage_sentences(items) -> list[dict]:
    """Keep every well-formed sentence, drop the broken ones (never fail the chapter)."""
    kept: list[dict] = []
    for item in items if isinstance(items, list) else []:
        if isinstance(item, str):
            item = {"text": item}
        if not isinstance(item, dict):
            continue
        text = item.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        try:
            kept.append(SlotSentence.model_validate({"text": text, "slot_ids": item.get("slot_ids")}).model_dump())
        except ValidationError:
            continue
    return kept


class SlotParagraph(BaseModel):
    sentences: list[SlotSentence] = Field(default_factory=list, max_length=8)


class SlotRepairChapter(BaseModel):
    section_key: str = ""
    sentences: list[SlotSentence] = Field(default_factory=list)


class SlotRepairBatch(BaseModel):
    """Answer of the batched slot repair: new sentences per chapter (forgiving)."""

    chapters: list[SlotRepairChapter] = Field(default_factory=list)

    def for_section(self, key: str):
        sentences = [s for ch in self.chapters if ch.section_key == key for s in ch.sentences][:8]
        if not sentences:
            return None
        return SlotVerbalization.model_validate(
            {"paragraphs": [{"sentences": [s.model_dump() for s in sentences]}]})


class SlotVerbalization(BaseModel):
    """JSON answer of the ``section_verbalize`` stage. Forgiving: trims instead of failing."""

    # P3 (2026-10-23): chapter heading written from this chapter's own slots; server-checked
    title: str | None = None
    lead: list[SlotSentence] = Field(default_factory=list, max_length=3)
    paragraphs: list[SlotParagraph] = Field(default_factory=list, max_length=4)
    _truncated: bool = PrivateAttr(default=False)  # provider stopped at the token limit
    _dropped: int = PrivateAttr(default=0)  # malformed items removed during salvage

    def drop_tail(self) -> None:
        """A truncated answer: drop the last sentence only when it was cut mid-way.

        A sentence that ends in terminal punctuation is complete and is kept.
        """
        last: list[SlotSentence] | None = None
        for paragraph in reversed(self.paragraphs):
            if paragraph.sentences:
                last = paragraph.sentences
                break
        else:
            if self.lead:
                last = self.lead
        if last and not last[-1].text.rstrip().endswith(_SENTENCE_END):
            last.pop()
        self.paragraphs = [p for p in self.paragraphs if p.sentences]

    @model_validator(mode="before")
    @classmethod
    def _forgiving(cls, data):
        if not isinstance(data, dict):
            return data
        data = dict(data)
        if "lead" not in data and "paragraphs" not in data and len(data) == 1:
            inner = next(iter(data.values()))  # {"chapter": {...}} style wrapper
            if isinstance(inner, dict):
                data = dict(inner)
        if isinstance(data.get("lead"), dict):
            data["lead"] = [data["lead"]]
        if isinstance(data.get("lead"), str):
            data["lead"] = [data["lead"]]
        if isinstance(data.get("lead"), list):
            data["lead"] = _salvage_sentences(data["lead"])[:3]
        elif "lead" in data:
            data["lead"] = []
        if isinstance(data.get("paragraphs"), dict):
            data["paragraphs"] = [data["paragraphs"]]
        if not isinstance(data.get("paragraphs"), list):
            data["paragraphs"] = []
        if isinstance(data.get("paragraphs"), list):
            paragraphs = []
            for item in data["paragraphs"][:4]:
                # models sometimes drop the {"sentences": ...} wrapper; accept the obvious shapes
                if isinstance(item, (str, list)) or (isinstance(item, dict) and "sentences" not in item):
                    item = {"sentences": item if isinstance(item, list) else [item]}
                if not (isinstance(item, dict) and isinstance(item.get("sentences"), list)):
                    continue  # unusable paragraph: drop it, keep the rest
                kept = _salvage_sentences(item["sentences"])[:8]
                if kept:
                    paragraphs.append({"sentences": kept})
            data["paragraphs"] = paragraphs
        return data
