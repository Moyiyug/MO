from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from mo_api.models.enums import ClaimLabel
from mo_api.models.evidence import ReportClaim
from mo_api.models.report_v3 import (
    CANONICAL_SECTION_KEYS,
    ArtifactReference,
    ArtifactSummary,
    ConfirmReportRequest,
    DiffValue,
    QualityDimension,
    QualityDimensionResult,
    QualityIssue,
    RegenerateArtifactRequest,
    RegenerateSectionRequest,
    ReportFeedback,
    ReportQualityEvaluation,
    ReportSectionV3,
    ReportSnapshot,
    ReportSnapshotProvenance,
    ReportSnapshotSummary,
    ReportSnapshotStatus,
    ReportVersionDiffResponse,
)
from mo_api.models.research_artifact import (
    AlternativeOption,
    ArtifactProvenance,
    ArtifactType,
    AuthoringSource,
    ClaimEvidenceLink,
    ComparisonEvidence,
    Contradiction,
    CoverageGap,
    DecisionTrigger,
    EvidenceSide,
    ExperimentHypothesis,
    ExperimentVariables,
    LandscapeEntity,
    LandscapeEntityType,
    LandscapeRelationship,
    MethodAssessment,
    MethodFamily,
    Recommendation,
    ResearchArtifact,
    ResearchBriefPayload,
    ResearchLandscapePayload,
    EvidenceMapPayload,
    MethodAssessmentPayload,
    ExperimentPlanPayload,
    DecisionMemoPayload,
    SourceCoverage,
    SourceStrengthSummary,
)
from mo_api.models.research_generation import (
    GenerationOperationStatus,
    ResearchGenerationOperation,
)


NOW = datetime.now(timezone.utc)


def _provenance() -> ArtifactProvenance:
    return ArtifactProvenance(
        builder_name="research-brief-builder",
        builder_version="1.0",
        authoring_source=AuthoringSource.DETERMINISTIC_BUILDER,
        plan_version=2,
        input_artifact_versions={ArtifactType.RESEARCH_BRIEF: 1},
        input_evidence_ids=["e1"],
        source_fingerprint="sha256:abc",
        generation_reason="workflow",
    )


def _payloads() -> dict[ArtifactType, object]:
    return {
        ArtifactType.RESEARCH_BRIEF: ResearchBriefPayload(
            research_question="Which method is reproducible?",
            objectives=["compare methods"],
            scope=["public repositories"],
            assumptions=[],
            constraints=["no GPU"],
            inclusion_criteria=["documented setup"],
            exclusion_criteria=["private datasets"],
            success_criteria=["evidence-backed decision"],
            unknowns=["runtime cost"],
        ),
        ArtifactType.RESEARCH_LANDSCAPE: ResearchLandscapePayload(
            method_families=[MethodFamily(id="mf1", name="retrieval", description="retrieve")],
            entities=[LandscapeEntity(id="repo1", entity_type=LandscapeEntityType.REPOSITORY, name="Repo")],
            relationships=[LandscapeRelationship(source_id="repo1", target_id="mf1", relationship="implements")],
            field_gaps=["few benchmarks"],
            source_coverage=SourceCoverage(repository_count=1, paper_count=0, web_count=0, approach_count=1),
        ),
        ArtifactType.EVIDENCE_MAP: EvidenceMapPayload(
            claim_evidence_links=[ClaimEvidenceLink(claim_id="c1", evidence_ids=["e1"])],
            contradictions=[Contradiction(topic="speed", left=EvidenceSide(summary="fast", evidence_ids=["e1"]), right=EvidenceSide(summary="slow", evidence_ids=["e2"]))],
            coverage_gaps=[CoverageGap(topic="cost", reason="not reported", required_evidence=["runtime log"])],
            source_strength_summary=SourceStrengthSummary(strong=1, medium=1, weak=0, notes=[]),
            unresolved_questions=["cost"],
        ),
        ArtifactType.METHOD_ASSESSMENT: MethodAssessmentPayload(
            methods=[MethodAssessment(
                method_id="m1", name="Method A", conceptual_contribution="idea",
                empirical_support="benchmark", implementation_maturity="prototype",
                reproducibility="partial", transferability="unknown", limitations=["cost"],
                comparison_evidence=[ComparisonEvidence(criterion="quality", assessment="better", evidence_ids=["e1"])],
            )]
        ),
        ArtifactType.EXPERIMENT_PLAN: ExperimentPlanPayload(
            hypotheses=[ExperimentHypothesis(id="h1", statement="A beats B", rationale="prior result", evidence_ids=["e1"], falsification_criteria=["A <= B"])],
            baselines=["B"],
            variables=ExperimentVariables(independent=["method"], dependent=["score"], controlled=["dataset"]),
            datasets=["D"], metrics=["score"], ablations=["without retrieval"],
            resource_requirements=["1 GPU"], falsification_criteria=["no improvement"],
            expected_outputs=["metrics.json"], execution_risks=["OOM"],
        ),
        ArtifactType.DECISION_MEMO: DecisionMemoPayload(
            decision_scope="choose method",
            recommendations=[Recommendation(scenario="default", recommendation="Use A", rationale="supported", evidence_ids=["e1"])],
            alternatives=[AlternativeOption(name="B", tradeoffs=["slower"], evidence_ids=["e2"])],
            decision_triggers=[DecisionTrigger(condition="cost too high", action="switch to B")],
            limitations=["small benchmark"], required_next_checks=["cost test"],
            confidence_statement="medium confidence",
        ),
    }


@pytest.mark.parametrize("artifact_type", list(ArtifactType))
def test_each_artifact_payload_validates_and_dumps_json(artifact_type: ArtifactType):
    artifact = ResearchArtifact(
        id=f"a-{artifact_type.value}", task_id="t1", artifact_type=artifact_type,
        version=1, payload=_payloads()[artifact_type], provenance=_provenance(), created_at=NOW,
    )
    assert artifact.model_dump(mode="json")["artifact_type"] == artifact_type.value


def test_experiment_plan_accepts_design_and_validator_derives_conflicts():
    from mo_api.services.artifact_validation import ClaimEvidenceValidator

    payload = _payloads()[ArtifactType.EXPERIMENT_PLAN].model_dump()
    payload["experiment_design"] = {"objective": "容量反例", "total_samples": 1797, "held_out_samples": 200,
                                    "disjoint_query_base": True, "planned_base_sizes": [1800]}
    artifact = ResearchArtifact(id="design-plan", task_id="t1", artifact_type=ArtifactType.EXPERIMENT_PLAN,
                                version=1, payload=payload, provenance=_provenance(), created_at=NOW)
    assert artifact.payload.experiment_design.total_samples == 1797
    issues = ClaimEvidenceValidator().validate(task_id="t1", artifacts={artifact.artifact_type: artifact},
                                               evidence_items=[])
    assert any(issue.code == "SAMPLE_CAPACITY_EXCEEDED" and issue.blocking for issue in issues)


def test_artifact_and_provenance_deduplicate_evidence_ids():
    provenance_data = _provenance().model_dump()
    provenance_data["input_evidence_ids"] = ["e1", "e1", "e2"]
    provenance = ArtifactProvenance.model_validate(provenance_data)
    artifact = ResearchArtifact(
        id="a1", task_id="t1", artifact_type=ArtifactType.RESEARCH_BRIEF,
        version=1, payload=_payloads()[ArtifactType.RESEARCH_BRIEF],
        evidence_ids=["e1", "e1", "e2"], provenance=provenance, created_at=NOW,
    )
    dumped = artifact.model_dump(mode="json")
    assert dumped["evidence_ids"] == ["e1", "e2"]
    assert dumped["provenance"]["input_evidence_ids"] == ["e1", "e2"]


def test_recommendation_always_requires_user_review():
    with pytest.raises(ValidationError):
        Recommendation(
            scenario="default",
            recommendation="Use A",
            rationale="supported",
            evidence_ids=["e1"],
            requires_user_review=False,
        )


@pytest.mark.parametrize("artifact_type", list(ArtifactType))
def test_artifact_rejects_payload_for_another_type(artifact_type: ArtifactType):
    wrong = next(payload for key, payload in _payloads().items() if key is not artifact_type)
    with pytest.raises(ValidationError, match="payload does not match artifact_type"):
        ResearchArtifact(id="a1", task_id="t1", artifact_type=artifact_type, version=1, payload=wrong, provenance=_provenance(), created_at=NOW)


def _quality(dimensions: list[QualityDimensionResult]) -> ReportQualityEvaluation:
    return ReportQualityEvaluation(
        id="q1", snapshot_id="s1", task_id="t1", evaluator_version="deterministic-v1",
        deterministic_gate_passed=False, dimensions=dimensions, aggregate_score=90,
        blocking_issues=[QualityIssue(code="EVIDENCE_REFERENCE_MISSING", message="missing", blocking=True)],
        created_at=NOW,
    )


def _all_dimensions() -> list[QualityDimensionResult]:
    return [QualityDimensionResult(dimension=d, score=80, reasons=["ok"]) for d in QualityDimension]


def test_quality_requires_all_six_dimensions_and_valid_scores():
    with pytest.raises(ValidationError, match="quality dimensions"):
        _quality([])
    with pytest.raises(ValidationError):
        QualityDimensionResult(dimension=QualityDimension.QUESTION_COVERAGE, score=101)
    with pytest.raises(ValidationError):
        QualityDimensionResult(dimension=QualityDimension.QUESTION_COVERAGE, score=-1)


def test_quality_rejects_duplicate_dimensions_and_exposes_helpers():
    duplicate = _all_dimensions()
    duplicate[-1] = duplicate[0]
    with pytest.raises(ValidationError, match="quality dimensions"):
        _quality(duplicate)
    result = _quality(_all_dimensions())
    assert result.is_blocked
    assert result.blocking_issue_codes == ["EVIDENCE_REFERENCE_MISSING"]
    assert result.score_for(QualityDimension.SOURCE_QUALITY_PROVENANCE) == 80


def test_snapshot_feedback_and_operation_envelopes_are_typed():
    section = ReportSectionV3(key=CANONICAL_SECTION_KEYS[0], title="Conclusion", markdown="text", primary_artifact_type=ArtifactType.DECISION_MEMO)
    snapshot = ReportSnapshot(
        id="s1", task_id="t1", version=1, report_template="method_selection",
        artifact_references=[ArtifactReference(artifact_type=ArtifactType.DECISION_MEMO, artifact_id="a1", version=1)],
        sections=[section], markdown="# Report", status=ReportSnapshotStatus.DRAFT,
        provenance=ReportSnapshotProvenance(renderer_name="v3", renderer_version="1", source_fingerprint="sha256:x"), created_at=NOW,
    )
    feedback = ReportFeedback(id="f1", task_id="t1", target_kind="artifact", target_key="decision_memo", base_version=1, feedback="improve", idempotency_key="feedback-1", authoring_source=AuthoringSource.USER_REVISION, created_at=NOW)
    operation = ResearchGenerationOperation(operation_key="operation-1", task_id="t1", owner="worker-1", target_kind="artifact", target_key="decision_memo", base_version=1, input_fingerprint="sha256:x", status=GenerationOperationStatus.RUNNING, started_at=NOW)
    assert snapshot.model_dump(mode="json")["sections"][0]["key"] == "conclusion"
    assert feedback.base_version == operation.base_version == 1


def test_snapshot_rejects_duplicate_artifact_reference_identity():
    references = [
        ArtifactReference(artifact_type=ArtifactType.RESEARCH_BRIEF, artifact_id="a1", version=1),
        ArtifactReference(artifact_type=ArtifactType.EVIDENCE_MAP, artifact_id="a1", version=1),
    ]
    with pytest.raises(ValidationError, match="artifact references must be unique"):
        ReportSnapshot(
            id="s1", task_id="t1", version=1, report_template="method_selection",
            artifact_references=references, sections=[], markdown="", status=ReportSnapshotStatus.DRAFT,
            provenance=ReportSnapshotProvenance(renderer_name="v3", renderer_version="1", source_fingerprint="sha256:x"), created_at=NOW,
        )


def test_summary_and_recursive_diff_envelopes_dump_json():
    artifact = ArtifactSummary(artifact_type=ArtifactType.RESEARCH_BRIEF, artifact_id="a1", version=1, created_at=NOW)
    snapshot = ReportSnapshotSummary(id="s1", task_id="t1", version=2, status=ReportSnapshotStatus.BLOCKED, aggregate_score=72.5, created_at=NOW)
    response = ReportVersionDiffResponse(
        task_id="t1", from_version=1, to_version=2,
        diff=DiffValue(children={"markdown": DiffValue(before="old", after="new")}),
    )
    assert artifact.model_dump(mode="json")["created_at"].endswith("Z")
    assert snapshot.model_dump(mode="json")["status"] == "blocked"
    assert response.model_dump(mode="json")["diff"]["children"]["markdown"]["after"] == "new"


def test_generation_operation_sanitizes_error_summary():
    operation = ResearchGenerationOperation(
        operation_key="operation-1", task_id="t1", owner="worker-1",
        target_kind="report", target_key="full", input_fingerprint="sha256:x",
        status=GenerationOperationStatus.NEEDS_REVIEW, started_at=NOW,
        error_summary="Traceback (most recent call last):\n  C:\\secret\\worker.py\napi_key=top-secret",
    )
    assert operation.error_summary == "Generation failed; details were sanitized"


@pytest.mark.parametrize(
    "error_summary",
    [
        "failed at C:\\Users\\Admin\\project\\worker.py",
        "failed at /home/service/project/worker.py",
        "request failed api_key=top-secret",
        "request failed Authorization: Bearer top-secret",
    ],
)
def test_generation_operation_redacts_sensitive_error_fragments(error_summary: str):
    operation = ResearchGenerationOperation(
        operation_key="operation-1", task_id="t1", owner="worker-1",
        target_kind="report", target_key="full", input_fingerprint="sha256:x",
        status=GenerationOperationStatus.NEEDS_REVIEW, started_at=NOW,
        error_summary=error_summary,
    )
    lowered = operation.error_summary.lower()
    assert "top-secret" not in lowered
    assert "users\\admin" not in lowered
    assert "/home/service" not in lowered


@pytest.mark.parametrize("request_type", [RegenerateArtifactRequest, RegenerateSectionRequest])
def test_regeneration_requests_enforce_bounds(request_type):
    kwargs = {"base_version": 1, "feedback": "x", "idempotency_key": "12345678"}
    request = request_type(**kwargs)
    assert request.base_version == 1
    with pytest.raises(ValidationError):
        request_type(**{**kwargs, "feedback": ""})
    with pytest.raises(ValidationError):
        request_type(**{**kwargs, "idempotency_key": "short"})
    with pytest.raises(ValidationError):
        request_type(**{**kwargs, "base_version": 0})
    with pytest.raises(ValidationError):
        request_type(**{**kwargs, "feedback": "x" * 4001})
    with pytest.raises(ValidationError):
        request_type(**{**kwargs, "idempotency_key": "x" * 201})


def test_confirm_request_and_claim_evidence_constraint_remain_compatible():
    assert ConfirmReportRequest(snapshot_version=1).snapshot_version == 1
    with pytest.raises(ValidationError, match="non-pending claim"):
        ReportClaim(id="c1", claim="unsupported", label=ClaimLabel.FACT)
