"""Six-dimensional deterministic Report V3 quality gate (PRD F-020)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from ..models.enums import EvidenceStrength
from ..models.evidence import EvidenceItem
from ..models.report_v3 import (
    QualityDimension,
    QualityDimensionResult,
    QualityIssue,
    ReportQualityEvaluation,
    ReportSnapshot,
)
from ..models.research_artifact import (
    ArtifactType,
    DecisionMemoPayload,
    EvidenceMapPayload,
    ExperimentPlanPayload,
    ResearchArtifact,
    ResearchBriefPayload,
    ResearchLandscapePayload,
)
from .artifact_validation import ClaimEvidenceValidator, ValidationIssue


class QualityGateBlocked(RuntimeError):
    def __init__(self, evaluation: ReportQualityEvaluation) -> None:
        super().__init__("report quality gate is blocked")
        self.evaluation = evaluation


def _quality_issue(issue: ValidationIssue) -> QualityIssue:
    return QualityIssue(
        code=issue.code,
        message=issue.message,
        blocking=issue.blocking,
        artifact_type=issue.artifact_type,
        claim_id=issue.claim_id,
        evidence_id=issue.evidence_id,
    )


class ReportQualityGate:
    def __init__(self, evaluator_version: str) -> None:
        self.evaluator_version = evaluator_version
        self.validator = ClaimEvidenceValidator()

    def evaluate(
        self,
        *,
        task_id: str,
        snapshot_id: str,
        artifacts: dict[ArtifactType, ResearchArtifact],
        evidence_items: list[EvidenceItem],
        snapshot: ReportSnapshot | None = None,
    ) -> ReportQualityEvaluation:
        validation_issues = self.validator.validate(
            task_id=task_id,
            artifacts=artifacts,
            evidence_items=evidence_items,
            snapshot=snapshot,
        )
        blocking = [_quality_issue(issue) for issue in validation_issues if issue.blocking]
        non_blocking = [_quality_issue(issue) for issue in validation_issues if not issue.blocking]
        non_blocking.extend(
            QualityIssue(
                code="MODEL_ENHANCEMENT_FAILED",
                message="Model enhancement failed; deterministic artifact retained",
                blocking=False,
                artifact_type=artifact_type,
            )
            for artifact_type, artifact in artifacts.items()
            if any(
                warning.startswith("model enhancement failed:")
                for warning in artifact.provenance.warnings
            )
        )
        dimensions = [
            self._question_coverage(artifacts),
            self._claim_evidence_support(artifacts, evidence_items, validation_issues),
            self._cross_source_synthesis(artifacts, evidence_items),
            self._uncertainty_handling(artifacts),
            self._actionability(artifacts),
            self._source_quality(artifacts, evidence_items),
        ]
        aggregate = sum(item.score for item in dimensions) / len(dimensions)
        return ReportQualityEvaluation(
            id=uuid.uuid4().hex,
            snapshot_id=snapshot_id,
            task_id=task_id,
            evaluator_version=self.evaluator_version,
            deterministic_gate_passed=not blocking,
            dimensions=dimensions,
            aggregate_score=round(aggregate, 2),
            blocking_issues=blocking,
            non_blocking_issues=non_blocking,
            created_at=datetime.now(timezone.utc),
        )

    @staticmethod
    def ensure_confirmable(evaluation: ReportQualityEvaluation) -> None:
        if evaluation.is_blocked:
            raise QualityGateBlocked(evaluation)

    @staticmethod
    def _question_coverage(artifacts) -> QualityDimensionResult:
        artifact = artifacts.get(ArtifactType.RESEARCH_BRIEF)
        payload = artifact.payload if artifact else None
        fields = (
            [payload.research_question, payload.objectives, payload.scope, payload.success_criteria]
            if isinstance(payload, ResearchBriefPayload) else []
        )
        score = 25.0 * sum(bool(value) for value in fields)
        return QualityDimensionResult(
            dimension=QualityDimension.QUESTION_COVERAGE,
            score=score,
            reasons=[f"{sum(bool(value) for value in fields)}/4 framing fields are populated"],
            issue_codes=[] if score == 100 else ["QUESTION_COVERAGE_INCOMPLETE"],
        )

    @staticmethod
    def _claim_evidence_support(artifacts, evidence_items, issues) -> QualityDimensionResult:
        claims = [claim for artifact in artifacts.values() for claim in artifact.claims]
        links = 0
        for artifact in artifacts.values():
            payload = artifact.payload
            if isinstance(payload, EvidenceMapPayload):
                links += len(payload.claim_evidence_links)
        invalid_codes = {
            "CLAIM_EVIDENCE_REQUIRED", "EVIDENCE_REFERENCE_MISSING",
            "EVIDENCE_TASK_MISMATCH", "MODEL_INFERENCE_LABELED_FACT",
            "CLAIM_REFERENCE_MISSING",
        }
        invalid = len(
            {
                (issue.code, issue.claim_id, issue.evidence_id)
                for issue in issues
                if issue.code in invalid_codes
            }
        )
        total = len(claims) + links
        score = 100.0 if total == 0 and invalid == 0 else max(0.0, 100.0 * (total - invalid) / max(total, 1))
        return QualityDimensionResult(
            dimension=QualityDimension.CLAIM_EVIDENCE_SUPPORT,
            score=round(score, 2),
            reasons=[f"{total} claim/evidence associations checked; {invalid} invalid"],
            issue_codes=sorted({issue.code for issue in issues if issue.code in invalid_codes}),
        )

    @staticmethod
    def _cross_source_synthesis(artifacts, evidence_items) -> QualityDimensionResult:
        source_types = {item.source_type for item in evidence_items}
        landscape = artifacts.get(ArtifactType.RESEARCH_LANDSCAPE)
        payload = landscape.payload if landscape else None
        relationships = len(payload.relationships) if isinstance(payload, ResearchLandscapePayload) else 0
        score = min(75.0, len(source_types) * 25.0) + (25.0 if relationships else 0.0)
        return QualityDimensionResult(
            dimension=QualityDimension.CROSS_SOURCE_SYNTHESIS,
            score=score,
            reasons=[f"{len(source_types)} source types and {relationships} landscape relationships"],
            issue_codes=[] if len(source_types) >= 2 else ["CROSS_SOURCE_SYNTHESIS_LIMITED"],
        )

    @staticmethod
    def _uncertainty_handling(artifacts) -> QualityDimensionResult:
        evidence_map = artifacts.get(ArtifactType.EVIDENCE_MAP)
        decision = artifacts.get(ArtifactType.DECISION_MEMO)
        map_payload = evidence_map.payload if evidence_map else None
        decision_payload = decision.payload if decision else None
        signals = 0
        if isinstance(map_payload, EvidenceMapPayload):
            signals += bool(map_payload.contradictions)
            signals += bool(map_payload.coverage_gaps)
            signals += bool(map_payload.unresolved_questions)
        if isinstance(decision_payload, DecisionMemoPayload):
            signals += bool(decision_payload.limitations)
        score = min(100.0, signals * 25.0)
        return QualityDimensionResult(
            dimension=QualityDimension.UNCERTAINTY_CONTRADICTION_HANDLING,
            score=score,
            reasons=[f"{signals}/4 uncertainty signals are explicit"],
            issue_codes=[] if signals >= 2 else ["UNCERTAINTY_HANDLING_LIMITED"],
        )

    @staticmethod
    def _actionability(artifacts) -> QualityDimensionResult:
        experiment = artifacts.get(ArtifactType.EXPERIMENT_PLAN)
        decision = artifacts.get(ArtifactType.DECISION_MEMO)
        exp = experiment.payload if experiment else None
        memo = decision.payload if decision else None
        fields = []
        if isinstance(exp, ExperimentPlanPayload):
            fields.extend([exp.hypotheses, exp.baselines, exp.datasets, exp.metrics, exp.falsification_criteria, exp.expected_outputs])
        if isinstance(memo, DecisionMemoPayload):
            fields.extend([memo.recommendations, memo.decision_triggers, memo.required_next_checks])
        score = 100.0 * sum(bool(value) for value in fields) / max(len(fields), 1)
        return QualityDimensionResult(
            dimension=QualityDimension.EXPERIMENT_ACTIONABILITY,
            score=round(score, 2),
            reasons=[f"{sum(bool(value) for value in fields)}/{len(fields)} action fields are populated"],
            issue_codes=[] if score == 100 else ["ACTIONABILITY_INCOMPLETE"],
        )

    @staticmethod
    def _source_quality(artifacts, evidence_items) -> QualityDimensionResult:
        weights = {
            EvidenceStrength.STRONG: 100.0,
            EvidenceStrength.MEDIUM: 70.0,
            EvidenceStrength.WEAK: 35.0,
            EvidenceStrength.MISSING: 0.0,
        }
        evidence_score = (
            sum(weights[item.strength] for item in evidence_items) / len(evidence_items)
            if evidence_items else 0.0
        )
        provenance_score = (
            100.0 * sum(bool(item.provenance.source_fingerprint) for item in artifacts.values()) / len(artifacts)
            if artifacts else 0.0
        )
        score = (evidence_score + provenance_score) / 2
        return QualityDimensionResult(
            dimension=QualityDimension.SOURCE_QUALITY_PROVENANCE,
            score=round(score, 2),
            reasons=[f"Evidence quality {evidence_score:.1f}; provenance coverage {provenance_score:.1f}"],
            issue_codes=[] if score >= 70 else ["SOURCE_QUALITY_LIMITED"],
        )
