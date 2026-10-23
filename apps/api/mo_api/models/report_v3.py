"""Immutable Report V3 snapshots, evaluations, and write requests."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal, TypeAlias

from pydantic import BaseModel, Field, model_validator

from .enums import OutputLanguage
from .evidence import ReportClaim
from .mechanism import MechanismExplainer
from .mechanism_figure import MechanismFigure
from .paper import PaperScoutResult
from .method_comparison import MethodComparisonTable
from .research_artifact import (
    ArtifactProvenance,
    ArtifactType,
    AuthoringSource,
    ResearchArtifact,
)


CANONICAL_SECTION_KEYS = (
    "conclusion",
    "problem_framing",
    "research_landscape",
    "method_comparison",
    "gaps_and_contradictions",
    "experiment_plan",
    "decision_path",
    "limitations_and_references",
)
CanonicalSectionKey: TypeAlias = Literal[
    "conclusion", "problem_framing", "research_landscape", "method_comparison",
    "gaps_and_contradictions", "experiment_plan", "decision_path",
    "limitations_and_references",
]
FeedbackCategory: TypeAlias = Literal[
    "depth",
    "accuracy",
    "structure",
    "examples",
    "repetition",
    "evidence_boundary",
]
RevisionFeedbackCategory: TypeAlias = FeedbackCategory | Literal["unspecified"]


class RevisionDirective(BaseModel):
    """Bounded user revision data for one canonical narrative section."""

    target_section: CanonicalSectionKey
    feedback_category: RevisionFeedbackCategory = "unspecified"
    feedback: str = Field(min_length=1, max_length=4000)


class ReportSnapshotStatus(str, Enum):
    DRAFT = "draft"
    BLOCKED = "blocked"
    CONFIRMED = "confirmed"


class ReportConclusionStatus(str, Enum):
    SUPPORTED = "supported"
    CONDITIONAL = "conditional"
    INSUFFICIENT = "insufficient"


class PublicationLevel(str, Enum):
    READER_READY = "reader_ready"
    READER_READY_WITH_GAPS = "reader_ready_with_gaps"
    BLOCKED = "blocked"
    LEGACY = "legacy"


class GapItem(BaseModel):
    claim_key: str
    section_key: str
    sentence_id: str
    verdict: Literal["contradicted", "insufficient"]


class GapSummary(BaseModel):
    """Evidence-ledger counts for one snapshot (P1-17). Observation only."""

    ledger_version: str = "ledger-v1"
    claims: int = Field(default=0, ge=0)
    supported: int = Field(default=0, ge=0)
    contradicted: int = Field(default=0, ge=0)
    insufficient: int = Field(default=0, ge=0)
    critical_not_supported: int = Field(default=0, ge=0)
    unverified_links: int = Field(default=0, ge=0)
    ledger_level: PublicationLevel | None = None   # 账本判定档位；P1-19 enforce 后即实际发布档位
    gaps: list[GapItem] = Field(default_factory=list, max_length=200)


class ArtifactReference(BaseModel):
    artifact_type: ArtifactType
    artifact_id: str
    version: int = Field(ge=1)


class CitedEvidenceRef(BaseModel):
    ref: str
    evidence_id: str


class ReportSectionV3(BaseModel):
    key: CanonicalSectionKey
    title: str
    markdown: str
    primary_artifact_type: ArtifactType
    claims: list[ReportClaim] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    comparison_table: MethodComparisonTable | None = None
    # 本章正文里的 [E03] 等编号是章节内编号；这里给出 编号 → 证据 id 的映射，
    # 读者端据此只展示本章真正引用的证据。旧快照为空列表。
    cited_evidence: list[CitedEvidenceRef] = Field(default_factory=list)
    # P1/P3 (2026-10-23): an evidence-poor chapter is folded into another one and hidden from
    # the reader (navigation + markdown); old snapshots default to visible.
    hidden: bool = False


class ReportSnapshotProvenance(BaseModel):
    renderer_name: str
    renderer_version: str
    source_fingerprint: str
    generation_reason: str = "workflow"
    model_profile_id: str | None = None
    # write_first: paid calls, token usage and cost estimate for this snapshot
    usage_summary: dict | None = None
    # slot flow: per-sentence source (template / model), fallback reasons, conclusion status basis
    slot_trace: dict | None = None


class ReportSnapshot(BaseModel):
    id: str
    task_id: str
    version: int = Field(ge=1)
    schema_version: str = "1.0"
    report_template: str
    artifact_references: list[ArtifactReference]
    sections: list[ReportSectionV3]
    markdown: str
    pending_warnings: list[str] = Field(default_factory=list)
    dependency_warnings: list[str] = Field(default_factory=list)
    status: ReportSnapshotStatus
    quality_evaluation_id: str | None = None
    provenance: ReportSnapshotProvenance
    created_at: datetime
    confirmed_at: datetime | None = None
    supersedes_id: str | None = None
    conclusion_status: ReportConclusionStatus | None = None
    reading_time_minutes: int | None = Field(default=None, ge=1)
    narrative_workflow_version: str | None = None
    reader_ready: bool = False
    output_language: OutputLanguage | None = None
    support_manifest: dict | None = None
    reader_contract_version: str | None = None
    publication_level: PublicationLevel | None = None
    gap_summary: GapSummary | None = None
    mechanism: MechanismExplainer | None = None
    mechanism_figures: list[MechanismFigure] = Field(default_factory=list)
    papers: PaperScoutResult | None = None

    @model_validator(mode="after")
    def _unique_references_and_sections(self) -> "ReportSnapshot":
        reference_types = [item.artifact_type for item in self.artifact_references]
        reference_ids = [item.artifact_id for item in self.artifact_references]
        if (
            len(reference_types) != len(set(reference_types))
            or len(reference_ids) != len(set(reference_ids))
        ):
            raise ValueError("artifact references must be unique by artifact_type")
        section_keys = [item.key for item in self.sections]
        if len(section_keys) != len(set(section_keys)):
            raise ValueError("report section keys must be unique")
        return self


class QualityDimension(str, Enum):
    QUESTION_COVERAGE = "research_question_coverage"
    CLAIM_EVIDENCE_SUPPORT = "claim_evidence_support"
    CROSS_SOURCE_SYNTHESIS = "cross_source_synthesis"
    UNCERTAINTY_CONTRADICTION_HANDLING = "uncertainty_contradiction_handling"
    EXPERIMENT_ACTIONABILITY = "experiment_actionability"
    SOURCE_QUALITY_PROVENANCE = "source_quality_provenance"


class QualityDimensionResult(BaseModel):
    dimension: QualityDimension
    score: float = Field(ge=0, le=100)
    reasons: list[str] = Field(default_factory=list)
    issue_codes: list[str] = Field(default_factory=list)


class QualityIssue(BaseModel):
    code: str
    message: str
    blocking: bool
    artifact_type: ArtifactType | None = None
    claim_id: str | None = None
    evidence_id: str | None = None
    section_key: CanonicalSectionKey | None = None
    regeneration_target: CanonicalSectionKey | None = None


class ReportQualityEvaluation(BaseModel):
    id: str
    snapshot_id: str
    task_id: str
    evaluator_version: str
    deterministic_gate_passed: bool
    dimensions: list[QualityDimensionResult]
    aggregate_score: float = Field(ge=0, le=100)
    blocking_issues: list[QualityIssue] = Field(default_factory=list)
    non_blocking_issues: list[QualityIssue] = Field(default_factory=list)
    evaluator_warnings: list[str] = Field(default_factory=list)
    created_at: datetime

    @model_validator(mode="after")
    def _exact_dimensions(self) -> "ReportQualityEvaluation":
        actual = [item.dimension for item in self.dimensions]
        if len(actual) != len(QualityDimension) or set(actual) != set(QualityDimension):
            raise ValueError("quality dimensions must contain each dimension exactly once")
        return self

    @property
    def is_blocked(self) -> bool:
        return bool(self.blocking_issues)

    @property
    def blocking_issue_codes(self) -> list[str]:
        return [issue.code for issue in self.blocking_issues]

    def score_for(self, dimension: QualityDimension) -> float:
        return next(item.score for item in self.dimensions if item.dimension is dimension)


class ReportFeedback(BaseModel):
    id: str
    task_id: str
    target_kind: Literal["artifact", "section", "report"]
    target_key: str
    base_version: int = Field(ge=1)
    feedback: str = Field(min_length=1, max_length=4000)
    feedback_category: FeedbackCategory | None = None
    idempotency_key: str = Field(min_length=8, max_length=200)
    authoring_source: AuthoringSource
    created_at: datetime
    applied_artifact_version: int | None = Field(default=None, ge=1)
    applied_snapshot_version: int | None = Field(default=None, ge=1)


class ArtifactSummary(BaseModel):
    artifact_type: ArtifactType
    artifact_id: str
    version: int = Field(ge=1)
    created_at: datetime
    available_versions: list[int] = Field(default_factory=list)
    provenance: "ArtifactProvenanceSummary | None" = None
    evidence_coverage: "EvidenceCoverageSummary" = Field(
        default_factory=lambda: EvidenceCoverageSummary()
    )
    blocker_count: int = Field(default=0, ge=0)
    current_snapshot_reference: ArtifactReference | None = None


class ArtifactProvenanceSummary(BaseModel):
    builder_name: str
    builder_version: str
    authoring_source: AuthoringSource
    source_fingerprint: str
    model_profile_id: str | None = None

    @classmethod
    def from_provenance(
        cls, provenance: ArtifactProvenance,
    ) -> "ArtifactProvenanceSummary":
        return cls(
            builder_name=provenance.builder_name,
            builder_version=provenance.builder_version,
            authoring_source=provenance.authoring_source,
            source_fingerprint=provenance.source_fingerprint,
            model_profile_id=provenance.model_profile_id,
        )


class EvidenceCoverageSummary(BaseModel):
    referenced_count: int = Field(default=0, ge=0)
    resolved_count: int = Field(default=0, ge=0)
    missing_count: int = Field(default=0, ge=0)


class ReportSnapshotSummary(BaseModel):
    id: str
    task_id: str
    version: int = Field(ge=1)
    status: ReportSnapshotStatus
    aggregate_score: float | None = Field(default=None, ge=0, le=100)
    created_at: datetime


class ReportQualitySummary(BaseModel):
    id: str
    snapshot_id: str
    evaluator_version: str
    aggregate_score: float = Field(ge=0, le=100)
    is_blocked: bool
    blocking_issue_codes: list[str] = Field(default_factory=list)


class RegenerationResult(BaseModel):
    artifact: ResearchArtifact
    snapshot: ReportSnapshotSummary
    evaluation: ReportQualitySummary
    feedback_id: str


class DiffValue(BaseModel):
    before: object | None = None
    after: object | None = None
    children: dict[str, "DiffValue"] = Field(default_factory=dict)


class ReportVersionDiffResponse(BaseModel):
    task_id: str
    from_version: int = Field(ge=1)
    to_version: int = Field(ge=1)
    diff: DiffValue


class ArtifactDifference(BaseModel):
    path: str
    change_type: Literal["added", "removed", "changed"]
    before: object | None = None
    after: object | None = None


class ArtifactVersionDiffResponse(BaseModel):
    task_id: str
    artifact_type: ArtifactType
    from_version: int = Field(ge=1)
    to_version: int = Field(ge=1)
    differences: list[ArtifactDifference] = Field(default_factory=list)


class RegenerateArtifactRequest(BaseModel):
    base_version: int = Field(ge=1)
    feedback: str = Field(min_length=1, max_length=4000)
    feedback_category: FeedbackCategory | None = None
    idempotency_key: str = Field(min_length=8, max_length=200)
    approved_regeneration_plan_id: str | None = None
    expected_plan_fingerprint: str | None = None


class RegenerateSectionRequest(RegenerateArtifactRequest):
    pass


class ConfirmReportRequest(BaseModel):
    snapshot_version: int | None = Field(default=None, ge=1)
