from __future__ import annotations

from datetime import datetime, timezone

from mo_api.models.enums import ClaimLabel, EvidenceStrength, OutputLanguage, SourceType, TaskStatus
from mo_api.models.evidence import EvidenceItem, ReportClaim
from mo_api.models.repo import RepoCard
from mo_api.models.report_v3 import ArtifactReference, ReportSnapshot, ReportSnapshotProvenance, ReportSnapshotStatus
from mo_api.models.research_artifact import ArtifactType, CoverageGap
from mo_api.models.task import TaskPermissions, TaskResponse
from mo_api.services.artifact_builders import ArtifactBuildRequest, ArtifactBuilderRegistry
from mo_api.services.artifact_validation import ClaimEvidenceValidator
from mo_api.services.report_context import ReportContext


NOW = datetime.now(timezone.utc)


def _context() -> ReportContext:
    evidence = [
        EvidenceItem(id="e1", task_id="t1", source_type=SourceType.REPO_FILE, source_uri="repo", quote_or_summary="docs", strength=EvidenceStrength.STRONG, created_at=NOW),
        EvidenceItem(id="run1", task_id="t1", source_type=SourceType.RUN_LOG, source_uri="run", quote_or_summary="passed", strength=EvidenceStrength.STRONG, created_at=NOW),
    ]
    cards = [
        RepoCard(id="r1", task_id="t1", repo_url="repo:a", repo_name="A", summary="A", project_type="library", evidence_ids=["e1"]),
        RepoCard(id="r2", task_id="t1", repo_url="repo:b", repo_name="B", summary="B", project_type="library", evidence_ids=["e1"]),
    ]
    return ReportContext(
        task=TaskResponse(task_id="t1", goal="Choose a reproducible method", status=TaskStatus.REPORT_DRAFT, repo_urls=[], paper_urls=[], output_language=OutputLanguage.EN, template="method_selection", permissions=TaskPermissions(), created_at=NOW, updated_at=NOW),
        repo_cards=cards, evidence_items=evidence,
    )


def _artifacts():
    candidates = ArtifactBuilderRegistry.deterministic().build_all(
        ArtifactBuildRequest(context=_context(), generation_reason="test")
    )
    return {kind: item.to_artifact(version=1, supersedes_id=None) for kind, item in candidates.items()}


def _codes(artifacts, evidence=None, snapshot=None):
    issues = ClaimEvidenceValidator().validate(
        task_id="t1", artifacts=artifacts,
        evidence_items=evidence if evidence is not None else _context().evidence_items,
        snapshot=snapshot,
    )
    return {issue.code for issue in issues if issue.blocking}


def test_missing_required_artifact_is_blocking():
    artifacts = _artifacts()
    del artifacts[ArtifactType.RESEARCH_BRIEF]
    assert "REQUIRED_ARTIFACT_MISSING" in _codes(artifacts)


def test_missing_evidence_reference_and_task_mismatch_are_blocking():
    artifacts = _artifacts()
    brief = artifacts[ArtifactType.RESEARCH_BRIEF]
    brief.claims = [ReportClaim(id="c1", claim="supported", label=ClaimLabel.FACT, evidence_ids=["missing"])]
    assert "EVIDENCE_REFERENCE_MISSING" in _codes(artifacts)

    wrong_task = EvidenceItem(id="e1", task_id="other", source_type=SourceType.REPO_FILE, source_uri="repo", quote_or_summary="docs", created_at=NOW)
    brief.claims = [ReportClaim(id="c2", claim="supported", label=ClaimLabel.FACT, evidence_ids=["e1"])]
    assert "EVIDENCE_TASK_MISMATCH" in _codes(artifacts, [wrong_task, _context().evidence_items[1]])


def test_decision_controlling_gap_rejects_unknown_affected_claim() -> None:
    artifacts = _artifacts()
    evidence_map = artifacts[ArtifactType.EVIDENCE_MAP].payload
    evidence_map.coverage_gaps.append(
        CoverageGap(
            topic="runtime cost",
            reason="No benchmark exists.",
            required_evidence=["run log"],
            controls_decision=True,
            affected_claim_ids=["missing-claim"],
        )
    )

    assert "CLAIM_REFERENCE_MISSING" in _codes(artifacts)


def test_decision_controlling_gap_accepts_current_task_non_conclusion_claim() -> None:
    artifacts = _artifacts()
    evidence_map = artifacts[ArtifactType.EVIDENCE_MAP].payload
    evidence_map.coverage_gaps.append(
        CoverageGap(
            topic="runtime cost",
            reason="The current-task run still has an unresolved constraint.",
            required_evidence=["additional run log"],
            controls_decision=True,
            affected_claim_ids=["source-run1"],
        )
    )

    assert "CLAIM_REFERENCE_MISSING" not in _codes(artifacts)


def test_model_copy_decision_controlling_gap_requires_affected_claims() -> None:
    artifacts = _artifacts()
    evidence_map = artifacts[ArtifactType.EVIDENCE_MAP].payload
    valid_gap = CoverageGap(
        topic="runtime cost",
        reason="No benchmark exists.",
        required_evidence=["run log"],
        controls_decision=True,
        affected_claim_ids=["source-e1"],
    )
    evidence_map.coverage_gaps.append(
        valid_gap.model_copy(update={"affected_claim_ids": []})
    )

    assert "CLAIM_REFERENCE_MISSING" in _codes(artifacts)


def test_model_copy_invalid_decision_ids_and_references_are_blocking() -> None:
    artifacts = _artifacts()
    decision = artifacts[ArtifactType.DECISION_MEMO].payload
    recommendation = decision.recommendations[0]
    trigger = decision.decision_triggers[0]
    decision.recommendations = [
        recommendation.model_copy(
            update={
                "id": " ",
                "condition_trigger_ids": ["trigger-a", "trigger-a", None],
            }
        )
    ]
    decision.decision_triggers = [
        trigger.model_copy(
            update={
                "id": "trigger-a",
                "condition": None,
                "recommendation_ids": [" ", " ", None],
            }
        )
    ]

    assert "DECISION_FIELD_REQUIRED" in _codes(artifacts)


def test_decision_trigger_evidence_references_are_validated() -> None:
    artifacts = _artifacts()
    decision = artifacts[ArtifactType.DECISION_MEMO].payload
    decision.decision_triggers[0].evidence_ids = ["missing-trigger-evidence"]

    assert "EVIDENCE_REFERENCE_MISSING" in _codes(artifacts)


def test_decision_references_must_be_reciprocal() -> None:
    artifacts = _artifacts()
    decision = artifacts[ArtifactType.DECISION_MEMO].payload
    decision.decision_triggers[0].recommendation_ids = []

    assert "DECISION_FIELD_REQUIRED" in _codes(artifacts)


def test_landscape_entity_and_relationship_evidence_references_are_validated():
    artifacts = _artifacts()
    landscape = artifacts[ArtifactType.RESEARCH_LANDSCAPE].payload
    landscape.entities[0].evidence_ids = ["missing-entity"]
    landscape.relationships[0].evidence_ids = ["missing-relationship"]

    issues = ClaimEvidenceValidator().validate(
        task_id="t1",
        artifacts=artifacts,
        evidence_items=_context().evidence_items,
    )

    assert {
        issue.evidence_id
        for issue in issues
        if issue.code == "EVIDENCE_REFERENCE_MISSING"
    } >= {"missing-entity", "missing-relationship"}


def test_evidence_map_cannot_link_an_unknown_claim():
    artifacts = _artifacts()
    evidence_map = artifacts[ArtifactType.EVIDENCE_MAP].payload
    evidence_map.claim_evidence_links[0].claim_id = "missing-claim"

    assert "CLAIM_REFERENCE_MISSING" in _codes(artifacts)


def test_model_inference_cannot_be_labeled_fact():
    artifacts = _artifacts()
    model_evidence = EvidenceItem(id="model1", task_id="t1", source_type=SourceType.MODEL_INFERENCE, source_uri="model", quote_or_summary="guess", created_at=NOW)
    artifacts[ArtifactType.RESEARCH_BRIEF].claims = [
        ReportClaim(id="c1", claim="A is best", label=ClaimLabel.FACT, evidence_ids=["model1"])
    ]
    assert "MODEL_INFERENCE_LABELED_FACT" in _codes(artifacts, [*_context().evidence_items, model_evidence])


def test_reproduction_fact_requires_run_log():
    artifacts = _artifacts()
    artifacts[ArtifactType.METHOD_ASSESSMENT].claims = [
        ReportClaim(id="c1", claim="Method A is reproducible", label=ClaimLabel.FACT, evidence_ids=["e1"])
    ]
    evidence = [item for item in _context().evidence_items if item.source_type is not SourceType.RUN_LOG]
    assert "REPRODUCTION_RUN_LOG_REQUIRED" in _codes(artifacts, evidence)


def test_reproduction_fact_must_link_the_run_log_evidence():
    artifacts = _artifacts()
    artifacts[ArtifactType.METHOD_ASSESSMENT].claims = [
        ReportClaim(
            id="c1",
            claim="Method A is reproducible",
            label=ClaimLabel.FACT,
            evidence_ids=["e1"],
        )
    ]

    assert "REPRODUCTION_RUN_LOG_REQUIRED" in _codes(
        artifacts, _context().evidence_items
    )


def test_missing_falsification_and_required_fields_are_blocking():
    artifacts = _artifacts()
    experiment = artifacts[ArtifactType.EXPERIMENT_PLAN].payload
    experiment.falsification_criteria = []
    experiment.metrics = []
    decision = artifacts[ArtifactType.DECISION_MEMO].payload
    decision.required_next_checks = []
    codes = _codes(artifacts)
    assert "FALSIFICATION_CRITERIA_REQUIRED" in codes
    assert "EXPERIMENT_FIELD_REQUIRED" in codes
    assert "DECISION_FIELD_REQUIRED" in codes


def test_snapshot_reference_must_match_artifact_identity_and_version():
    artifacts = _artifacts()
    snapshot = ReportSnapshot(
        id="s1", task_id="t1", version=1, report_template="method_selection",
        artifact_references=[ArtifactReference(artifact_type=ArtifactType.RESEARCH_BRIEF, artifact_id="wrong", version=1)],
        sections=[], markdown="", status=ReportSnapshotStatus.DRAFT,
        provenance=ReportSnapshotProvenance(renderer_name="v3", renderer_version="1", source_fingerprint="sha256:x"), created_at=NOW,
    )
    assert "SNAPSHOT_ARTIFACT_REFERENCE_INVALID" in _codes(artifacts, snapshot=snapshot)
