"""Typed, versioned research artifacts for Report V3 (PRD F-018)."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from enum import Enum
from typing import Any, Literal, TypeAlias

from pydantic import BaseModel, Field, model_validator

from .evidence import ReportClaim
from .experiment_design import ExperimentDesign, ExperimentReview
from .repo_ingest import canonical_source_uri


class ArtifactType(str, Enum):
    RESEARCH_BRIEF = "research_brief"
    RESEARCH_LANDSCAPE = "research_landscape"
    EVIDENCE_MAP = "evidence_map"
    METHOD_ASSESSMENT = "method_assessment"
    EXPERIMENT_PLAN = "experiment_plan"
    DECISION_MEMO = "decision_memo"


class AuthoringSource(str, Enum):
    DETERMINISTIC_BUILDER = "deterministic_builder"
    MODEL_ENHANCED = "model_enhanced"
    TARGETED_REGENERATION = "targeted_regeneration"
    USER_REVISION = "user_revision"


class LandscapeEntityType(str, Enum):
    REPOSITORY = "repository"
    PAPER = "paper"
    WEB = "web"
    APPROACH = "approach"


class MethodFamily(BaseModel):
    id: str
    name: str
    description: str


class LandscapeEntity(BaseModel):
    id: str
    entity_type: LandscapeEntityType
    name: str
    summary: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)


class LandscapeRelationship(BaseModel):
    source_id: str
    target_id: str
    relationship: str
    evidence_ids: list[str] = Field(default_factory=list)


class SourceCoverage(BaseModel):
    repository_count: int = Field(ge=0)
    paper_count: int = Field(ge=0)
    web_count: int = Field(ge=0)
    approach_count: int = Field(ge=0)
    notes: list[str] = Field(default_factory=list)


class ClaimEvidenceLink(BaseModel):
    claim_id: str
    evidence_ids: list[str] = Field(min_length=1)


class EvidenceSide(BaseModel):
    summary: str
    evidence_ids: list[str] = Field(min_length=1)


class Contradiction(BaseModel):
    topic: str
    left: EvidenceSide
    right: EvidenceSide
    resolution_status: str = "unresolved"


class CoverageGap(BaseModel):
    topic: str
    reason: str
    required_evidence: list[str] = Field(default_factory=list)
    controls_decision: bool | None = None
    affected_claim_ids: list[str] = Field(default_factory=list)
    # Old rows omit these. None/empty means the gap was not scoped.
    code: str | None = None
    object_refs: list[str] = Field(default_factory=list)
    criterion_id: str | None = None

    @model_validator(mode="after")
    def _decision_control_has_claims(self) -> "CoverageGap":
        if self.controls_decision is True and not self.affected_claim_ids:
            raise ValueError(
                "controls_decision requires affected_claim_ids"
            )
        return self


def coverage_gap_reason(
    *,
    missing: str,
    affects: str,
    next_step: str,
    language: str = "en",
) -> str:
    """A citable gap states what is missing, what it affects, and the next step."""
    if language == "zh":
        return f"缺失：{missing}。影响：{affects}。下一步：{next_step}。"
    return f"Missing: {missing}. Affects: {affects}. Next step: {next_step}."


def coverage_gap_is_citable(text: str) -> bool:
    """True only when the frozen text carries all three gap parts."""
    if "缺失：" in text and "影响：" in text and "下一步：" in text:
        return True
    lowered = text.casefold()
    return "missing:" in lowered and "affects:" in lowered and "next step:" in lowered


class SourceStrengthSummary(BaseModel):
    strong: int = Field(ge=0)
    medium: int = Field(ge=0)
    weak: int = Field(ge=0)
    notes: list[str] = Field(default_factory=list)


_OVERCLAIM_RE = re.compile(
    r"accuracy|accurate|准确率|准确度|\bwinner\b|\bwins\b|outperform|superior|"
    r"最佳|胜出|优于|best overall|best method",
    re.IGNORECASE,
)


def comparison_claim_id(task_id: str, canonical_repo_url: str, criterion_id: str) -> str:
    """Stable identity for one approved repository on one comparison axis."""
    raw = json.dumps(
        [task_id, canonical_repo_url, criterion_id],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return f"comparison-{digest}"


def static_assessment_overclaim(text: str) -> bool:
    """Scan a whole static rationale for accuracy or winner wording.

    A formatted claim ``{repo} / {criterion}: {rationale}`` loses that prefix
    once. Text before an internal colon in the rationale still counts.
    """
    head, sep, tail = text.partition(": ")
    if sep and " / " in head:
        text = tail
    return bool(_OVERCLAIM_RE.search(text))


def _safe_repo_url(url: str) -> str:
    if not isinstance(url, str) or not url.strip():
        return ""
    try:
        return canonical_source_uri(url)
    except ValueError:
        return url.strip().rstrip("/")


def evidence_belongs_to_repo(source_uri: str, repo_url: str) -> bool:
    source = _safe_repo_url(source_uri)
    repo = _safe_repo_url(repo_url)
    if not source or not repo:
        return False
    return source == repo or source.startswith(repo + "/")


class ComparisonEvidence(BaseModel):
    criterion: str
    assessment: str
    evidence_ids: list[str] = Field(default_factory=list)
    claim_id: str | None = None

    @model_validator(mode="after")
    def _evidence_or_explicit_gap(self) -> "ComparisonEvidence":
        # Old rows carry evidence and may omit claim_id. A new gap names its
        # pending claim instead of inventing an evidence id.
        if not self.evidence_ids and not self.claim_id:
            raise ValueError(
                "comparison evidence requires evidence_ids or an explicit gap claim_id"
            )
        return self


class MethodAssessment(BaseModel):
    method_id: str
    repo_url: str | None = None
    name: str
    conceptual_contribution: str
    empirical_support: str
    implementation_maturity: str
    reproducibility: str
    transferability: str
    limitations: list[str] = Field(default_factory=list)
    comparison_evidence: list[ComparisonEvidence] = Field(default_factory=list)


class ExperimentHypothesis(BaseModel):
    id: str
    statement: str
    rationale: str
    evidence_ids: list[str] = Field(default_factory=list)
    falsification_criteria: list[str] = Field(min_length=1)


class ExperimentVariables(BaseModel):
    independent: list[str] = Field(default_factory=list)
    dependent: list[str] = Field(default_factory=list)
    controlled: list[str] = Field(default_factory=list)


class Recommendation(BaseModel):
    id: str | None = None
    scenario: str
    recommendation: str
    rationale: str
    evidence_ids: list[str] = Field(min_length=1)
    requires_user_review: Literal[True] = True
    condition_trigger_ids: list[str] = Field(default_factory=list)


class AlternativeOption(BaseModel):
    name: str
    tradeoffs: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)


class DecisionTrigger(BaseModel):
    id: str | None = None
    condition: str
    action: str
    recommendation_ids: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    relationship: Literal["condition_for"] | None = None


class ResearchBriefPayload(BaseModel):
    research_question: str
    objectives: list[str]
    scope: list[str]
    assumptions: list[str]
    constraints: list[str]
    inclusion_criteria: list[str]
    exclusion_criteria: list[str]
    success_criteria: list[str]
    unknowns: list[str]


class ResearchLandscapePayload(BaseModel):
    method_families: list[MethodFamily]
    entities: list[LandscapeEntity]
    relationships: list[LandscapeRelationship]
    field_gaps: list[str]
    source_coverage: SourceCoverage


class EvidenceMapPayload(BaseModel):
    claim_evidence_links: list[ClaimEvidenceLink]
    contradictions: list[Contradiction]
    coverage_gaps: list[CoverageGap]
    source_strength_summary: SourceStrengthSummary
    unresolved_questions: list[str]


class MethodAssessmentPayload(BaseModel):
    methods: list[MethodAssessment]


class ExperimentPlanPayload(BaseModel):
    hypotheses: list[ExperimentHypothesis]
    baselines: list[str]
    variables: ExperimentVariables
    datasets: list[str]
    metrics: list[str]
    ablations: list[str]
    resource_requirements: list[str]
    falsification_criteria: list[str]
    expected_outputs: list[str]
    execution_risks: list[str]
    experiment_design: ExperimentDesign | None = Field(None, exclude_if=lambda value: value is None)
    experiment_review: ExperimentReview | None = Field(None, exclude_if=lambda value: value is None)


class DecisionMemoPayload(BaseModel):
    decision_scope: str
    recommendations: list[Recommendation]
    alternatives: list[AlternativeOption]
    decision_triggers: list[DecisionTrigger]
    limitations: list[str]
    required_next_checks: list[str]
    confidence_statement: str


ArtifactPayload: TypeAlias = (
    ResearchBriefPayload
    | ResearchLandscapePayload
    | EvidenceMapPayload
    | MethodAssessmentPayload
    | ExperimentPlanPayload
    | DecisionMemoPayload
)


class ArtifactProvenance(BaseModel):
    builder_name: str
    builder_version: str
    authoring_source: AuthoringSource
    plan_version: int | None = Field(default=None, ge=1)
    input_artifact_versions: dict[ArtifactType, int] = Field(default_factory=dict)
    input_evidence_ids: list[str] = Field(default_factory=list)
    source_fingerprint: str
    # Version-2 consumer payload captured at build. A later hash mismatch
    # reuses the row when this payload still matches. Rows written before
    # the capture omit it and are compared by the brief and evidence they
    # already store. Not a fingerprint hash.
    research_consumer_payload: dict[str, Any] | None = None
    model_profile_id: str | None = None
    generation_reason: str
    warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _deduplicate_evidence(self) -> "ArtifactProvenance":
        self.input_evidence_ids = list(dict.fromkeys(self.input_evidence_ids))
        return self


_PAYLOAD_TYPES = {
    ArtifactType.RESEARCH_BRIEF: ResearchBriefPayload,
    ArtifactType.RESEARCH_LANDSCAPE: ResearchLandscapePayload,
    ArtifactType.EVIDENCE_MAP: EvidenceMapPayload,
    ArtifactType.METHOD_ASSESSMENT: MethodAssessmentPayload,
    ArtifactType.EXPERIMENT_PLAN: ExperimentPlanPayload,
    ArtifactType.DECISION_MEMO: DecisionMemoPayload,
}


class ResearchArtifact(BaseModel):
    id: str
    task_id: str
    artifact_type: ArtifactType
    version: int = Field(ge=1)
    schema_version: str = "1.0"
    payload: ArtifactPayload
    claims: list[ReportClaim] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    provenance: ArtifactProvenance
    created_at: datetime
    supersedes_id: str | None = None

    @model_validator(mode="after")
    def _validate_envelope(self) -> "ResearchArtifact":
        if not isinstance(self.payload, _PAYLOAD_TYPES[self.artifact_type]):
            raise ValueError("payload does not match artifact_type")
        self.evidence_ids = list(dict.fromkeys(self.evidence_ids))
        return self
