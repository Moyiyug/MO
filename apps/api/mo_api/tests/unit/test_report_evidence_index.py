from __future__ import annotations

from datetime import datetime, timezone

from sqlmodel import Session

from mo_api.models.enums import EvidenceStrength, SourceType, TaskStatus
from mo_api.models.evidence import EvidenceItem, ReportClaim
from mo_api.models.report_evidence_index import ReportEvidenceIndexItem
from mo_api.models.report_v3 import (
    ArtifactReference,
    ReportSnapshot,
    ReportSnapshotProvenance,
    ReportSnapshotStatus,
)
from mo_api.models.research_artifact import (
    ArtifactProvenance,
    ArtifactType,
    AuthoringSource,
    Contradiction,
    CoverageGap,
    EvidenceMapPayload,
    EvidenceSide,
    ResearchBriefPayload,
    SourceStrengthSummary,
)
from mo_api.services.report_evidence_index import ReportEvidenceIndexService
from mo_api.storage.research_artifact_repository import (
    ArtifactCandidate,
    ResearchArtifactRepository,
)
from mo_api.storage.report_v3_repository import ReportSnapshotRepository
from mo_api.storage.repositories import EvidenceRepository
from mo_api.storage.tables import TaskTable


NOW = datetime(2026, 7, 28, tzinfo=timezone.utc)


def test_relationship_contract_exposes_only_supported_traceability_values():
    """Task 11/12: OpenAPI consumers receive the exact relationship union."""
    relationship_schema = ReportEvidenceIndexItem.model_json_schema()["properties"][
        "relationship"
    ]

    assert relationship_schema["enum"] == ["support", "contradiction", "gap"]


def _brief_payload() -> ResearchBriefPayload:
    return ResearchBriefPayload(
        research_question="Which evidence is historical?",
        objectives=["trace exact artifacts"], scope=[], assumptions=[], constraints=[],
        inclusion_criteria=[], exclusion_criteria=[], success_criteria=[], unknowns=[],
    )


def _provenance() -> ArtifactProvenance:
    return ArtifactProvenance(
        builder_name="test", builder_version="1",
        authoring_source=AuthoringSource.DETERMINISTIC_BUILDER,
        source_fingerprint="sha256:task11", generation_reason="test",
    )


def _snapshot(task_id: str, artifact_id: str, version: int = 1) -> ReportSnapshot:
    return ReportSnapshot(
        id=f"{task_id}-snapshot-{version}", task_id=task_id, version=version,
        report_template="method_selection",
        artifact_references=[ArtifactReference(
            artifact_type=ArtifactType.RESEARCH_BRIEF,
            artifact_id=artifact_id,
            version=1,
        )],
        sections=[], markdown="", status=ReportSnapshotStatus.DRAFT,
        provenance=ReportSnapshotProvenance(
            renderer_name="test", renderer_version="1", source_fingerprint="sha256:snapshot",
        ),
        created_at=NOW,
    )


def test_service_excludes_cross_task_evidence_and_fails_closed_on_wrong_artifact_id(engine):
    """Task 11: references require both the exact artifact id and version."""
    with Session(engine) as session:
        task_id = "evidence-index-task"
        session.add(TaskTable(
            id=task_id, goal="test", repo_urls=[], paper_urls=[], output_language="en",
            template="method_selection", permissions={}, status=TaskStatus.EXECUTING.value,
            created_at=NOW,
        ))
        local = EvidenceItem(
            id="local", task_id=task_id, source_type=SourceType.REPO_FILE,
            source_uri="https://github.com/openai/mo/blob/main/README.md",
            locator="README", quote_or_summary="local evidence",
            strength=EvidenceStrength.STRONG, created_at=NOW,
        )
        foreign = EvidenceItem(
            id="foreign", task_id="other-task", source_type=SourceType.WEB,
            source_uri="https://example.com/foreign", quote_or_summary="foreign evidence",
            strength=EvidenceStrength.WEAK, created_at=NOW,
        )
        EvidenceRepository(session).create(local)
        EvidenceRepository(session).create(foreign)
        artifact = ResearchArtifactRepository(session).create_next(ArtifactCandidate(
            task_id=task_id, artifact_type=ArtifactType.RESEARCH_BRIEF,
            payload=_brief_payload(),
            claims=[ReportClaim(
                id="claim-1", claim="local is grounded", label="fact",
                evidence_ids=[local.id, foreign.id],
            )],
            evidence_ids=[local.id, foreign.id], provenance=_provenance(), created_at=NOW,
        ))
        snapshot = _snapshot(task_id, artifact.id)
        ReportSnapshotRepository(session).create_next(snapshot)
        session.commit()

        result = ReportEvidenceIndexService(session).get(task_id, 1)
        repeated = ReportEvidenceIndexService(session).get(task_id, 1)
        assert result.items == []
        assert [item.evidence_id for item in result.unresolved_references] == [local.id]
        assert [item.reader_ref for item in repeated.unresolved_references] == [
            item.reader_ref for item in result.unresolved_references
        ]
        item = result.unresolved_references[0]
        assert item.reader_ref == "E01"
        assert item.availability == "historical_unverifiable"
        assert item.artifact_references == snapshot.artifact_references

        broken = snapshot.model_copy(update={
            "id": "broken-snapshot",
            "artifact_references": [ArtifactReference(
                artifact_type=ArtifactType.RESEARCH_BRIEF,
                artifact_id="wrong-artifact-id", version=1,
            )],
        })
        ReportSnapshotRepository(session).create_next(broken, expected_base_version=1)
        session.commit()

        broken_result = ReportEvidenceIndexService(session).get(task_id, 2)
        assert broken_result.items == []


def test_service_uses_exact_evidence_map_relationships_for_each_snapshot(engine):
    """Task 11: a later gap must not rewrite an older contradiction."""
    with Session(engine) as session:
        task_id = "relationship-index-task"
        session.add(TaskTable(
            id=task_id, goal="test", repo_urls=[], paper_urls=[], output_language="en",
            template="method_selection", permissions={}, status=TaskStatus.EXECUTING.value,
            created_at=NOW,
        ))
        evidence = EvidenceItem(
            id="relationship-evidence", task_id=task_id,
            source_type=SourceType.PAPER, source_uri="https://arxiv.org/abs/2401.01234",
            quote_or_summary="the original paper evidence",
            strength=EvidenceStrength.MEDIUM, created_at=NOW,
        )
        EvidenceRepository(session).create(evidence)
        artifacts = ResearchArtifactRepository(session)
        brief = artifacts.create_next(ArtifactCandidate(
            task_id=task_id, artifact_type=ArtifactType.RESEARCH_BRIEF,
            payload=_brief_payload(), claims=[], evidence_ids=[evidence.id],
            provenance=_provenance(), created_at=NOW,
        ))
        contradiction_map = artifacts.create_next(ArtifactCandidate(
            task_id=task_id, artifact_type=ArtifactType.EVIDENCE_MAP,
            payload=EvidenceMapPayload(
                claim_evidence_links=[],
                contradictions=[Contradiction(
                    topic="method outcome",
                    left=EvidenceSide(summary="positive", evidence_ids=[evidence.id]),
                    right=EvidenceSide(summary="negative", evidence_ids=[evidence.id]),
                )],
                coverage_gaps=[],
                source_strength_summary=SourceStrengthSummary(strong=0, medium=1, weak=0),
                unresolved_questions=[],
            ),
            claims=[], evidence_ids=[evidence.id], provenance=_provenance(), created_at=NOW,
        ))
        snapshots = ReportSnapshotRepository(session)
        frozen = {
            "evidence": [{
                "id": evidence.id,
                "quote_or_summary": evidence.quote_or_summary,
            }]
        }
        v1 = snapshots.create_next(_snapshot(task_id, brief.id).model_copy(update={
            "support_manifest": frozen,
            "artifact_references": [
                ArtifactReference(
                    artifact_type=ArtifactType.RESEARCH_BRIEF,
                    artifact_id=brief.id,
                    version=brief.version,
                ),
                ArtifactReference(
                    artifact_type=ArtifactType.EVIDENCE_MAP,
                    artifact_id=contradiction_map.id,
                    version=contradiction_map.version,
                ),
            ],
        }))
        gap_map = artifacts.create_next(ArtifactCandidate(
            task_id=task_id, artifact_type=ArtifactType.EVIDENCE_MAP,
            payload=EvidenceMapPayload(
                claim_evidence_links=[], contradictions=[],
                coverage_gaps=[CoverageGap(
                    topic="method outcome", reason="needs replication",
                    required_evidence=[evidence.id],
                )],
                source_strength_summary=SourceStrengthSummary(strong=0, medium=1, weak=0),
                unresolved_questions=[],
            ),
            claims=[], evidence_ids=[evidence.id], provenance=_provenance(), created_at=NOW,
        ), expected_base_version=1)
        snapshots.create_next(v1.model_copy(update={
            "id": "relationship-snapshot-v2",
            "support_manifest": frozen,
            "artifact_references": [
                ArtifactReference(
                    artifact_type=ArtifactType.RESEARCH_BRIEF,
                    artifact_id=brief.id,
                    version=brief.version,
                ),
                ArtifactReference(
                    artifact_type=ArtifactType.EVIDENCE_MAP,
                    artifact_id=gap_map.id,
                    version=gap_map.version,
                ),
            ],
        }), expected_base_version=1)
        session.commit()

        historical = ReportEvidenceIndexService(session).get(task_id, 1)
        current = ReportEvidenceIndexService(session).get(task_id, 2)

        assert historical.items[0].relationship == "contradiction"
        assert current.items[0].relationship == "gap"
