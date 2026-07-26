from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlmodel import Session

from mo_api.models.research_artifact import (
    AlternativeOption,
    ArtifactProvenance,
    ArtifactType,
    AuthoringSource,
    DecisionMemoPayload,
    DecisionTrigger,
    EvidenceMapPayload,
    Recommendation,
    ResearchBriefPayload,
    SourceStrengthSummary,
)
from mo_api.storage.research_artifact_repository import (
    ArtifactCandidate,
    ArtifactVersionConflict,
    ResearchArtifactRepository,
)


NOW = datetime.now(timezone.utc)


def _candidate(task_id: str, artifact_type: ArtifactType) -> ArtifactCandidate:
    payload = (
        ResearchBriefPayload(
            research_question="Which method?", objectives=["compare"], scope=["public"],
            assumptions=[], constraints=[], inclusion_criteria=[], exclusion_criteria=[],
            success_criteria=["decision"], unknowns=[],
        )
        if artifact_type is ArtifactType.RESEARCH_BRIEF
        else EvidenceMapPayload(
            claim_evidence_links=[], contradictions=[], coverage_gaps=[],
            source_strength_summary=SourceStrengthSummary(strong=0, medium=0, weak=0),
            unresolved_questions=[],
        )
    )
    return ArtifactCandidate(
        task_id=task_id,
        artifact_type=artifact_type,
        payload=payload,
        provenance=ArtifactProvenance(
            builder_name="test", builder_version="1", authoring_source=AuthoringSource.DETERMINISTIC_BUILDER,
            source_fingerprint="sha256:test", generation_reason="test",
        ),
        created_at=NOW,
    )


def test_artifact_versions_append_and_preserve_history(engine):
    with Session(engine) as session:
        repo = ResearchArtifactRepository(session)
        first = repo.create_next(_candidate("t1", ArtifactType.RESEARCH_BRIEF))
        session.commit()
        second = repo.create_next(
            _candidate("t1", ArtifactType.RESEARCH_BRIEF), expected_base_version=1,
        )
        session.commit()
        assert [a.version for a in repo.list_versions("t1", ArtifactType.RESEARCH_BRIEF)] == [2, 1]
        assert second.supersedes_id == first.id
        assert repo.get_version("t1", ArtifactType.RESEARCH_BRIEF, 1).id == first.id


def test_stale_base_version_is_rejected(engine):
    with Session(engine) as session:
        repo = ResearchArtifactRepository(session)
        repo.create_next(_candidate("t1", ArtifactType.EVIDENCE_MAP))
        session.commit()
        with pytest.raises(ArtifactVersionConflict):
            repo.create_next(
                _candidate("t1", ArtifactType.EVIDENCE_MAP), expected_base_version=0,
            )


def test_repository_flushes_but_does_not_commit(engine):
    with Session(engine) as session:
        ResearchArtifactRepository(session).create_next(
            _candidate("t1", ArtifactType.RESEARCH_BRIEF)
        )
        session.rollback()
    with Session(engine) as session:
        assert ResearchArtifactRepository(session).get_latest(
            "t1", ArtifactType.RESEARCH_BRIEF
        ) is None


def test_list_latest_set_returns_one_per_type(engine):
    with Session(engine) as session:
        repo = ResearchArtifactRepository(session)
        repo.create_next(_candidate("t1", ArtifactType.RESEARCH_BRIEF))
        repo.create_next(_candidate("t1", ArtifactType.EVIDENCE_MAP))
        session.commit()
        latest = repo.list_latest_set("t1")
        assert set(latest) == {ArtifactType.RESEARCH_BRIEF, ArtifactType.EVIDENCE_MAP}


def test_legacy_blank_decision_trigger_round_trips_through_repository(engine):
    candidate = ArtifactCandidate(
        task_id="legacy-task",
        artifact_type=ArtifactType.DECISION_MEMO,
        payload=DecisionMemoPayload(
            decision_scope="choose method",
            recommendations=[
                Recommendation(
                    scenario="approved scope",
                    recommendation="Use method A",
                    rationale="bounded evidence",
                    evidence_ids=["e1"],
                )
            ],
            alternatives=[
                AlternativeOption(
                    name="method B",
                    tradeoffs=["slower"],
                    evidence_ids=["e1"],
                )
            ],
            decision_triggers=[
                DecisionTrigger(condition=" ", action="")
            ],
            limitations=["legacy record"],
            required_next_checks=["benchmark"],
            confidence_statement="low",
        ),
        provenance=ArtifactProvenance(
            builder_name="legacy",
            builder_version="1",
            authoring_source=AuthoringSource.DETERMINISTIC_BUILDER,
            source_fingerprint="sha256:legacy",
            generation_reason="legacy import",
        ),
        created_at=NOW,
    )

    with Session(engine) as session:
        repository = ResearchArtifactRepository(session)
        created = repository.create_next(candidate)
        session.commit()
        loaded = repository.get_latest(
            "legacy-task", ArtifactType.DECISION_MEMO
        )

    assert loaded is not None
    assert loaded.id == created.id
    assert loaded.payload.decision_triggers[0].condition == " "
    assert loaded.payload.decision_triggers[0].action == ""

