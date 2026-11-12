"""Deterministic critical validation for ResearchArtifacts and snapshots."""

from __future__ import annotations

from pathlib import PurePosixPath

from pydantic import BaseModel

from ..models.enums import ClaimLabel, EvidenceStrength, SourceType
from ..models.evidence import EvidenceItem
from ..models.experiment_design import ExperimentDesign, ExperimentReview
from ..models.report_v3 import CanonicalSectionKey, ReportSnapshot
from ..models.research_artifact import (
    ArtifactType,
    DecisionMemoPayload,
    EvidenceMapPayload,
    ExperimentPlanPayload,
    MethodAssessmentPayload,
    ResearchArtifact,
    ResearchLandscapePayload,
    evidence_belongs_to_repo,
    static_assessment_overclaim,
)
from .experiment_design import DesignSource, review_experiment_design, structured_source_conditions
from .report_context import source_fingerprint


_EXTERNAL_SOURCE_TYPES = frozenset({SourceType.PAPER, SourceType.WEB})
_DATASET_SUFFIXES = frozenset({".csv", ".tsv", ".jsonl", ".parquet", ".npy", ".npz"})


def _dataset_file(item: EvidenceItem) -> tuple[str, str] | None:
    if (item.source_type is not SourceType.REPO_FILE or item.strength is not EvidenceStrength.STRONG
            or not item.locator or not item.source_uri):
        return None
    path = PurePosixPath(item.locator.split("#", 1)[0])
    if path.is_absolute() or ".." in path.parts or path.suffix.lower() not in _DATASET_SUFFIXES:
        return None
    return item.source_uri.rstrip("/"), path.as_posix()


def artifact_experiment_review(design: ExperimentDesign | None, task_id: str,
                               evidence: list[EvidenceItem]) -> ExperimentReview:
    task_evidence = {item.id: item for item in evidence
                     if item.task_id == task_id and item.source_type is not SourceType.MODEL_INFERENCE}
    sources = {
        item.id: DesignSource(item.id, item.created_at.isoformat(), source_fingerprint(
            item.model_dump(mode="json", exclude={"used_by"})
        ).removeprefix("sha256:"), structured_source_conditions(item.quote_or_summary))
        for item in task_evidence.values()
    }
    scoped_files = {}
    if design is not None:
        for key in (design.candidate_scope, design.truth_scope):
            if key is not None and key in task_evidence and (dataset := _dataset_file(task_evidence[key])):
                scoped_files[key] = dataset
    # Two excerpts of the same repository path can come from different unpinned snapshots.
    if len(scoped_files) == 2 and len(set(scoped_files.values())) == 1:
        scoped_files.clear()
    return review_experiment_design(design, sources, scopes={key: sources[key] for key in scoped_files})


class ValidationIssue(BaseModel):
    code: str
    message: str
    blocking: bool = True
    artifact_type: ArtifactType | None = None
    field: str | None = None
    claim_id: str | None = None
    evidence_id: str | None = None
    section_key: CanonicalSectionKey | None = None
    regeneration_target: CanonicalSectionKey | None = None


def _safe_string_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def _valid_identifier(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value.strip())
        and value == value.strip()
    )


def _valid_reference_list(value: object) -> bool:
    return (
        isinstance(value, list)
        and all(_valid_identifier(item) for item in value)
        and len(value) == len(set(value))
    )


def _payload_evidence_ids(artifact: ResearchArtifact) -> list[str]:
    payload = artifact.payload
    result: list[str] = []
    if isinstance(payload, ResearchLandscapePayload):
        for entity in payload.entities:
            result.extend(_safe_string_list(entity.evidence_ids))
        for relationship in payload.relationships:
            result.extend(_safe_string_list(relationship.evidence_ids))
    elif isinstance(payload, EvidenceMapPayload):
        for link in payload.claim_evidence_links:
            result.extend(_safe_string_list(link.evidence_ids))
        for contradiction in payload.contradictions:
            result.extend(_safe_string_list(contradiction.left.evidence_ids))
            result.extend(_safe_string_list(contradiction.right.evidence_ids))
    elif isinstance(payload, MethodAssessmentPayload):
        for method in payload.methods:
            for comparison in method.comparison_evidence:
                result.extend(_safe_string_list(comparison.evidence_ids))
    elif isinstance(payload, ExperimentPlanPayload):
        for hypothesis in payload.hypotheses:
            result.extend(_safe_string_list(hypothesis.evidence_ids))
    elif isinstance(payload, DecisionMemoPayload):
        for recommendation in payload.recommendations:
            result.extend(_safe_string_list(recommendation.evidence_ids))
        for alternative in payload.alternatives:
            result.extend(_safe_string_list(alternative.evidence_ids))
        for trigger in payload.decision_triggers:
            result.extend(_safe_string_list(trigger.evidence_ids))
    return result


def collect_artifact_evidence_ids(artifact: ResearchArtifact) -> list[str]:
    """Collect every evidence reference carried by an artifact and its lineage."""
    return list(
        dict.fromkeys(
            [
                *_safe_string_list(artifact.evidence_ids),
                *_safe_string_list(artifact.provenance.input_evidence_ids),
                *_payload_evidence_ids(artifact),
                *(
                    item
                    for claim in artifact.claims
                    for item in _safe_string_list(claim.evidence_ids)
                ),
            ]
        )
    )


class ClaimEvidenceValidator:
    def validate(
        self,
        *,
        task_id: str,
        artifacts: dict[ArtifactType, ResearchArtifact],
        evidence_items: list[EvidenceItem],
        snapshot: ReportSnapshot | None = None,
    ) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        evidence_by_id = {item.id: item for item in evidence_items}
        claim_ids = {
            claim.id
            for artifact in artifacts.values()
            for claim in artifact.claims
        }

        for artifact_type in ArtifactType:
            if artifact_type not in artifacts:
                issues.append(
                    ValidationIssue(
                        code="REQUIRED_ARTIFACT_MISSING",
                        message=f"Required artifact is missing: {artifact_type.value}",
                        artifact_type=artifact_type,
                    )
                )

        for artifact_type, artifact in artifacts.items():
            referenced_ids = collect_artifact_evidence_ids(artifact)
            if isinstance(artifact.payload, EvidenceMapPayload):
                for link in artifact.payload.claim_evidence_links:
                    if link.claim_id not in claim_ids:
                        issues.append(
                            ValidationIssue(
                                code="CLAIM_REFERENCE_MISSING",
                                message=f"Referenced claim does not exist: {link.claim_id}",
                                artifact_type=artifact_type,
                                claim_id=link.claim_id,
                            )
                        )
                for gap in artifact.payload.coverage_gaps:
                    if gap.controls_decision is not True:
                        continue
                    affected_claim_ids = gap.affected_claim_ids
                    if (
                        not _valid_reference_list(affected_claim_ids)
                        or not affected_claim_ids
                    ):
                        issues.append(
                            ValidationIssue(
                                code="CLAIM_REFERENCE_MISSING",
                                message=(
                                    "Decision-controlling gap requires valid "
                                    "affected claim references"
                                ),
                                artifact_type=artifact_type,
                                field="coverage_gaps.affected_claim_ids",
                            )
                        )
                        continue
                    for affected_claim_id in affected_claim_ids:
                        if affected_claim_id in claim_ids:
                            continue
                        issues.append(
                            ValidationIssue(
                                code="CLAIM_REFERENCE_MISSING",
                                message=(
                                    "Decision-controlling gap references an "
                                    f"unknown claim: {affected_claim_id}"
                                ),
                                artifact_type=artifact_type,
                                claim_id=affected_claim_id,
                            )
                        )
            for claim in artifact.claims:
                if claim.label is not ClaimLabel.PENDING and not claim.evidence_ids:
                    issues.append(
                        ValidationIssue(
                            code="CLAIM_EVIDENCE_REQUIRED",
                            message="Non-pending claim requires evidence",
                            artifact_type=artifact_type,
                            claim_id=claim.id,
                        )
                    )
                linked = [evidence_by_id.get(item_id) for item_id in claim.evidence_ids]
                if claim.label is ClaimLabel.FACT and any(
                    item is not None and item.source_type is SourceType.MODEL_INFERENCE
                    for item in linked
                ):
                    issues.append(
                        ValidationIssue(
                            code="MODEL_INFERENCE_LABELED_FACT",
                            message="Model inference cannot support a fact label",
                            artifact_type=artifact_type,
                            claim_id=claim.id,
                        )
                    )
                normalized_claim = claim.claim.lower()
                if (
                    claim.label is ClaimLabel.FACT
                    and any(term in normalized_claim for term in ("reproduc", "reproduction", "复现"))
                    and not any(
                        item is not None
                        and item.task_id == task_id
                        and item.source_type is SourceType.RUN_LOG
                        for item in linked
                    )
                ):
                    present = [item for item in linked if item is not None]
                    third_party = bool(present) and all(
                        item.source_type in _EXTERNAL_SOURCE_TYPES for item in present
                    )
                    if third_party:
                        # 论文/网页自己报告的复现结果（如图注 "Reproduced"）是文献引用，
                        # 不是 MO 的复现事实。
                        pass
                    else:
                        issues.append(
                            ValidationIssue(
                                code="REPRODUCTION_RUN_LOG_REQUIRED",
                                message="A reproduction fact requires run-log evidence",
                                artifact_type=artifact_type,
                                claim_id=claim.id,
                            )
                        )
            for evidence_id in dict.fromkeys(referenced_ids):
                item = evidence_by_id.get(evidence_id)
                if item is None:
                    issues.append(
                        ValidationIssue(
                            code="EVIDENCE_REFERENCE_MISSING",
                            message=f"Referenced evidence does not exist: {evidence_id}",
                            artifact_type=artifact_type,
                            evidence_id=evidence_id,
                        )
                    )
                elif item.task_id != task_id:
                    issues.append(
                        ValidationIssue(
                            code="EVIDENCE_TASK_MISMATCH",
                            message="Referenced evidence belongs to another task",
                            artifact_type=artifact_type,
                            evidence_id=evidence_id,
                        )
                    )

            if artifact_type is ArtifactType.EXPERIMENT_PLAN:
                issues.extend(self._validate_experiment(artifact, evidence_items))
            elif artifact_type is ArtifactType.DECISION_MEMO:
                issues.extend(self._validate_decision(artifact))
            elif artifact_type is ArtifactType.METHOD_ASSESSMENT:
                issues.extend(self._validate_method_assessment(artifact, evidence_by_id))

        if snapshot is not None:
            issues.extend(self._validate_snapshot(task_id, artifacts, snapshot))
        return issues

    @staticmethod
    def _validate_method_assessment(
        artifact: ResearchArtifact,
        evidence_by_id: dict[str, EvidenceItem],
    ) -> list[ValidationIssue]:
        payload = artifact.payload
        if not isinstance(payload, MethodAssessmentPayload):
            return []
        new_output = any(method.repo_url for method in payload.methods) or any(
            item.claim_id
            for method in payload.methods
            for item in method.comparison_evidence
        )
        if not new_output:
            return []
        issues: list[ValidationIssue] = []
        local_claims = {claim.id: claim for claim in artifact.claims}
        seen_claim_ids: set[str] = set()
        seen_axes: set[tuple[str, str]] = set()
        present: dict[str, set[str]] = {}
        for method in payload.methods:
            if not method.repo_url:
                continue
            present.setdefault(method.repo_url, set())
            for item in method.comparison_evidence:
                axis = (method.repo_url, item.criterion)
                if axis in seen_axes:
                    issues.append(
                        ValidationIssue(
                            code="COMPARISON_AXIS_DUPLICATE",
                            message="The same repository and criterion are compared twice",
                            artifact_type=ArtifactType.METHOD_ASSESSMENT,
                            field="comparison_evidence",
                            claim_id=item.claim_id,
                        )
                    )
                seen_axes.add(axis)
                present[method.repo_url].add(item.criterion)
                if not item.claim_id or item.claim_id not in local_claims:
                    issues.append(
                        ValidationIssue(
                            code="COMPARISON_CLAIM_UNRESOLVED",
                            message="Comparison evidence does not point at an owner claim",
                            artifact_type=ArtifactType.METHOD_ASSESSMENT,
                            field="comparison_evidence.claim_id",
                            claim_id=item.claim_id,
                        )
                    )
                    continue
                if item.claim_id in seen_claim_ids:
                    issues.append(
                        ValidationIssue(
                            code="COMPARISON_CLAIM_UNRESOLVED",
                            message="Comparison claim id is reused",
                            artifact_type=ArtifactType.METHOD_ASSESSMENT,
                            field="comparison_evidence.claim_id",
                            claim_id=item.claim_id,
                        )
                    )
                seen_claim_ids.add(item.claim_id)
                claim = local_claims[item.claim_id]
                if list(claim.evidence_ids) != list(item.evidence_ids):
                    issues.append(
                        ValidationIssue(
                            code="COMPARISON_EVIDENCE_MISMATCH",
                            message="Comparison evidence does not match the owner claim",
                            artifact_type=ArtifactType.METHOD_ASSESSMENT,
                            field="comparison_evidence.evidence_ids",
                            claim_id=claim.id,
                        )
                    )
                linked = [evidence_by_id.get(evidence_id) for evidence_id in claim.evidence_ids]
                if any(
                    evidence is not None
                    and not evidence_belongs_to_repo(evidence.source_uri, method.repo_url)
                    for evidence in linked
                ):
                    issues.append(
                        ValidationIssue(
                            code="COMPARISON_EVIDENCE_REPO_MISMATCH",
                            message="Comparison evidence belongs to another repository",
                            artifact_type=ArtifactType.METHOD_ASSESSMENT,
                            claim_id=claim.id,
                        )
                    )
                if claim.label is ClaimLabel.INFERENCE and static_assessment_overclaim(claim.claim):
                    issues.append(
                        ValidationIssue(
                            code="STATIC_ASSESSMENT_OVERCLAIM",
                            message="A static comparison cannot be stated as accuracy or a winner",
                            artifact_type=ArtifactType.METHOD_ASSESSMENT,
                            claim_id=claim.id,
                        )
                    )
                if claim.label is ClaimLabel.INFERENCE and any(
                    evidence is not None and evidence.source_type is SourceType.RUN_LOG
                    for evidence in linked
                ):
                    issues.append(
                        ValidationIssue(
                            code="STATIC_COMPARISON_RUN_LOG",
                            message="A measured comparison cannot reuse the static assessment rule",
                            artifact_type=ArtifactType.METHOD_ASSESSMENT,
                            claim_id=claim.id,
                        )
                    )
        counts: dict[str, int] = {}
        for criteria in present.values():
            for criterion in criteria:
                counts[criterion] = counts.get(criterion, 0) + 1
        common = {criterion for criterion, count in counts.items() if count >= 2}
        for repo_url, criteria in present.items():
            if common - criteria:
                issues.append(
                    ValidationIssue(
                        code="COMPARISON_COVERAGE_MISSING",
                        message="An approved repository is missing a shared comparison axis",
                        artifact_type=ArtifactType.METHOD_ASSESSMENT,
                        field=repo_url,
                    )
                )
        return issues

    @staticmethod
    def _validate_experiment(artifact: ResearchArtifact, evidence: list[EvidenceItem]) -> list[ValidationIssue]:
        payload = artifact.payload
        if not isinstance(payload, ExperimentPlanPayload):
            return []
        issues: list[ValidationIssue] = []
        if payload.experiment_design is not None or payload.experiment_review is not None:
            review = artifact_experiment_review(payload.experiment_design, artifact.task_id, evidence)
            issues.extend(ValidationIssue(code=issue.code, message=issue.message, blocking=issue.severity == "block",
                                          artifact_type=ArtifactType.EXPERIMENT_PLAN,
                                          field=f"experiment_design.{issue.field}") for issue in review.issues)
        if not payload.falsification_criteria or any(
            not hypothesis.falsification_criteria for hypothesis in payload.hypotheses
        ):
            issues.append(
                ValidationIssue(
                    code="FALSIFICATION_CRITERIA_REQUIRED",
                    message="Experiment and every hypothesis require falsification criteria",
                    artifact_type=ArtifactType.EXPERIMENT_PLAN,
                    field="falsification_criteria",
                )
            )
        required = {
            "hypotheses": payload.hypotheses,
            "baselines": payload.baselines,
            "variables.independent": payload.variables.independent,
            "variables.dependent": payload.variables.dependent,
            "variables.controlled": payload.variables.controlled,
            "datasets": payload.datasets,
            "metrics": payload.metrics,
            "ablations": payload.ablations,
            "resource_requirements": payload.resource_requirements,
            "expected_outputs": payload.expected_outputs,
            "execution_risks": payload.execution_risks,
        }
        for field, value in required.items():
            if not value:
                issues.append(
                    ValidationIssue(
                        code="EXPERIMENT_FIELD_REQUIRED",
                        message=f"Required experiment field is empty: {field}",
                        artifact_type=ArtifactType.EXPERIMENT_PLAN,
                        field=field,
                    )
                )
        return issues

    @staticmethod
    def _validate_decision(artifact: ResearchArtifact) -> list[ValidationIssue]:
        payload = artifact.payload
        if not isinstance(payload, DecisionMemoPayload):
            return []
        required = {
            "decision_scope": payload.decision_scope,
            "recommendations": payload.recommendations,
            "alternatives": payload.alternatives,
            "decision_triggers": payload.decision_triggers,
            "limitations": payload.limitations,
            "required_next_checks": payload.required_next_checks,
            "confidence_statement": payload.confidence_statement,
        }
        issues = [
            ValidationIssue(
                code="DECISION_FIELD_REQUIRED",
                message=f"Required decision field is empty: {field}",
                artifact_type=ArtifactType.DECISION_MEMO,
                field=field,
            )
            for field, value in required.items()
            if not value
        ]
        recommendation_ids = [
            item.id for item in payload.recommendations
            if _valid_identifier(item.id)
        ]
        trigger_ids = [
            item.id for item in payload.decision_triggers
            if _valid_identifier(item.id)
        ]
        identifiers_valid = (
            len(recommendation_ids) == len(payload.recommendations)
            and len(recommendation_ids) == len(set(recommendation_ids))
            and len(trigger_ids) == len(payload.decision_triggers)
            and len(trigger_ids) == len(set(trigger_ids))
        )
        recommendation_by_id = (
            {item.id: item for item in payload.recommendations}
            if identifiers_valid
            else {}
        )
        trigger_by_id = (
            {item.id: item for item in payload.decision_triggers}
            if identifiers_valid
            else {}
        )
        references_valid = bool(
            identifiers_valid
            and all(
                _valid_reference_list(item.condition_trigger_ids)
                and bool(item.condition_trigger_ids)
                and set(item.condition_trigger_ids) <= trigger_by_id.keys()
                and all(
                    item.id
                    in _safe_string_list(
                        trigger_by_id[trigger_id].recommendation_ids
                    )
                    for trigger_id in item.condition_trigger_ids
                )
                and _valid_reference_list(item.evidence_ids)
                and bool(item.evidence_ids)
                for item in payload.recommendations
            )
            and all(
                _valid_reference_list(item.recommendation_ids)
                and bool(item.recommendation_ids)
                and set(item.recommendation_ids)
                <= recommendation_by_id.keys()
                and all(
                    item.id
                    in _safe_string_list(
                        recommendation_by_id[
                            recommendation_id
                        ].condition_trigger_ids
                    )
                    for recommendation_id in item.recommendation_ids
                )
                and _valid_reference_list(item.evidence_ids)
                and bool(item.evidence_ids)
                and isinstance(item.condition, str)
                and bool(item.condition.strip())
                and isinstance(item.action, str)
                and bool(item.action.strip())
                for item in payload.decision_triggers
            )
        )
        if not identifiers_valid or not references_valid:
            issues.append(
                ValidationIssue(
                    code="DECISION_FIELD_REQUIRED",
                    message=(
                        "Decision IDs, trigger text, and reference lists must "
                        "be non-empty, unique, and internally resolvable"
                    ),
                    artifact_type=ArtifactType.DECISION_MEMO,
                    field="decision_references",
                )
            )
        return issues

    @staticmethod
    def _validate_snapshot(
        task_id: str,
        artifacts: dict[ArtifactType, ResearchArtifact],
        snapshot: ReportSnapshot,
    ) -> list[ValidationIssue]:
        references = {item.artifact_type: item for item in snapshot.artifact_references}
        issues: list[ValidationIssue] = []
        if snapshot.task_id != task_id:
            issues.append(
                ValidationIssue(
                    code="SNAPSHOT_ARTIFACT_REFERENCE_INVALID",
                    message="Snapshot belongs to another task",
                )
            )
        for artifact_type, artifact in artifacts.items():
            reference = references.get(artifact_type)
            if (
                reference is None
                or reference.artifact_id != artifact.id
                or reference.version != artifact.version
            ):
                issues.append(
                    ValidationIssue(
                        code="SNAPSHOT_ARTIFACT_REFERENCE_INVALID",
                        message=f"Snapshot reference is missing or stale: {artifact_type.value}",
                        artifact_type=artifact_type,
                    )
                )
        for artifact_type in references.keys() - artifacts.keys():
            issues.append(
                ValidationIssue(
                    code="SNAPSHOT_ARTIFACT_REFERENCE_INVALID",
                    message=f"Snapshot references an unavailable artifact: {artifact_type.value}",
                    artifact_type=artifact_type,
                )
            )
        return issues
