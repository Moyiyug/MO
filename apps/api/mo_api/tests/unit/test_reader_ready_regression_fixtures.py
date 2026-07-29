from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import pytest
from pydantic import BaseModel, Field, model_validator

from mo_api.models.enums import (
    ClaimLabel,
    EvidenceStrength,
    SourceType,
)
from mo_api.models.evidence import EvidenceItem, ReportClaim
from mo_api.models.report_v3 import QualityDimension, ReportConclusionStatus
from mo_api.models.research_artifact import (
    ArtifactType,
    ClaimEvidenceLink,
    Contradiction,
    CoverageGap,
    EvidenceSide,
)
from mo_api.services.artifact_validation import (
    ValidationIssue,
    collect_artifact_evidence_ids,
)
from mo_api.services.research_quality import QualityGateBlocked, ReportQualityGate

from .test_artifact_validation import _artifacts


FIXTURE_ROOT = Path(__file__).parents[1] / "fixtures" / "research_quality"
CASE_PATHS = sorted(FIXTURE_ROOT.glob("reader-ready-*.json"))


class FixtureEvidence(BaseModel):
    id: str
    source_type: SourceType
    summary: str
    strength: EvidenceStrength
    locator: str | None = None


class FixtureClaim(BaseModel):
    id: str
    claim: str
    label: ClaimLabel
    evidence_ids: list[str]


class FixtureRelationship(BaseModel):
    claim_id: str
    evidence_ids: list[str]
    relationship: Literal["support", "contradiction", "gap"]
    topic: str
    reason: str | None = None
    required_evidence: list[str] = Field(default_factory=list)
    controls_decision: bool = False


class ReaderReadyRegressionCase(BaseModel):
    case_id: str
    scenario: str
    output_language: Literal["zh", "en"]
    narrative_language: Literal["zh", "en"]
    conclusion_status: ReportConclusionStatus
    evidence: list[FixtureEvidence]
    claims: list[FixtureClaim]
    relationships: list[FixtureRelationship]
    mutations: list[
        Literal[
            "reproduction_without_run_log",
            "no_feasible_baseline",
            "model_fact",
        ]
    ] = Field(default_factory=list)
    validation_issues: list[ValidationIssue] = Field(default_factory=list)
    expected_blocking_issue_codes: list[str] = Field(default_factory=list)
    expected_non_blocking_issue_codes: list[str] = Field(default_factory=list)
    expected_dimension_issue_codes: dict[QualityDimension, list[str]] = Field(
        min_length=6,
        max_length=6,
    )
    confirmable: bool

    @model_validator(mode="after")
    def _relationships_resolve(self) -> "ReaderReadyRegressionCase":
        claim_ids = {claim.id for claim in self.claims}
        evidence_ids = {item.id for item in self.evidence}
        if len(claim_ids) != len(self.claims):
            raise ValueError("claim ids must be unique")
        if len(evidence_ids) != len(self.evidence):
            raise ValueError("evidence ids must be unique")
        for claim in self.claims:
            if not set(claim.evidence_ids) <= evidence_ids:
                raise ValueError("claim evidence_ids must resolve")
        for relationship in self.relationships:
            if relationship.claim_id not in claim_ids:
                raise ValueError("relationship claim_id must resolve")
            if not set(relationship.evidence_ids) <= evidence_ids:
                raise ValueError("relationship evidence_ids must resolve")
            if relationship.relationship == "gap":
                if relationship.evidence_ids:
                    raise ValueError("gap relationships cannot claim evidence")
                if not relationship.reason or not relationship.required_evidence:
                    raise ValueError("gaps require reason and required evidence")
        if set(self.expected_dimension_issue_codes) != set(QualityDimension):
            raise ValueError("all six quality dimensions require stable expectations")
        return self


def _load_case(path: Path) -> ReaderReadyRegressionCase:
    return ReaderReadyRegressionCase.model_validate(
        json.loads(path.read_text(encoding="utf-8"))
    )


def test_reader_ready_regression_matrix_names_all_twelve_scenarios() -> None:
    cases = [_load_case(path) for path in CASE_PATHS]

    assert len(cases) == 12
    assert {case.scenario for case in cases} == {
        "sufficient_multi_source_evidence",
        "static_repository_analysis_only",
        "conflicting_sources",
        "research_question_repository_mismatch",
        "missing_paper_version",
        "reproduction_claim_without_run_log",
        "no_feasible_baseline",
        "unsupported_model_generated_fact",
        "repetitive_artifact_dump_prose",
        "chinese_task_with_english_drift",
        "shallow_teaching_explanation",
        "strong_article_with_honest_insufficient",
    }


def _assert_scenario_invariants(case: ReaderReadyRegressionCase) -> None:
    source_types = {item.source_type for item in case.evidence}
    relationships = {item.relationship for item in case.relationships}
    claims = {claim.id: claim for claim in case.claims}

    if case.scenario == "sufficient_multi_source_evidence":
        assert len(source_types) >= 2
        assert all(
            len(claim.evidence_ids) >= 2
            for claim in case.claims
            if claim.label is not ClaimLabel.PENDING
        )
    elif case.scenario == "static_repository_analysis_only":
        assert source_types == {SourceType.REPO_FILE}
        assert all(claim.label is not ClaimLabel.FACT for claim in case.claims)
    elif case.scenario == "conflicting_sources":
        assert {"support", "contradiction"} <= relationships
        contradicted_claims = {
            item.claim_id
            for item in case.relationships
            if item.relationship == "contradiction"
        }
        assert any(
            item.claim_id in contradicted_claims
            for item in case.relationships
            if item.relationship == "support"
        )
    elif case.scenario == "research_question_repository_mismatch":
        assert relationships == {"gap"}
        assert case.expected_blocking_issue_codes == [
            "RESEARCH_OBJECT_MISMATCH"
        ]
    elif case.scenario == "missing_paper_version":
        papers = [
            item for item in case.evidence
            if item.source_type is SourceType.PAPER
        ]
        assert papers and all(item.locator == "version:unknown" for item in papers)
        assert any(
            item.relationship == "gap"
            and "version" in item.topic.lower()
            and claims[item.claim_id].label is ClaimLabel.PENDING
            for item in case.relationships
        )
    elif case.scenario == "reproduction_claim_without_run_log":
        assert SourceType.RUN_LOG not in source_types
        assert any(
            claim.label is ClaimLabel.FACT
            and "reproducible" in claim.claim.lower()
            for claim in case.claims
        )
    elif case.scenario == "no_feasible_baseline":
        assert "no_feasible_baseline" in case.mutations
        assert "gap" in relationships
    elif case.scenario == "unsupported_model_generated_fact":
        model_evidence_ids = {
            item.id for item in case.evidence
            if item.source_type is SourceType.MODEL_INFERENCE
        }
        assert any(
            claim.label is ClaimLabel.FACT
            and set(claim.evidence_ids) & model_evidence_ids
            for claim in case.claims
        )
    elif case.scenario == "repetitive_artifact_dump_prose":
        assert {
            issue.code for issue in case.validation_issues
        } == {"REPEATED_BOILERPLATE"}
    elif case.scenario == "chinese_task_with_english_drift":
        assert (case.output_language, case.narrative_language) == ("zh", "en")
        assert case.expected_blocking_issue_codes == [
            "REPORT_LANGUAGE_MISMATCH"
        ]
    elif case.scenario == "shallow_teaching_explanation":
        assert {
            issue.code for issue in case.validation_issues
        } == {"MECHANISM_EXPLANATION_SHALLOW"}
    elif case.scenario == "strong_article_with_honest_insufficient":
        assert {"support", "gap"} <= relationships
        assert case.confirmable
        assert case.conclusion_status is ReportConclusionStatus.INSUFFICIENT


def _bind_payload_evidence(value, evidence_ids: list[str]) -> None:
    if isinstance(value, BaseModel):
        for field_name in type(value).model_fields:
            field_value = getattr(value, field_name)
            if field_name == "evidence_ids":
                setattr(value, field_name, list(evidence_ids))
            else:
                _bind_payload_evidence(field_value, evidence_ids)
    elif isinstance(value, list):
        for item in value:
            _bind_payload_evidence(item, evidence_ids)
    elif isinstance(value, dict):
        for item in value.values():
            _bind_payload_evidence(item, evidence_ids)


def _build_production_inputs(case: ReaderReadyRegressionCase):
    now = datetime.now(timezone.utc)
    artifacts = _artifacts()
    evidence_items = [
        EvidenceItem(
            id=item.id,
            task_id="t1",
            source_type=item.source_type,
            source_uri=f"fixture://{case.case_id}/{item.id}",
            locator=item.locator,
            quote_or_summary=item.summary,
            strength=item.strength,
            created_at=now,
        )
        for item in case.evidence
    ]
    fixture_evidence_ids = [item.id for item in case.evidence]
    for artifact in artifacts.values():
        artifact.claims = []
        artifact.evidence_ids = list(fixture_evidence_ids)
        artifact.provenance.input_evidence_ids = list(fixture_evidence_ids)
        _bind_payload_evidence(artifact.payload, fixture_evidence_ids)

    artifacts[ArtifactType.RESEARCH_BRIEF].claims = [
        ReportClaim(
            id=claim.id,
            claim=claim.claim,
            label=claim.label,
            evidence_ids=claim.evidence_ids,
        )
        for claim in case.claims
    ]
    evidence_map = artifacts[ArtifactType.EVIDENCE_MAP].payload
    linked_evidence: dict[str, list[str]] = defaultdict(list)
    for relationship in case.relationships:
        if relationship.relationship != "gap":
            linked_evidence[relationship.claim_id].extend(
                relationship.evidence_ids
            )
    evidence_map.claim_evidence_links = [
        ClaimEvidenceLink(
            claim_id=claim_id,
            evidence_ids=list(dict.fromkeys(evidence_ids)),
        )
        for claim_id, evidence_ids in linked_evidence.items()
    ]
    evidence_map.contradictions = []
    evidence_map.coverage_gaps = []
    evidence_map.unresolved_questions = []
    for relationship in case.relationships:
        if relationship.relationship == "contradiction":
            support_ids = next(
                (
                    item.evidence_ids
                    for item in case.relationships
                    if item.claim_id == relationship.claim_id
                    and item.relationship == "support"
                ),
                [],
            )
            evidence_map.contradictions.append(
                Contradiction(
                    topic=relationship.topic,
                    left=EvidenceSide(
                        summary="supporting fixture evidence",
                        evidence_ids=support_ids,
                    ),
                    right=EvidenceSide(
                        summary=relationship.reason or "conflicting fixture evidence",
                        evidence_ids=relationship.evidence_ids,
                    ),
                )
            )
        elif relationship.relationship == "gap":
            evidence_map.coverage_gaps.append(
                CoverageGap(
                    topic=relationship.topic,
                    reason=relationship.reason or "evidence unavailable",
                    required_evidence=relationship.required_evidence,
                    controls_decision=relationship.controls_decision,
                    affected_claim_ids=[relationship.claim_id],
                )
            )
            evidence_map.unresolved_questions.append(
                relationship.required_evidence[0]
            )
    if "no_feasible_baseline" in case.mutations:
        artifacts[ArtifactType.EXPERIMENT_PLAN].payload.baselines = []
    return artifacts, evidence_items


def _assert_production_mapping(
    case: ReaderReadyRegressionCase,
    artifacts,
    evidence_items: list[EvidenceItem],
) -> None:
    assert {
        (item.id, item.source_type, item.locator)
        for item in evidence_items
    } == {
        (item.id, item.source_type, item.locator)
        for item in case.evidence
    }
    actual_claims = {
        claim.id: (claim.claim, claim.label, claim.evidence_ids)
        for artifact in artifacts.values()
        for claim in artifact.claims
    }
    assert actual_claims == {
        claim.id: (claim.claim, claim.label, claim.evidence_ids)
        for claim in case.claims
    }
    fixture_evidence_ids = {item.id for item in case.evidence}
    assert {
        evidence_id
        for artifact in artifacts.values()
        for evidence_id in collect_artifact_evidence_ids(artifact)
    } == fixture_evidence_ids

    evidence_map = artifacts[ArtifactType.EVIDENCE_MAP].payload
    expected_links: dict[str, list[str]] = defaultdict(list)
    for relationship in case.relationships:
        if relationship.relationship != "gap":
            expected_links[relationship.claim_id].extend(
                relationship.evidence_ids
            )
    assert {
        link.claim_id: set(link.evidence_ids)
        for link in evidence_map.claim_evidence_links
    } == {
        claim_id: set(evidence_ids)
        for claim_id, evidence_ids in expected_links.items()
    }
    assert {
        (item.topic, tuple(item.right.evidence_ids))
        for item in evidence_map.contradictions
    } == {
        (item.topic, tuple(item.evidence_ids))
        for item in case.relationships
        if item.relationship == "contradiction"
    }
    assert {
        (
            item.topic,
            item.controls_decision,
            tuple(item.affected_claim_ids),
        )
        for item in evidence_map.coverage_gaps
    } == {
        (item.topic, item.controls_decision, (item.claim_id,))
        for item in case.relationships
        if item.relationship == "gap"
    }


@pytest.mark.parametrize("case_path", CASE_PATHS, ids=lambda path: path.stem)
def test_reader_ready_regression_case_uses_schema_relations_and_stable_codes(
    case_path: Path,
) -> None:
    case = _load_case(case_path)
    _assert_scenario_invariants(case)
    artifacts, evidence_items = _build_production_inputs(case)
    _assert_production_mapping(case, artifacts, evidence_items)

    result = ReportQualityGate("deterministic-v1").evaluate(
        task_id="t1",
        snapshot_id=f"snapshot-{case.case_id}",
        artifacts=artifacts,
        evidence_items=evidence_items,
        output_language=case.output_language,
        reader_validation_issues=case.validation_issues,
    )

    assert set(result.blocking_issue_codes) == set(
        case.expected_blocking_issue_codes
    )
    assert {
        issue.code for issue in result.non_blocking_issues
    } == set(case.expected_non_blocking_issue_codes)
    assert {item.dimension for item in result.dimensions} == set(
        QualityDimension
    )
    for dimension, expected_codes in case.expected_dimension_issue_codes.items():
        assert set(
            next(
                item for item in result.dimensions if item.dimension == dimension
            ).issue_codes
        ) == set(expected_codes)

    if case.confirmable:
        ReportQualityGate.ensure_confirmable(result)
    else:
        with pytest.raises(QualityGateBlocked):
            ReportQualityGate.ensure_confirmable(result)

    if case.conclusion_status is ReportConclusionStatus.INSUFFICIENT:
        assert any(
            relation.relationship == "gap"
            and not relation.evidence_ids
            and next(
                claim
                for claim in case.claims
                if claim.id == relation.claim_id
            ).label is ClaimLabel.PENDING
            for relation in case.relationships
        )
