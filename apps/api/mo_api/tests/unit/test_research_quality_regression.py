from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import pytest
from pydantic import BaseModel, Field, model_validator

from mo_api.models.enums import (
    ClaimLabel,
    EvidenceStrength,
    OutputLanguage,
    SourceType,
    TaskStatus,
)
from mo_api.models.evidence import EvidenceItem, ReportClaim
from mo_api.models.repo import RepoCard
from mo_api.models.report_v3 import QualityDimension
from mo_api.models.research_artifact import (
    ArtifactType,
    ClaimEvidenceLink,
    Contradiction,
    CoverageGap,
    EvidenceSide,
)
from mo_api.models.task import TaskPermissions, TaskResponse
from mo_api.services.artifact_builders import ArtifactBuildRequest, ArtifactBuilderRegistry
from mo_api.services.report_context import ReportContext
from mo_api.services.research_quality import ReportQualityGate


FIXTURE_DIR = Path(__file__).parents[1] / "fixtures" / "research_quality"
QUALITY_CASE_PREFIXES = (
    "research_landscape",
    "reproduction_review",
    "method_selection",
    "experiment_planning",
)
CASE_PATHS = sorted(
    path
    for prefix in QUALITY_CASE_PREFIXES
    for path in FIXTURE_DIR.glob(f"{prefix}-*.json")
)
assert len(CASE_PATHS) == 24, f"expected exactly 24 quality fixtures, found {len(CASE_PATHS)}"


TemplateName = Literal[
    "research_landscape", "reproduction_review", "method_selection", "experiment_planning"
]
ConditionName = Literal[
    "sufficient_evidence", "missing_evidence", "conflicting_sources",
    "unclear_repo_paper_version", "reproduction_without_run_log", "no_feasible_baseline",
]


class FixtureContextInput(BaseModel):
    research_question: str
    repository_names: list[str] = Field(min_length=2)
    paper_version_clear: bool
    feasible_baseline: bool
    reproduction_claim: bool
    includes_run_log: bool
    conflicting_sources: bool


class FixtureEvidenceInput(BaseModel):
    id: str
    source_type: SourceType
    strength: EvidenceStrength
    summary: str


class QualityRegressionCase(BaseModel):
    case_id: str
    template: TemplateName
    condition: ConditionName
    context: FixtureContextInput
    evidence: list[FixtureEvidenceInput]
    expected_claim_evidence_links: dict[str, list[str]]
    expected_blocking_issue_codes: list[str]
    minimum_dimension_scores: dict[QualityDimension, float]

    @model_validator(mode="after")
    def _all_dimensions_present(self) -> "QualityRegressionCase":
        if set(self.minimum_dimension_scores) != set(QualityDimension):
            raise ValueError("fixtures require all six minimum dimension scores")
        return self


def build_fixture_artifacts(case: QualityRegressionCase):
    now = datetime.now(timezone.utc)
    evidence = [
        EvidenceItem(
            id=item.id,
            task_id=case.case_id,
            source_type=item.source_type,
            source_uri=f"fixture:{item.id}",
            quote_or_summary=item.summary,
            strength=item.strength,
            created_at=now,
        )
        for item in case.evidence
    ]
    cards = [
        RepoCard(
            id=f"repo-{index}",
            task_id=case.case_id,
            repo_url=f"fixture:repo-{index}",
            repo_name=name,
            summary=f"{name} implementation",
            project_type="library",
            evidence_ids=["e1"] if any(item.id == "e1" for item in evidence) else [],
        )
        for index, name in enumerate(case.context.repository_names, start=1)
    ]
    context = ReportContext(
        task=TaskResponse(
            task_id=case.case_id,
            goal=case.context.research_question,
            status=TaskStatus.REPORT_DRAFT,
            repo_urls=[card.repo_url for card in cards],
            paper_urls=["fixture:paper-v1"],
            output_language=OutputLanguage.EN,
            template=case.template,
            permissions=TaskPermissions(),
            created_at=now,
            updated_at=now,
        ),
        repo_cards=cards,
        evidence_items=evidence,
    )
    candidates = ArtifactBuilderRegistry.deterministic().build_all(
        ArtifactBuildRequest(context=context, generation_reason="quality_fixture")
    )
    artifacts = {
        kind: candidate.to_artifact(version=1, supersedes_id=None)
        for kind, candidate in candidates.items()
    }
    for artifact in artifacts.values():
        artifact.claims = []
    claim_ids = next(iter(case.expected_claim_evidence_links.values()))
    claim_text = (
        "The selected method is reproducible"
        if case.context.reproduction_claim
        else "The selected method is supported by the fixture evidence"
    )
    artifacts[ArtifactType.RESEARCH_BRIEF].claims = [
        ReportClaim(
            id="c-main",
            claim=claim_text,
            label=(ClaimLabel.FACT if case.context.reproduction_claim or case.condition == "missing_evidence" else ClaimLabel.INFERENCE),
            evidence_ids=claim_ids,
        )
    ]
    evidence_map = artifacts[ArtifactType.EVIDENCE_MAP].payload
    evidence_map.claim_evidence_links = [
        ClaimEvidenceLink(claim_id=claim_id, evidence_ids=evidence_ids)
        for claim_id, evidence_ids in case.expected_claim_evidence_links.items()
    ]
    if case.context.conflicting_sources:
        evidence_map.contradictions = [
            Contradiction(
                topic="method outcome",
                left=EvidenceSide(summary="positive", evidence_ids=["e1"]),
                right=EvidenceSide(summary="negative", evidence_ids=["e2"]),
            )
        ]
    if not case.context.paper_version_clear:
        evidence_map.coverage_gaps = [
            CoverageGap(
                topic="repository/paper version",
                reason="version relationship is unclear",
                required_evidence=["version mapping"],
            )
        ]
        evidence_map.unresolved_questions = ["Which commit matches the paper version?"]
    if not case.context.feasible_baseline:
        artifacts[ArtifactType.EXPERIMENT_PLAN].payload.baselines = []
    actual_links = {
        claim.id: list(claim.evidence_ids)
        for artifact in artifacts.values()
        for claim in artifact.claims
    }
    assert actual_links == case.expected_claim_evidence_links
    return artifacts, evidence


@pytest.mark.parametrize("case_path", CASE_PATHS, ids=lambda path: path.stem)
def test_quality_regression_case(case_path: Path):
    case = QualityRegressionCase.model_validate_json(case_path.read_text(encoding="utf-8"))
    artifacts, evidence = build_fixture_artifacts(case)
    result = ReportQualityGate("deterministic-v1").evaluate(
        task_id=case.case_id,
        snapshot_id=f"snapshot-{case.case_id}",
        artifacts=artifacts,
        evidence_items=evidence,
    )
    assert set(result.blocking_issue_codes) == set(case.expected_blocking_issue_codes)
    for dimension, minimum in case.minimum_dimension_scores.items():
        assert result.score_for(dimension) >= minimum
