from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone

import pytest
from sqlmodel import SQLModel, Session, create_engine, select

from mo_api.models.comparison import ComparisonMatrix, DimensionScore
from mo_api.models.enums import EvidenceStrength, OutputLanguage, SourceType, TaskStatus
from mo_api.models.evidence import EvidenceItem
from mo_api.models.plan import Plan
from mo_api.models.reader_report import (
    GlobalEditResult,
    GroundingBindingAssessment,
    GroundingReview,
    GroundingReviewIssue,
    NarrativeParagraph,
    NarrativeSectionDraft,
    PedagogyReview,
    ReaderReportChapterPlan,
    ReaderReportOutline,
    ReviewSeverity,
)
from mo_api.models.repo import RepoCard
from mo_api.models.report_v3 import (
    CANONICAL_SECTION_KEYS,
    RegenerateSectionRequest,
    ReportConclusionStatus,
    ReportSnapshotStatus,
)
from mo_api.models.research_artifact import ArtifactType
from mo_api.models.report_generation_stage import ReportGenerationStageStatus
from mo_api.services.artifact_validation import ValidationIssue
from mo_api.services.artifact_builders import (
    ArtifactBuildRequest,
    ArtifactBuilderRegistry,
)
from mo_api.services.reader_report_pipeline import (
    ReaderReadyReportPipeline,
    ReaderReportPipelineError,
    ReaderReportStageIdentity,
    _fingerprint,
    _merge_grounding_reviews,
)
from mo_api.services.reader_report_llm import ReaderReportStageError
from mo_api.services.reader_report_outline import OutlineFinalizationResult
from mo_api.services.reader_report_validation import (
    canonical_grounding_issue_fingerprint,
    narrative_report_fingerprint,
    narrative_sentence_hash,
)
from mo_api.services.reader_report_evidence import SectionEvidencePacketBuilder
from mo_api.services.report_context import ReportContextService
from mo_api.services.report_v3_regeneration import (
    ReportV3Error,
    ResearchReportRegenerationService,
)
from mo_api.storage.report_v3_repository import (
    ReportFeedbackRepository,
    ReportQualityEvaluationRepository,
    ReportSnapshotRepository,
    SnapshotVersionConflict,
)
from mo_api.storage.research_artifact_repository import (
    ArtifactCandidate,
    ResearchArtifactRepository,
)
from mo_api.storage.db import upgrade_sqlite_report_generation_stage_route
from mo_api.storage.repositories import ComparisonRepository
from mo_api.storage.tables import (
    EvidenceTable,
    PlanTable,
    RepoCardTable,
    ReportGenerationStageTable,
    TaskTable,
)


@pytest.fixture(autouse=True)
def legacy_orchestration_reader_mode(monkeypatch):
    """FakeStages counts in this module are the legacy orchestration path."""
    from mo_api.config import get_settings

    monkeypatch.setenv("REPORT_READER_CONTRACT_MODE", "legacy")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _legacy_evidence_gate(monkeypatch, legacy_orchestration_reader_mode):
    """这些用例验证旧门禁。"""
    from mo_api.config import get_settings

    del legacy_orchestration_reader_mode
    monkeypatch.setattr(get_settings(), "report_evidence_gate_mode", "legacy")


NOW = datetime.now(timezone.utc)


def _seed_approved_context(
    session: Session,
    *,
    task_id: str = "t1",
    language: OutputLanguage = OutputLanguage.EN,
    repo_url: str = "https://github.com/owner/method-a",
    template: str = "method_selection",
) -> None:
    suffix = "" if task_id == "t1" else f"-{task_id}"
    session.add(
        TaskTable(
            id=task_id,
            goal="Choose a reproducible method",
            repo_urls=[repo_url],
            paper_urls=[],
            output_language=language.value,
            template=template,
            permissions={"allow_repo_clone": True},
            status=TaskStatus.EXECUTING.value,
            created_at=NOW,
        )
    )
    plan = Plan(
        id=f"plan-1{suffix}",
        task_id=task_id,
        task_summary="Compare the approved research object",
        confirmed_context=[repo_url],
    )
    session.add(
        PlanTable(
            id=plan.id,
            task_id=task_id,
            version=1,
            thread_id=f"{task_id}:v1",
            plan_data=plan.model_dump(mode="json"),
            approved=True,
            created_at=NOW,
        )
    )
    card = RepoCard(
        id=f"r1{suffix}",
        task_id=task_id,
        repo_url=repo_url,
        repo_name="method-a",
        summary="A documented research implementation",
        project_type="library",
        evidence_ids=[f"e1{suffix}"],
    )
    session.add(
        RepoCardTable(
            id=card.id,
            task_id=task_id,
            repo_url=card.repo_url,
            card_data=card.model_dump(mode="json"),
        )
    )
    evidence = EvidenceItem(
        id=f"e1{suffix}",
        task_id=task_id,
        source_type=SourceType.REPO_FILE,
        source_uri=repo_url,
        quote_or_summary="method-a documents a reproducible workflow",
        strength=EvidenceStrength.STRONG,
        created_at=NOW,
    )
    session.add(
        EvidenceTable(
            id=evidence.id,
            task_id=task_id,
            source_uri=evidence.source_uri,
            locator=evidence.locator,
            evidence_data=evidence.model_dump(mode="json"),
        )
    )
    session.commit()
    ComparisonRepository(session).upsert_by_task(
        ComparisonMatrix(
            id=f"comparison-{task_id}",
            task_id=task_id,
            repo_urls=[repo_url],
            scores=[
                DimensionScore(
                    dimension="technical_route",
                    repo_url=repo_url,
                    score=0.5,
                    rationale="Static layout only.",
                    evidence_ids=[evidence.id],
                )
            ],
            generated_at=NOW,
        )
    )


def _anchor_fixture_chapters(candidates, evidence_id: str):
    """Pad the gap chapter the builder still leaves empty.

    Method-comparison claims come from the builder. This helper must not add
    a second method claim.
    """
    from mo_api.models.research_artifact import CoverageGap

    evidence_map = candidates[ArtifactType.EVIDENCE_MAP]
    payload = evidence_map.payload.model_copy(
        update={
            "coverage_gaps": [
                *evidence_map.payload.coverage_gaps,
                CoverageGap(
                    topic="comparison-gap",
                    reason="A documented gap remains in the approved scope.",
                    required_evidence=[evidence_id],
                ),
            ]
        }
    )
    candidates[ArtifactType.EVIDENCE_MAP] = evidence_map.model_copy(
        update={"payload": payload}
    )
    return candidates


def _build_artifacts(session: Session, task_id: str = "t1"):
    context = ReportContextService(session).build(task_id)
    candidates = ArtifactBuilderRegistry.deterministic().build_all(
        ArtifactBuildRequest(context=context, generation_reason="workflow")
    )
    evidence_id = context.evidence_items[0].id
    candidates = _anchor_fixture_chapters(candidates, evidence_id)
    repo = ResearchArtifactRepository(session)
    artifacts = {
        kind: repo.create_next(candidates[kind])
        for kind in ArtifactType
    }
    session.commit()
    return context, artifacts


def _outline(
    language: str = "en",
    *,
    required_claim_ids: list[str] | None = None,
) -> ReaderReportOutline:
    selected_claim_ids = list(required_claim_ids or [])
    return ReaderReportOutline(
        title="Reader-ready method assessment" if language == "en" else "面向读者的方法评估",
        audience_level="undergraduate_and_graduate",
        learning_objectives=["mechanism tradeoff uncertainty"],
        prerequisite_concepts=[],
        core_terms=["method-a"],
        central_question=(
            "How should owner/method-a be assessed?"
            if language == "en"
            else "应如何评估 owner/method-a？"
        ),
        argument_thesis="Evidence controls the conclusion.",
        chapter_plans=[
            ReaderReportChapterPlan(
                section_key=key,
                purpose=f"Teach {key}",
                questions=[f"What matters in {key}?"],
                concepts=["mechanism", "tradeoff", "uncertainty"],
                allowed_artifact_types=list(ArtifactType),
                required_claim_ids=selected_claim_ids,
                required_evidence_topics=[],
                planned_examples=[],
                forbidden_overclaims=[],
                required_ideas=["mechanism", "tradeoff", "uncertainty"],
            )
            for key in CANONICAL_SECTION_KEYS
        ],
        common_misconceptions=[],
        expected_conclusion_status=ReportConclusionStatus.INSUFFICIENT,
        evidence_gap_summary=["More comparative evidence is required."],
        language=language,
    )


def _draft(key: str, *, revision: str = "") -> NarrativeSectionDraft:
    return NarrativeSectionDraft(
        section_key=key,
        title=f"{key} title",
        lead=f"{key} lead {revision}".strip(),
        paragraphs=[NarrativeParagraph(anchor=f"{key}-p1", text=f"{key} explanation")],
        limitations=["Evidence remains bounded."],
    )


class _PassValidator:
    def validate(self, **kwargs):
        return []

    def validate_pedagogy(self, review, drafts):
        return []

    def derive_conclusion_status(self, **kwargs):
        return ReportConclusionStatus.INSUFFICIENT


class FakeStages:
    def __init__(
        self,
        *,
        language: str = "en",
        fail_section: str | None = None,
        missing_section: str | None = None,
        engine=None,
    ) -> None:
        self.language = language
        self.fail_section = fail_section
        self.missing_section = missing_section
        self.engine = engine
        self.call_counts: Counter[str] = Counter()
        self.visible_completed: list[tuple[str, set[tuple[str, str]]]] = []

    def identity(self, stage_name: str) -> ReaderReportStageIdentity:
        paid = stage_name in {
            "outline_candidate",
            "outline_repair",
            "section_write",
            "grounding_review",
            "pedagogy_review",
            "constrained_editor",
        }
        return ReaderReportStageIdentity(
            logical_route=f"route:{stage_name}",
            prompt_version="fake-v1" if paid else "deterministic-v1",
            model_profile_id="fake-profile" if paid else "deterministic",
            paid=paid,
        )

    def _called(self, name: str) -> None:
        self.call_counts[name] += 1
        if self.engine is not None:
            with Session(self.engine) as check:
                rows = check.exec(
                    select(ReportGenerationStageTable).where(
                        ReportGenerationStageTable.status
                        == ReportGenerationStageStatus.COMPLETED.value
                    )
                ).all()
                self.visible_completed.append(
                    (name, {(row.stage_name, row.section_key) for row in rows})
                )

    async def plan_outline(self, context, artifact_summaries):
        self._called("outline")
        usable_claim_ids = [
            claim["id"]
            for artifact in artifact_summaries
            for claim in artifact.get("claims", [])
            if claim.get("label") != "pending"
            and claim.get("evidence_ids")
            and claim.get("id")
        ]
        return _outline(
            self.language,
            required_claim_ids=usable_claim_ids[:1],
        )

    async def write_section(self, outline, packet, *, revision=None):
        key = packet.section_key
        self._called(f"section:{key}")
        if key == self.fail_section:
            raise RuntimeError(
                "provider timeout C:\\Users\\Admin\\secret.py api_key=top-secret"
            )
        if key == self.missing_section:
            return None
        return _draft(key, revision="regenerated" if revision else "")

    async def review_grounding(self, payload):
        self._called("grounding")
        return GroundingReview(
            review_stage=payload["review_stage"],
            status="pass",
            summary="grounded",
            draft_fingerprint=narrative_report_fingerprint(
                [
                    NarrativeSectionDraft.model_validate(item)
                    for item in payload["drafts"]
                ]
            ),
        )

    async def review_pedagogy(self, payload):
        self._called("pedagogy")
        return PedagogyReview(status="pass", summary="teachable")

    async def edit(self, outline, drafts):
        self._called("editor")
        return GlobalEditResult(
            edited_section_drafts=list(drafts),
            change_summary="No unsafe changes.",
        )


def _pipeline(
    session: Session,
    stages: FakeStages,
    *,
    validator=None,
    operation_key: str = "t1:reader-ready:test",
    target_section: str | None = None,
    feedback_category: str | None = None,
    feedback: str | None = None,
    task_id: str = "t1",
):
    context, artifacts = _build_artifacts(session, task_id)
    return ReaderReadyReportPipeline(
        session,
        context=context,
        artifacts=artifacts,
        operation_key=operation_key,
        stages=stages,
        validator=validator or _PassValidator(),
        target_section=target_section,
        feedback_category=feedback_category,
        feedback=feedback,
    )


@pytest.mark.asyncio
async def test_success_commits_each_stage_before_next_and_appends_one_snapshot(engine):
    stages = FakeStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session)
        snapshot = await _pipeline(session, stages).generate("t1")
    assert snapshot.reader_ready is True
    assert snapshot.output_language is OutputLanguage.EN
    first_section_visibility = next(
        completed for name, completed in stages.visible_completed if name.startswith("section:")
    )
    assert ("outline_finalization", "") in first_section_visibility
    with Session(engine) as session:
        assert len(ReportSnapshotRepository(session).list_versions("t1")) == 1
        assert (
            ReportQualityEvaluationRepository(session).get_for_snapshot(snapshot.id)
            is not None
        )
        grounding_rows = session.exec(
            select(ReportGenerationStageTable).where(
                ReportGenerationStageTable.stage_name.in_(
                    ["grounding_review", "grounding_review_post_edit"]
                )
            )
        ).all()
        assert {row.stage_name for row in grounding_rows} == {
            "grounding_review",
            "grounding_review_post_edit",
        }
        post = next(
            row
            for row in grounding_rows
            if row.stage_name == "grounding_review_post_edit"
        )
        assert post.structured_output["review_stage"] == "post_edit"
        assert post.structured_output["draft_fingerprint"] == (
            narrative_report_fingerprint(
                [_draft(key) for key in CANONICAL_SECTION_KEYS]
            )
        )


@pytest.mark.asyncio
async def test_restart_reuses_completed_paid_stages_with_fresh_runtime_objects(
    engine,
):
    first_stages = FakeStages()
    with Session(engine) as first_session:
        _seed_approved_context(first_session)
        first_snapshot = await _pipeline(
            first_session, first_stages,
        ).generate("t1")
        assert sum(first_stages.call_counts.values()) > 0

    restarted_stages = FakeStages()
    with Session(engine) as restarted_session:
        restarted_context = ReportContextService(restarted_session).build("t1")
        restarted_artifacts = ResearchArtifactRepository(
            restarted_session
        ).list_latest_set("t1")
        restarted_pipeline = ReaderReadyReportPipeline(
            restarted_session,
            context=restarted_context,
            artifacts=restarted_artifacts,
            operation_key="t1:reader-ready:test",
            stages=restarted_stages,
            validator=_PassValidator(),
        )
        reused_snapshot = await restarted_pipeline.generate("t1")

    assert reused_snapshot.id == first_snapshot.id
    assert restarted_stages.call_counts == Counter()


@pytest.mark.asyncio
async def test_narrative_feedback_reuses_unchanged_sections_and_reruns_global_stages(
    engine,
):
    stages = FakeStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        first = await _pipeline(session, stages).generate("t1")
        first_counts = stages.call_counts.copy()
        artifact_versions = {
            kind: artifact.version
            for kind, artifact in ResearchArtifactRepository(
                session
            ).list_latest_set("t1").items()
        }

        context = ReportContextService(session).build("t1")
        artifacts = ResearchArtifactRepository(session).list_latest_set("t1")
        second = await ReaderReadyReportPipeline(
            session,
            context=context,
            artifacts=artifacts,
            operation_key="t1:reader-ready:depth-feedback",
            stages=stages,
            validator=_PassValidator(),
            target_section="conclusion",
            feedback_category="depth",
            feedback="Explain the mechanism before the trade-off.",
        ).generate("t1")

        assert second.version == first.version + 1
        assert {
            kind: artifact.version
            for kind, artifact in ResearchArtifactRepository(
                session
            ).list_latest_set("t1").items()
        } == artifact_versions
        assert stages.call_counts["section:conclusion"] == (
            first_counts["section:conclusion"] + 1
        )
        assert all(
            stages.call_counts[f"section:{key}"] == first_counts[f"section:{key}"]
            for key in CANONICAL_SECTION_KEYS
            if key != "conclusion"
        )
        assert stages.call_counts["outline"] == first_counts["outline"]
        assert stages.call_counts["grounding"] == first_counts["grounding"] + 2
        assert stages.call_counts["pedagogy"] == first_counts["pedagogy"] + 1
        assert stages.call_counts["editor"] == first_counts["editor"] + 1
        assert len(ReportSnapshotRepository(session).list_versions("t1")) == 2
        first_evaluation = ReportQualityEvaluationRepository(
            session
        ).get_for_snapshot(first.id)
        second_evaluation = ReportQualityEvaluationRepository(
            session
        ).get_for_snapshot(second.id)
        assert first_evaluation is not None
        assert second_evaluation is not None
        assert second_evaluation.id != first_evaluation.id


@pytest.mark.asyncio
async def test_different_feedback_changes_section_stage_identity_and_draft(engine):
    class FeedbackAwareStages(FakeStages):
        async def write_section(self, outline, packet, *, revision=None):
            key = packet.section_key
            self._called(f"section:{key}")
            feedback = revision.feedback if revision else ""
            return _draft(key, revision=feedback)

    stages = FeedbackAwareStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        first = await _pipeline(session, stages).generate("t1")
        context = ReportContextService(session).build("t1")
        artifacts = ResearchArtifactRepository(session).list_latest_set("t1")
        second = await ReaderReadyReportPipeline(
            session,
            context=context,
            artifacts=artifacts,
            operation_key="t1:reader-ready:feedback-a",
            stages=stages,
            validator=_PassValidator(),
            target_section="conclusion",
            feedback_category="depth",
            feedback="Explain mechanism A.",
            expected_snapshot_base_version=first.version,
        ).generate("t1")
        third = await ReaderReadyReportPipeline(
            session,
            context=context,
            artifacts=artifacts,
            operation_key="t1:reader-ready:feedback-b",
            stages=stages,
            validator=_PassValidator(),
            target_section="conclusion",
            feedback_category="depth",
            feedback="Explain mechanism B.",
            expected_snapshot_base_version=second.version,
        ).generate("t1")

        rows = session.exec(
            select(ReportGenerationStageTable).where(
                ReportGenerationStageTable.stage_name == "section_write",
                ReportGenerationStageTable.section_key == "conclusion",
            )
        ).all()

    assert len({row.input_fingerprint for row in rows}) == 3
    second_conclusion = next(
        section for section in second.sections if section.key == "conclusion"
    )
    third_conclusion = next(
        section for section in third.sections if section.key == "conclusion"
    )
    assert "Explain mechanism A" in second_conclusion.markdown
    assert "Explain mechanism B" in third_conclusion.markdown
    assert second_conclusion.markdown != third_conclusion.markdown


@pytest.mark.asyncio
async def test_narrative_snapshot_append_enforces_expected_base_version(engine):
    stages = FakeStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        first = await _pipeline(session, stages).generate("t1")
        context = ReportContextService(session).build("t1")
        artifacts = ResearchArtifactRepository(session).list_latest_set("t1")
        contender = ReaderReadyReportPipeline(
            session,
            context=context,
            artifacts=artifacts,
            operation_key="t1:reader-ready:stale-snapshot",
            stages=stages,
            validator=_PassValidator(),
            target_section="conclusion",
            feedback_category="depth",
            feedback="Explain the mechanism.",
            expected_snapshot_base_version=first.version,
        )
        ReportSnapshotRepository(session).create_next(
            first.model_copy(
                update={
                    "id": "competing-snapshot",
                    "quality_evaluation_id": None,
                }
            ),
            expected_base_version=first.version,
        )
        session.commit()

        with pytest.raises(SnapshotVersionConflict):
            await contender.generate("t1")

        assert len(ReportSnapshotRepository(session).list_versions("t1")) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "category", ["depth", "structure", "examples", "repetition"]
)
async def test_narrative_regeneration_service_preserves_artifacts_and_is_idempotent(
    engine, category,
):
    stages = FakeStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        await _pipeline(session, stages).generate("t1")
        before = {
            kind: artifact.version
            for kind, artifact in ResearchArtifactRepository(
                session
            ).list_latest_set("t1").items()
        }

        def pipeline_factory(session, **kwargs):
            return ReaderReadyReportPipeline(
                session,
                stages=stages,
                validator=_PassValidator(),
                **kwargs,
            )

        service = ResearchReportRegenerationService(
            session, reader_pipeline_factory=pipeline_factory
        )
        request = RegenerateSectionRequest(
            base_version=before[ArtifactType.DECISION_MEMO],
            feedback="Explain why the confidence remains conditional.",
            feedback_category=category,
            idempotency_key=f"narrative-{category}-0001",
        )
        first = await service.regenerate_section("t1", "conclusion", request)
        second = await service.regenerate_section("t1", "conclusion", request)

        assert second.snapshot.id == first.snapshot.id
        assert second.artifact.id == first.artifact.id
        assert second.evaluation.id == first.evaluation.id
        assert second.feedback_id == first.feedback_id
        assert first.artifact.version == before[ArtifactType.DECISION_MEMO]
        assert first.snapshot.version == 2
        assert {
            kind: artifact.version
            for kind, artifact in ResearchArtifactRepository(
                session
            ).list_latest_set("t1").items()
        } == before
        feedback = ReportFeedbackRepository(session).get_by_idempotency_key(
            "t1", request.idempotency_key
        )
        assert feedback is not None
        assert feedback.feedback_category == category
        assert feedback.applied_artifact_version == before[ArtifactType.DECISION_MEMO]

        with pytest.raises(ReportV3Error) as stale_snapshot:
            await service.regenerate_section(
                "t1",
                "conclusion",
                request.model_copy(
                    update={"idempotency_key": f"narrative-{category}-stale-snapshot"}
                ),
            )
        assert stale_snapshot.value.code == "VERSION_CONFLICT"

        with pytest.raises(ReportV3Error) as idempotency_conflict:
            await service.regenerate_section(
                "t1",
                "conclusion",
                request.model_copy(
                    update={
                        "feedback_category": (
                            "structure" if category != "structure" else "depth"
                        )
                    }
                ),
            )
        assert idempotency_conflict.value.code == "IDEMPOTENCY_CONFLICT"

        with pytest.raises(ReportV3Error) as stale:
            await service.regenerate_section(
                "t1",
                "conclusion",
                request.model_copy(
                    update={
                        "base_version": 99,
                        "idempotency_key": "narrative-depth-stale",
                    }
                ),
            )
        assert stale.value.code == "VERSION_CONFLICT"


@pytest.mark.asyncio
@pytest.mark.parametrize("category", ["accuracy", "evidence_boundary"])
async def test_accuracy_feedback_versions_owned_artifact(engine, category):
    stages = FakeStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        await _pipeline(session, stages).generate("t1")
        before = {
            kind: artifact.version
            for kind, artifact in ResearchArtifactRepository(
                session
            ).list_latest_set("t1").items()
        }

        def pipeline_factory(session, **kwargs):
            return ReaderReadyReportPipeline(
                session,
                stages=stages,
                validator=_PassValidator(),
                **kwargs,
            )

        result = await ResearchReportRegenerationService(
            session, reader_pipeline_factory=pipeline_factory
        ).regenerate_section(
            "t1",
            "conclusion",
            RegenerateSectionRequest(
                base_version=before[ArtifactType.DECISION_MEMO],
                feedback="Correct the evidence boundary for the conclusion.",
                feedback_category=category,
                idempotency_key=f"narrative-{category}-0001",
            ),
        )
        after = {
            kind: artifact.version
            for kind, artifact in ResearchArtifactRepository(
                session
            ).list_latest_set("t1").items()
        }

        assert result.artifact.version == before[ArtifactType.DECISION_MEMO] + 1
        assert after[ArtifactType.DECISION_MEMO] == (
            before[ArtifactType.DECISION_MEMO] + 1
        )
        assert all(
            after[kind] == version
            for kind, version in before.items()
            if kind is not ArtifactType.DECISION_MEMO
        )
        assert stages.call_counts["outline"] == 1
        assert stages.call_counts["section:conclusion"] == 2
        assert all(
            stages.call_counts[f"section:{key}"] == 1
            for key in CANONICAL_SECTION_KEYS
            if key != "conclusion"
        )
        assert stages.call_counts["grounding"] == 4
        assert stages.call_counts["pedagogy"] == 2
        assert stages.call_counts["editor"] == 2


@pytest.mark.asyncio
async def test_research_brief_accuracy_reuses_unrelated_section_stages(engine):
    stages = FakeStages()

    class ChangedBriefRegistry:
        def __init__(self):
            self.delegate = ArtifactBuilderRegistry.deterministic()

        async def build_one_enhanced(self, artifact_type, request):
            candidate = await self.delegate.build_one_enhanced(
                artifact_type, request
            )
            return candidate.model_copy(
                update={
                    "payload": candidate.payload.model_copy(
                        update={"scope": ["corrected approved object"]}
                    )
                }
            )

    with Session(engine) as session:
        _seed_approved_context(session)
        await _pipeline(session, stages).generate("t1")

        def pipeline_factory(session, **kwargs):
            return ReaderReadyReportPipeline(
                session,
                stages=stages,
                validator=_PassValidator(),
                **kwargs,
            )

        await ResearchReportRegenerationService(
            session,
            builder_registry=ChangedBriefRegistry(),
            reader_pipeline_factory=pipeline_factory,
        ).regenerate_section(
            "t1",
            "problem_framing",
            RegenerateSectionRequest(
                base_version=1,
                feedback="Correct a factual framing detail.",
                feedback_category="accuracy",
                idempotency_key="brief-accuracy-0001",
            ),
        )

        assert stages.call_counts["outline"] == 1
        assert stages.call_counts["section:problem_framing"] == 2
        assert all(
            stages.call_counts[f"section:{key}"] == 1
            for key in CANONICAL_SECTION_KEYS
            if key != "problem_framing"
        )


@pytest.mark.asyncio
async def test_depth_snapshot_base_then_accuracy_regenerates_referenced_owner(
    engine,
):
    stages = FakeStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        await _pipeline(session, stages).generate("t1")

        def pipeline_factory(session, **kwargs):
            return ReaderReadyReportPipeline(
                session,
                stages=stages,
                validator=_PassValidator(),
                **kwargs,
            )

        service = ResearchReportRegenerationService(
            session, reader_pipeline_factory=pipeline_factory
        )
        depth = await service.regenerate_section(
            "t1",
            "conclusion",
            RegenerateSectionRequest(
                base_version=1,
                feedback="Explain the decision boundary.",
                feedback_category="depth",
                idempotency_key="depth-before-accuracy-1",
            ),
        )
        accuracy = await service.regenerate_section(
            "t1",
            "conclusion",
            RegenerateSectionRequest(
                base_version=depth.snapshot.version,
                feedback="Correct the bounded conclusion.",
                feedback_category="accuracy",
                idempotency_key="depth-before-accuracy-2",
            ),
        )

        assert depth.snapshot.version == 2
        assert depth.artifact.version == 1
        assert accuracy.snapshot.version == 3
        assert accuracy.artifact.version == 2
        with pytest.raises(ReportV3Error) as stale:
            await service.regenerate_section(
                "t1",
                "conclusion",
                RegenerateSectionRequest(
                    base_version=depth.snapshot.version,
                    feedback="Another correction from the old report.",
                    feedback_category="accuracy",
                    idempotency_key="depth-before-accuracy-stale",
                ),
            )
        assert stale.value.code == "VERSION_CONFLICT"


@pytest.mark.asyncio
async def test_accuracy_snapshot_base_then_depth_preserves_new_owner(engine):
    stages = FakeStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        await _pipeline(session, stages).generate("t1")

        def pipeline_factory(session, **kwargs):
            return ReaderReadyReportPipeline(
                session,
                stages=stages,
                validator=_PassValidator(),
                **kwargs,
            )

        service = ResearchReportRegenerationService(
            session, reader_pipeline_factory=pipeline_factory
        )
        accuracy = await service.regenerate_section(
            "t1",
            "conclusion",
            RegenerateSectionRequest(
                base_version=1,
                feedback="Correct the bounded conclusion.",
                feedback_category="accuracy",
                idempotency_key="accuracy-before-depth-1",
            ),
        )
        depth = await service.regenerate_section(
            "t1",
            "conclusion",
            RegenerateSectionRequest(
                base_version=accuracy.snapshot.version,
                feedback="Explain the corrected boundary.",
                feedback_category="depth",
                idempotency_key="accuracy-before-depth-2",
            ),
        )

        assert accuracy.snapshot.version == 2
        assert accuracy.artifact.version == 2
        assert depth.snapshot.version == 3
        assert depth.artifact.version == 2
        with pytest.raises(ReportV3Error) as stale:
            await service.regenerate_section(
                "t1",
                "conclusion",
                RegenerateSectionRequest(
                    base_version=accuracy.snapshot.version,
                    feedback="Explain from the old report.",
                    feedback_category="depth",
                    idempotency_key="accuracy-before-depth-stale",
                ),
            )
        assert stale.value.code == "VERSION_CONFLICT"


@pytest.mark.asyncio
async def test_section_feedback_does_not_bind_owner_newer_than_base_snapshot(
    engine,
):
    stages = FakeStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        await _pipeline(session, stages).generate("t1")
        artifact_repo = ResearchArtifactRepository(session)
        owner = artifact_repo.get_latest("t1", ArtifactType.DECISION_MEMO)
        assert owner is not None
        artifact_repo.create_next(
            ArtifactCandidate(
                task_id=owner.task_id,
                artifact_type=owner.artifact_type,
                payload=owner.payload,
                claims=owner.claims,
                evidence_ids=owner.evidence_ids,
                provenance=owner.provenance,
                created_at=NOW,
            ),
            expected_base_version=owner.version,
        )
        session.commit()

        with pytest.raises(ReportV3Error) as conflict:
            await ResearchReportRegenerationService(
                session,
                reader_pipeline_factory=lambda session, **kwargs: (
                    ReaderReadyReportPipeline(
                        session,
                        stages=stages,
                        validator=_PassValidator(),
                        **kwargs,
                    )
                ),
            ).regenerate_section(
                "t1",
                "conclusion",
                RegenerateSectionRequest(
                    base_version=1,
                    feedback="Correct the conclusion from this report.",
                    feedback_category="accuracy",
                    idempotency_key="stale-owner-binding-0001",
                ),
            )

        assert conflict.value.code == "VERSION_CONFLICT"
        assert artifact_repo.get_latest(
            "t1", ArtifactType.DECISION_MEMO
        ).version == 2


@pytest.mark.asyncio
async def test_changed_logical_route_reclaims_and_recalls_the_stage(engine):
    first_stages = FakeStages()

    class ReroutedStages(FakeStages):
        def identity(self, stage_name: str) -> ReaderReportStageIdentity:
            identity = super().identity(stage_name)
            if stage_name == "outline_candidate":
                return ReaderReportStageIdentity(
                    logical_route="route:outline_candidate:v2",
                    prompt_version=identity.prompt_version,
                    model_profile_id=identity.model_profile_id,
                    paid=identity.paid,
                )
            return identity

    with Session(engine) as session:
        _seed_approved_context(session)
        first = _pipeline(session, first_stages)
        await first.generate("t1")
        context = ReportContextService(session).build("t1")
        artifacts = ResearchArtifactRepository(session).list_latest_set("t1")
        rerouted_stages = ReroutedStages()
        await ReaderReadyReportPipeline(
            session,
            context=context,
            artifacts=artifacts,
            operation_key="t1:reader-ready:test",
            stages=rerouted_stages,
            validator=_PassValidator(),
        ).generate("t1")
        rows = session.exec(
            select(ReportGenerationStageTable).where(
                ReportGenerationStageTable.stage_name == "outline_candidate"
            )
        ).all()

    assert rerouted_stages.call_counts["outline"] == 1
    assert {row.logical_route for row in rows} == {
        "route:outline_candidate",
        "route:outline_candidate:v2",
    }
    assert len({row.input_fingerprint for row in rows}) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy_status", ["running", "needs_review"])
async def test_migrated_ambiguous_paid_stage_blocks_replay_before_model_call(
    tmp_path,
    legacy_status,
):
    database = tmp_path / f"legacy-{legacy_status}.db"
    engine = create_engine(
        f"sqlite:///{database}",
        connect_args={"check_same_thread": False},
    )
    SQLModel.metadata.create_all(engine)
    stages = FakeStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        context, artifacts = _build_artifacts(session)
    artifact_summaries = [
        {
            "artifact_type": kind.value,
            "version": artifacts[kind].version,
            "claims": [
                claim.model_dump(mode="json")
                for claim in artifacts[kind].claims
            ],
        }
        for kind in ArtifactType
    ]
    legacy_input_fingerprint = _fingerprint(
        {
            "context": context.model_dump(mode="json"),
            "artifact_summaries": artifact_summaries,
            "attempt": 1,
            "feedback": [],
        }
    )
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP TABLE report_generation_stages")
        connection.exec_driver_sql(
            """
            CREATE TABLE report_generation_stages (
                id TEXT PRIMARY KEY, operation_key TEXT NOT NULL,
                task_id TEXT NOT NULL, plan_version INTEGER NOT NULL,
                artifact_source_fingerprint TEXT NOT NULL,
                stage_name TEXT NOT NULL, section_key TEXT NOT NULL,
                input_fingerprint TEXT NOT NULL, prompt_version TEXT NOT NULL,
                model_profile_id TEXT NOT NULL, status TEXT NOT NULL,
                attempt_number INTEGER NOT NULL, structured_output JSON,
                output_fingerprint TEXT, error_summary TEXT,
                created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL,
                UNIQUE (
                    task_id, plan_version, artifact_source_fingerprint,
                    stage_name, section_key, input_fingerprint,
                    prompt_version, model_profile_id
                )
            )
            """
        )
        connection.exec_driver_sql(
            """
            INSERT INTO report_generation_stages (
                id, operation_key, task_id, plan_version,
                artifact_source_fingerprint, stage_name, section_key,
                input_fingerprint, prompt_version, model_profile_id,
                status, attempt_number, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                f"legacy-{legacy_status}",
                "t1:reader-ready:legacy",
                "t1",
                1,
                _fingerprint(
                    {
                        kind.value: {
                            "id": artifacts[kind].id,
                            "version": artifacts[kind].version,
                            "source_fingerprint": (
                                artifacts[kind].provenance.source_fingerprint
                            ),
                        }
                        for kind in ArtifactType
                    }
                ),
                "outline_candidate",
                "",
                legacy_input_fingerprint,
                "fake-v1",
                "fake-profile",
                legacy_status,
                NOW.isoformat(),
                NOW.isoformat(),
            ),
        )

    upgrade_sqlite_report_generation_stage_route(engine)

    class ProductionRouteStages(FakeStages):
        def identity(self, stage_name):
            identity = super().identity(stage_name)
            if stage_name == "outline_candidate":
                return ReaderReportStageIdentity(
                    logical_route="report_outline",
                    prompt_version=identity.prompt_version,
                    model_profile_id=identity.model_profile_id,
                    paid=True,
                )
            return identity

    stages = ProductionRouteStages()
    with Session(engine) as session:
        pipeline = ReaderReadyReportPipeline(
            session,
            context=ReportContextService(session).build("t1"),
            artifacts=ResearchArtifactRepository(session).list_latest_set("t1"),
            operation_key="t1:reader-ready:legacy",
            stages=stages,
            validator=_PassValidator(),
        )
        with pytest.raises(ReaderReportPipelineError, match="requires review"):
            await pipeline.generate("t1")
        migrated = session.get(
            ReportGenerationStageTable,
            f"legacy-{legacy_status}",
        )

    assert stages.call_counts == Counter()
    assert migrated.status == ReportGenerationStageStatus.NEEDS_REVIEW.value
    assert migrated.logical_route == "report_outline"


@pytest.mark.asyncio
async def test_restart_calls_only_the_missing_section_when_output_is_unchanged(engine):
    stages = FakeStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, stages)
        await pipeline.generate("t1")
        before = stages.call_counts.copy()
        missing = session.exec(
            select(ReportGenerationStageTable)
            .where(ReportGenerationStageTable.stage_name == "section_write")
            .where(ReportGenerationStageTable.section_key == "experiment_plan")
        ).one()
        session.delete(missing)
        session.commit()
        await pipeline.generate("t1")
    assert stages.call_counts["section:experiment_plan"] == before["section:experiment_plan"] + 1
    for key in CANONICAL_SECTION_KEYS:
        if key != "experiment_plan":
            assert stages.call_counts[f"section:{key}"] == before[f"section:{key}"]
    assert stages.call_counts["grounding"] == before["grounding"]
    assert stages.call_counts["pedagogy"] == before["pedagogy"]
    assert stages.call_counts["editor"] == before["editor"]


@pytest.mark.asyncio
async def test_changed_section_output_fingerprint_reruns_review_and_editor(engine):
    stages = FakeStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, stages)
        await pipeline.generate("t1")
        before = stages.call_counts.copy()
        row = session.exec(
            select(ReportGenerationStageTable)
            .where(ReportGenerationStageTable.stage_name == "section_write")
            .where(ReportGenerationStageTable.section_key == "decision_path")
        ).one()
        row.output_fingerprint = "sha256:" + "a" * 64
        session.add(row)
        session.commit()
        await pipeline.generate("t1")
    assert stages.call_counts["section:decision_path"] == before["section:decision_path"]
    assert stages.call_counts["grounding"] == before["grounding"] + 1
    assert stages.call_counts["pedagogy"] == before["pedagogy"] + 1
    assert stages.call_counts["editor"] == before["editor"] + 1


@pytest.mark.asyncio
async def test_ambiguous_paid_call_is_needs_review_and_never_replayed(engine):
    stages = FakeStages(fail_section="method_comparison")
    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, stages)
        with pytest.raises(RuntimeError):
            await pipeline.generate("t1")
        calls_after_failure = stages.call_counts.copy()
        with pytest.raises(ReaderReportPipelineError, match="requires review"):
            await pipeline.generate("t1")
        assert stages.call_counts == calls_after_failure
        row = session.exec(
            select(ReportGenerationStageTable)
            .where(ReportGenerationStageTable.stage_name == "section_write")
            .where(ReportGenerationStageTable.section_key == "method_comparison")
        ).one()
        assert row.status == ReportGenerationStageStatus.NEEDS_REVIEW.value
        assert "top-secret" not in (row.error_summary or "")
        assert "Users\\Admin" not in (row.error_summary or "")


@pytest.mark.asyncio
async def test_missing_required_section_never_writes_snapshot(engine):
    stages = FakeStages(missing_section="conclusion")
    with Session(engine) as session:
        _seed_approved_context(session)
        with pytest.raises(ReaderReportPipelineError, match="required section"):
            await _pipeline(session, stages).generate("t1")
        assert ReportSnapshotRepository(session).get_latest("t1") is None


@pytest.mark.asyncio
async def test_wrong_research_objects_stop_before_first_paid_narrative_call(engine):
    stages = FakeStages()
    with Session(engine) as session:
        _seed_approved_context(
            session,
            repo_url="https://github.com/owner/approved-object",
        )
        context, artifacts = _build_artifacts(session)
        context.repo_cards[0].repo_url = "https://github.com/other/wrong-object"
        pipeline = ReaderReadyReportPipeline(
            session,
            context=context,
            artifacts=artifacts,
            operation_key="t1:reader-ready:wrong",
            stages=stages,
            validator=_PassValidator(),
        )
        with pytest.raises(ReaderReportPipelineError, match="research object"):
            await pipeline.generate("t1")
    assert stages.call_counts == Counter()


@pytest.mark.asyncio
async def test_chinese_outline_and_output_language_are_preserved(engine):
    stages = FakeStages(language="zh")
    with Session(engine) as session:
        _seed_approved_context(session, language=OutputLanguage.ZH)
        snapshot = await _pipeline(session, stages).generate("t1")
    assert snapshot.reader_ready is True
    assert snapshot.output_language is OutputLanguage.ZH
    assert snapshot.markdown.startswith("# 面向读者的方法评估")


@pytest.mark.asyncio
async def test_versioned_unapproved_plan_stops_before_every_stage(engine):
    stages = FakeStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        row = session.exec(select(PlanTable)).one()
        row.approved = False
        session.add(row)
        session.commit()
        context, artifacts = _build_artifacts(session)
        pipeline = ReaderReadyReportPipeline(
            session,
            context=context,
            artifacts=artifacts,
            operation_key="t1:reader-ready:unapproved",
            stages=stages,
            validator=_PassValidator(),
        )
        with pytest.raises(ReaderReportPipelineError, match="approved PlanMode"):
            await pipeline.generate("t1")
    assert stages.call_counts == Counter()


@pytest.mark.asyncio
async def test_outline_retry_passes_attempt_and_finalizer_feedback_to_stage(engine):
    class RetryStages(FakeStages):
        def __init__(self):
            super().__init__()
            self.outline_inputs = []

        async def plan_outline(
            self,
            context,
            artifact_summaries,
            *,
            attempt=1,
            retry_feedback=None,
        ):
            self.outline_inputs.append((attempt, list(retry_feedback or [])))
            return await super().plan_outline(context, artifact_summaries)

    class RetryFinalizer:
        def __init__(self):
            self.calls = 0

        def finalize(self, outline, context, *, artifacts):
            self.calls += 1
            retry = self.calls < 3
            return OutlineFinalizationResult(
                outline=outline,
                score=80 if retry else 100,
                blocking_issue_codes=["OBJECT_MISSING"] if retry else [],
                retry_feedback=["Name the approved research object."] if retry else [],
                retry_required=retry,
            )

        def choose_best(self, candidates, context, *, artifacts):
            raise AssertionError("third candidate should pass")

    stages = RetryStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, stages)
        pipeline.outline_finalizer = RetryFinalizer()
        await pipeline.generate("t1")
    assert stages.outline_inputs == [
        (1, []),
        (2, ["Name the approved research object."]),
        (3, ["Name the approved research object."]),
    ]


@pytest.mark.asyncio
async def test_outline_retry_prefers_targeted_repair_when_stage_supports_it(engine):
    class RepairStages(FakeStages):
        def __init__(self):
            super().__init__()
            self.plan_attempts = []
            self.repairs = []

        async def plan_outline(
            self,
            context,
            artifact_summaries,
            *,
            attempt=1,
            retry_feedback=None,
        ):
            self.plan_attempts.append(attempt)
            outline = await super().plan_outline(context, artifact_summaries)
            return outline.model_copy(
                update={"central_question": "How should other/wrong-object be assessed?"}
            )

        async def repair_outline(
            self,
            outline,
            context,
            artifact_summaries,
            *,
            blocking_issue_codes,
            retry_feedback,
        ):
            self._called("outline_repair")
            self.repairs.append(
                (list(blocking_issue_codes), list(retry_feedback))
            )
            return outline.model_copy(
                update={"central_question": "How should owner/method-a be assessed?"}
            )

    class RepairFinalizer:
        def finalize(self, outline, context, *, artifacts):
            retry = "owner/method-a" not in outline.central_question
            return OutlineFinalizationResult(
                outline=outline,
                score=90 if retry else 100,
                blocking_issue_codes=["RESEARCH_OBJECT_MISMATCH"] if retry else [],
                retry_feedback=["Use owner/method-a exactly."] if retry else [],
                retry_required=retry,
            )

        def choose_best(self, candidates, context, *, artifacts):
            raise AssertionError("targeted repair should pass")

    stages = RepairStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, stages)
        pipeline.outline_finalizer = RepairFinalizer()
        await pipeline.generate("t1")

    assert stages.plan_attempts == [1]
    assert stages.repairs == [
        (["RESEARCH_OBJECT_MISMATCH"], ["Use owner/method-a exactly."])
    ]
    assert stages.call_counts["outline"] == 1
    assert stages.call_counts["outline_repair"] == 1


@pytest.mark.asyncio
async def test_outline_missing_claim_plan_uses_targeted_repair(engine):
    class ClaimRepairStages(FakeStages):
        def __init__(self):
            super().__init__()
            self.plan_attempts = 0
            self.repair_issue_codes: list[list[str]] = []

        async def plan_outline(self, context, artifact_summaries):
            self._called("outline")
            self.plan_attempts += 1
            return _outline(required_claim_ids=[])

        async def repair_outline(
            self,
            outline,
            context,
            artifact_summaries,
            *,
            blocking_issue_codes,
            retry_feedback,
        ):
            self._called("outline_repair")
            self.repair_issue_codes.append(list(blocking_issue_codes))
            claim_id = next(
                claim["id"]
                for artifact in artifact_summaries
                for claim in artifact.get("claims", [])
                if claim.get("label") != "pending"
                and claim.get("evidence_ids")
                and claim.get("id")
            )
            repaired = outline.model_copy(deep=True)
            for chapter in repaired.chapter_plans:
                chapter.required_claim_ids = [claim_id]
            return repaired

    stages = ClaimRepairStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        snapshot = await _pipeline(session, stages).generate("t1")

    assert snapshot.reader_ready is True
    assert stages.plan_attempts == 1
    assert stages.call_counts["outline_repair"] == 1
    assert stages.repair_issue_codes == [["CHAPTER_REQUIRED_CLAIM_MISSING"]]


@pytest.mark.asyncio
async def test_outline_claim_free_artifact_scope_uses_full_replan(engine):
    class SourceScopeStages(FakeStages):
        def __init__(self):
            super().__init__()
            self.plan_attempts = 0

        async def plan_outline(self, context, artifact_summaries, **kwargs):
            self.plan_attempts += 1
            candidate = await super().plan_outline(context, artifact_summaries)
            if self.plan_attempts == 1:
                claim_free_type = next(
                    ArtifactType(item["artifact_type"])
                    for item in artifact_summaries
                    if not item.get("claims")
                )
                candidate = candidate.model_copy(deep=True)
                for chapter in candidate.chapter_plans:
                    chapter.allowed_artifact_types = [claim_free_type]
                    chapter.required_claim_ids = []
            return candidate

        async def repair_outline(self, *args, **kwargs):
            raise AssertionError("claim-free artifact scope requires full re-plan")

    stages = SourceScopeStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        snapshot = await _pipeline(session, stages).generate("t1")

    assert snapshot.reader_ready is True
    assert stages.plan_attempts == 2
    assert stages.call_counts["outline_repair"] == 0


@pytest.mark.asyncio
async def test_outline_uses_next_bounded_attempt_after_schema_contract_failure(engine):
    class SchemaOnceStages(FakeStages):
        def __init__(self):
            super().__init__()
            self.outline_inputs = []

        async def plan_outline(
            self,
            context,
            artifact_summaries,
            *,
            attempt=1,
            retry_feedback=None,
        ):
            self.outline_inputs.append((attempt, list(retry_feedback or [])))
            if attempt == 1:
                error = ReaderReportStageError(
                    "Reader-report output does not match the required schema."
                )
                error.schema_validation_errors = (
                    {"location": ["chapter_plans"], "type": "missing"},
                )
                raise error
            return await super().plan_outline(context, artifact_summaries)

    stages = SchemaOnceStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        snapshot = await _pipeline(session, stages).generate("t1")

    assert snapshot.reader_ready is True
    assert stages.outline_inputs[0] == (1, [])
    assert stages.outline_inputs[1][0] == 2
    assert any("JSON/schema" in item for item in stages.outline_inputs[1][1])


@pytest.mark.asyncio
async def test_nonblocking_reader_validation_issue_is_persisted_in_quality_evaluation(
    engine,
):
    class WarningValidator(_PassValidator):
        def validate(self, **kwargs):
            return [
                ValidationIssue(
                    code="PEDAGOGY_REVIEW_WARNING",
                    message="A teaching transition could be clearer.",
                    blocking=False,
                    section_key="research_landscape",
                )
            ]

    stages = FakeStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        snapshot = await _pipeline(
            session,
            stages,
            validator=WarningValidator(),
        ).generate("t1")
        evaluation = ReportQualityEvaluationRepository(
            session
        ).get_for_snapshot(snapshot.id)
    assert {
        issue.code for issue in evaluation.non_blocking_issues
    } >= {"PEDAGOGY_REVIEW_WARNING"}
    assert "PEDAGOGY_REVIEW_WARNING" not in {
        issue.code for issue in evaluation.blocking_issues
    }


@pytest.mark.asyncio
async def test_unlocated_grounding_issue_keeps_the_previous_draft(engine):
    class GroundingStages(FakeStages):
        def __init__(self):
            super().__init__()
            self.revisions = []
            self.previous_drafts = []
            self.grounding_calls = 0

        async def write_section(
            self,
            outline,
            packet,
            *,
            revision=None,
            previous_draft=None,
        ):
            if revision is not None:
                self.revisions.append(revision)
                self.previous_drafts.append(previous_draft)
            return await super().write_section(
                outline,
                packet,
                revision=revision,
            )

        async def review_grounding(self, payload):
            self.grounding_calls += 1
            if self.grounding_calls == 1:
                return GroundingReview(
                    status="needs_revision",
                    summary="One section needs evidence-bound revision.",
                    issues=[
                        GroundingReviewIssue(
                            issue_code="SOURCE_SCOPE_MISMATCH",
                            severity="warning",
                            section_key="problem_framing",
                            paragraph_anchor=None,
                            claim_id=None,
                            revision_instruction=(
                                "Narrow the sentence to the supplied evidence scope."
                            ),
                            message="The prose is broader than its evidence.",
                            evidence_ids=["e1"],
                        )
                    ],
                )
            return await super().review_grounding(payload)

    stages = GroundingStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        snapshot = await _pipeline(session, stages).generate("t1")
        stage_names = {
            row.stage_name
            for row in session.exec(select(ReportGenerationStageTable)).all()
        }
    section = next(item for item in snapshot.sections if item.key == "problem_framing")
    assert stages.revisions == []
    assert stages.previous_drafts == []
    assert stages.call_counts["section:problem_framing"] == 1
    assert "section_grounding_regeneration" not in stage_names
    assert r"problem\_framing lead" in section.markdown
    assert "regenerated" not in section.markdown


@pytest.mark.asyncio
async def test_post_edit_grounding_gets_one_bounded_section_rewrite_and_final_review(
    engine,
):
    class PostEditGroundingStages(FakeStages):
        def __init__(self):
            super().__init__()
            self.grounding_calls = 0
            self.grounding_payload_sections = []
            self.revisions = []
            self.previous_drafts = []

        async def write_section(
            self,
            outline,
            packet,
            *,
            revision=None,
            previous_draft=None,
        ):
            if revision is not None:
                self.revisions.append(revision)
                self.previous_drafts.append(previous_draft)
            return await super().write_section(
                outline,
                packet,
                revision=revision,
            )

        async def review_grounding(self, payload):
            self.grounding_calls += 1
            self.grounding_payload_sections.append(
                [item["section_key"] for item in payload["drafts"]]
            )
            if self.grounding_calls == 2:
                return GroundingReview(
                    review_stage="post_edit",
                    status="needs_revision",
                    summary="One edited sentence remains outside its source.",
                    binding_assessments=[
                        GroundingBindingAssessment(
                            section_key="conclusion",
                            location={
                                "field": "paragraph",
                                "paragraph_anchor": "conclusion-p1",
                                "sentence_index": 0,
                            },
                            sentence_hash="sha256:" + "a" * 64,
                            claim_id="claim-e1",
                            evidence_ids=["e1"],
                            relationship="support",
                            status="unsupported",
                            rationale=(
                                "The sentence changes the evidence relationship."
                            ),
                        )
                    ],
                )
            return await super().review_grounding(payload)

    stages = PostEditGroundingStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        await _pipeline(session, stages).generate("t1")
        stage_names = {
            row.stage_name
            for row in session.exec(select(ReportGenerationStageTable)).all()
        }

    assert stages.grounding_calls == 3
    assert len(stages.revisions) == 1
    assert stages.revisions[0].target_section == "conclusion"
    assert "UNSUPPORTED_BINDING" in stages.revisions[0].feedback
    assert "field=paragraph" in stages.revisions[0].feedback
    assert "changes the evidence relationship" in stages.revisions[0].feedback
    assert stages.previous_drafts[0].section_key == "conclusion"
    assert stages.grounding_payload_sections[2] == ["conclusion"]
    assert "section_post_edit_grounding_regeneration" in stage_names
    assert "grounding_review_final" in stage_names


def test_final_grounding_merge_reuses_only_unchanged_section_judgments() -> None:
    shared = {
        "location": {
            "field": "paragraph",
            "paragraph_anchor": "p1",
            "sentence_index": 0,
        },
        "sentence_hash": "sha256:" + "a" * 64,
        "claim_id": "claim-e1",
        "evidence_ids": ["e1"],
        "relationship": "support",
        "rationale": "Bounded fixture.",
    }
    previous = GroundingReview(
        review_stage="post_edit",
        status="needs_revision",
        summary="Conclusion needs revision.",
        binding_assessments=[
            GroundingBindingAssessment(
                section_key="problem_framing",
                status="supported",
                **shared,
            ),
            GroundingBindingAssessment(
                section_key="conclusion",
                status="unsupported",
                **shared,
            ),
        ],
    )
    refreshed = GroundingReview(
        review_stage="post_edit",
        status="pass",
        summary="Changed conclusion now passes.",
        binding_assessments=[
            GroundingBindingAssessment(
                section_key="conclusion",
                status="supported",
                **shared,
            )
        ],
    )
    drafts = {key: _draft(key) for key in CANONICAL_SECTION_KEYS}

    merged = _merge_grounding_reviews(
        previous,
        refreshed,
        drafts=drafts,
        refreshed_sections=["conclusion"],
    )

    assert merged.status == "pass"
    assert [item.section_key for item in merged.binding_assessments] == [
        "problem_framing",
        "conclusion",
    ]
    assert merged.draft_fingerprint == narrative_report_fingerprint(
        list(drafts.values())
    )


@pytest.mark.asyncio
async def test_unlocated_pedagogy_issue_keeps_the_previous_draft(engine):
    class PedagogyStages(FakeStages):
        def __init__(self):
            super().__init__()
            self.revisions = []

        async def write_section(self, outline, packet, *, revision=None):
            if revision is not None:
                self.revisions.append(revision)
            return await super().write_section(
                outline,
                packet,
                revision=revision,
            )

        async def review_pedagogy(self, payload):
            self._called("pedagogy")
            return PedagogyReview(
                status="needs_revision",
                summary="One explanation needs a clearer bridge.",
                issues=[
                    {
                        "issue_code": "MISSING_CONCEPT_BRIDGE",
                        "severity": "critical",
                        "section_key": "method_comparison",
                        "paragraph_anchor": None,
                        "revision_instruction": (
                            "Explain the comparison bridge without adding claims."
                        ),
                        "message": "The transition skips a prerequisite concept.",
                    }
                ],
            )

    class PedagogyValidator(_PassValidator):
        def validate_pedagogy(self, review, drafts):
            return [
                ValidationIssue(
                    code="MISSING_CONCEPT_BRIDGE",
                    message="Regenerate the method comparison explanation.",
                    blocking=False,
                    section_key="method_comparison",
                    regeneration_target="method_comparison",
                )
            ]

    stages = PedagogyStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        snapshot = await _pipeline(
            session,
            stages,
            validator=PedagogyValidator(),
        ).generate("t1")
        stage_names = {
            row.stage_name
            for row in session.exec(select(ReportGenerationStageTable)).all()
        }
    section = next(item for item in snapshot.sections if item.key == "method_comparison")
    assert stages.revisions == []
    assert stages.call_counts["section:method_comparison"] == 1
    assert "section_pedagogy_regeneration" not in stage_names
    assert r"method\_comparison lead" in section.markdown
    assert "regenerated" not in section.markdown


@pytest.mark.asyncio
async def test_pipeline_default_validator_accepts_a_fully_bound_reader_report(engine):
    from .test_artifact_validation import _context
    from .test_reader_report_validation import _valid_inputs

    inputs = _valid_inputs()
    context = _context().model_copy(
        update={
            "evidence_items": inputs["evidence_items"],
            "plan_version": 1,
            "plan_approved": True,
        }
    )
    source = context.source_fingerprint()
    artifacts = {
        kind: artifact.model_copy(
            update={
                "provenance": artifact.provenance.model_copy(
                    update={"source_fingerprint": source}
                )
            }
        )
        for kind, artifact in inputs["artifacts"].items()
    }

    class FixtureStages(FakeStages):
        async def plan_outline(self, context, artifact_summaries, **kwargs):
            self._called("outline")
            return inputs["outline"]

        async def write_section(self, outline, packet, *, revision=None):
            self._called(f"section:{packet.section_key}")
            return next(
                draft
                for draft in inputs["drafts"]
                if draft.section_key == packet.section_key
            )

        async def review_grounding(self, payload):
            self._called("grounding")
            return inputs["reviews"][0].model_copy(
                update={"review_stage": payload["review_stage"]}
            )

        async def review_pedagogy(self, payload):
            self._called("pedagogy")
            return inputs["reviews"][1]

        async def edit(self, outline, drafts):
            self._called("editor")
            return GlobalEditResult(
                edited_section_drafts=inputs["edited_drafts"],
                change_summary="Retained all approved bindings.",
            )

    class FixturePackets:
        def build(self, **kwargs):
            return SectionEvidencePacketBuilder().build(**kwargs)

    class PassingFinalizer:
        def finalize(self, outline, context, *, artifacts):
            return OutlineFinalizationResult(
                outline=outline,
                score=100,
                retry_required=False,
            )

        def choose_best(self, candidates, context, *, artifacts):
            raise AssertionError("first candidate should pass")

    with Session(engine) as session:
        snapshot = await ReaderReadyReportPipeline(
            session,
            context=context,
            artifacts=artifacts,
            operation_key="t1:reader-ready:real-validator",
            stages=FixtureStages(),
            packet_builder=FixturePackets(),
            outline_finalizer=PassingFinalizer(),
        ).generate("t1")
    assert snapshot.reader_ready is True


def _critical_grounding_fixture(resolution_mode: str):
    from .test_artifact_validation import _context
    from .test_reader_report_validation import (
        _supported_binding_assessments,
        _sync_section_sentences,
        _valid_inputs,
    )

    inputs = _valid_inputs()
    context = _context().model_copy(
        update={
            "evidence_items": inputs["evidence_items"],
            "plan_version": 1,
            "plan_approved": True,
        }
    )
    source = context.source_fingerprint()
    artifacts = {
        kind: artifact.model_copy(
            update={
                "provenance": artifact.provenance.model_copy(
                    update={"source_fingerprint": source}
                )
            }
        )
        for kind, artifact in inputs["artifacts"].items()
    }
    critical = GroundingReviewIssue(
        issue_code="UNSUPPORTED_CLAIM",
        severity=ReviewSeverity.CRITICAL,
        section_key="conclusion",
        paragraph_anchor="p-conclusion",
        claim_id="source-e1",
        revision_instruction="Regenerate the section with exact support.",
        message="The conclusion overstates the available support.",
        evidence_ids=["e1"],
        issue_fingerprint="sha256:" + "f" * 64,
    )

    class CriticalStages(FakeStages):
        def __init__(self):
            super().__init__()
            self.post_allowed: list[str] = []

        async def plan_outline(self, context, artifact_summaries, **kwargs):
            self._called("outline")
            return inputs["outline"]

        async def write_section(self, outline, packet, *, revision=None):
            self._called(f"section:{packet.section_key}")
            draft = next(
                draft
                for draft in inputs["drafts"]
                if draft.section_key == packet.section_key
            )
            if revision is not None and packet.section_key == "conclusion":
                draft = draft.model_copy(deep=True)
                draft.limitations[0] = draft.paragraphs[0].text
                _sync_section_sentences(draft)
            return draft

        async def review_grounding(self, payload):
            self._called("grounding")
            if payload["review_stage"] == "pre_edit":
                drafts = [
                    NarrativeSectionDraft.model_validate(item)
                    for item in payload["drafts"]
                ]
                return GroundingReview(
                    review_stage="pre_edit",
                    status="needs_revision",
                    summary="One critical issue requires targeted regeneration.",
                    issues=[critical],
                    draft_fingerprint=narrative_report_fingerprint(drafts),
                )
            self.post_allowed = list(
                payload["allowed_resolution_fingerprints"]
            )
            if resolution_mode == "canonical":
                resolved = self.post_allowed
            elif resolution_mode == "forged":
                resolved = [critical.issue_fingerprint]
            else:
                resolved = []
            drafts = [
                NarrativeSectionDraft.model_validate(item)
                for item in payload["drafts"]
            ]
            return inputs["reviews"][0].model_copy(
                update={
                    "review_stage": "post_edit",
                    "resolved_issue_fingerprints": resolved,
                    "draft_fingerprint": narrative_report_fingerprint(drafts),
                    "reviewed_sentence_hashes": [
                        narrative_sentence_hash(annotation.text)
                        for draft in drafts
                        for annotation in draft.sentence_annotations
                    ],
                    "binding_assessments": _supported_binding_assessments(
                        drafts
                    ),
                }
            )

        async def review_pedagogy(self, payload):
            self._called("pedagogy")
            return inputs["reviews"][1]

        async def edit(self, outline, drafts):
            self._called("editor")
            return GlobalEditResult(
                edited_section_drafts=list(drafts),
                change_summary="Retained exact evidence bindings.",
            )

    class FixturePackets:
        def build(self, **kwargs):
            return SectionEvidencePacketBuilder().build(**kwargs)

    class PassingFinalizer:
        def finalize(self, outline, context, *, artifacts):
            return OutlineFinalizationResult(
                outline=outline,
                score=100,
                retry_required=False,
            )

        def choose_best(self, candidates, context, *, artifacts):
            raise AssertionError("first candidate should pass")

    stages = CriticalStages()
    return (
        context,
        artifacts,
        stages,
        FixturePackets(),
        PassingFinalizer(),
        critical,
    )


@pytest.mark.asyncio
async def test_critical_regeneration_resolves_with_server_canonical_fingerprint(
    engine,
):
    context, artifacts, stages, packets, finalizer, critical = (
        _critical_grounding_fixture("canonical")
    )
    with Session(engine) as session:
        pipeline = ReaderReadyReportPipeline(
            session,
            context=context,
            artifacts=artifacts,
            operation_key="t1:reader-ready:critical-canonical",
            stages=stages,
            packet_builder=packets,
            outline_finalizer=finalizer,
        )
        snapshot = await pipeline.generate("t1")
        pre = session.exec(
            select(ReportGenerationStageTable).where(
                ReportGenerationStageTable.stage_name == "grounding_review"
            )
        ).one()
    pre_review = GroundingReview.model_validate(pre.structured_output)
    expected = canonical_grounding_issue_fingerprint(
        critical,
        draft_fingerprint=pre_review.draft_fingerprint,
    )
    assert stages.post_allowed == [expected]
    assert stages.call_counts["section:conclusion"] == 2
    assert snapshot.reader_ready is True


@pytest.mark.asyncio
@pytest.mark.parametrize("resolution_mode", ["forged", "unresolved"])
async def test_critical_regeneration_rejects_noncanonical_resolution(
    engine,
    resolution_mode,
):
    context, artifacts, stages, packets, finalizer, _ = (
        _critical_grounding_fixture(resolution_mode)
    )
    with Session(engine) as session:
        pipeline = ReaderReadyReportPipeline(
            session,
            context=context,
            artifacts=artifacts,
            operation_key=f"t1:reader-ready:critical-{resolution_mode}",
            stages=stages,
            packet_builder=packets,
            outline_finalizer=finalizer,
        )
        with pytest.raises(
            ReaderReportPipelineError,
            match="deterministic validation is blocked",
        ):
            await pipeline.generate("t1")
        assert ReportSnapshotRepository(session).get_latest("t1") is None


@pytest.mark.asyncio
async def test_append_snapshot_reuses_completed_winner_across_real_sessions(
    engine,
    monkeypatch,
):
    stages = FakeStages()
    with Session(engine) as winner_session:
        _seed_approved_context(winner_session)
        winner = await _pipeline(winner_session, stages).generate("t1")
        winner_evaluation = ReportQualityEvaluationRepository(
            winner_session
        ).get_for_snapshot(winner.id)

    with Session(engine) as contender_session:
        context = ReportContextService(contender_session).build("t1")
        artifacts = ResearchArtifactRepository(
            contender_session
        ).list_latest_set("t1")

        class NeverRender:
            def render(self, **kwargs):
                raise AssertionError(
                    "a contender must reuse the completed winner snapshot"
                )

        contender = ReaderReadyReportPipeline(
            contender_session,
            context=context,
            artifacts=artifacts,
            operation_key="t1:reader-ready:test",
            stages=stages,
            validator=_PassValidator(),
            renderer=NeverRender(),
        )
        original_find = contender.stage_repo.find_reusable

        def stale_append_only(**boundary):
            if boundary["stage_name"] == "append_snapshot":
                return None
            return original_find(**boundary)

        monkeypatch.setattr(
            contender.stage_repo,
            "find_reusable",
            stale_append_only,
        )
        reused = await contender.generate("t1")
        reused_evaluation = ReportQualityEvaluationRepository(
            contender_session
        ).get_for_snapshot(reused.id)

    assert reused.id == winner.id
    assert reused_evaluation.id == winner_evaluation.id


@pytest.mark.asyncio
async def test_snapshot_writes_shadow_evidence_ledger(engine, caplog, monkeypatch):
    from mo_api.config import get_settings
    from mo_api.storage.report_ledger_repository import ReportLedgerRepository

    monkeypatch.setattr(get_settings(), "report_evidence_gate_mode", "shadow")
    stages = FakeStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session)
        with caplog.at_level("INFO", logger="mo_api.services.reader_report_pipeline"):
            snapshot = await _pipeline(session, stages).generate("t1")
    assert snapshot.reader_ready is True
    # This fixture is already quality-blocked; publication_level records that gate.
    assert snapshot.status == ReportSnapshotStatus.BLOCKED
    assert snapshot.publication_level == "blocked"
    assert snapshot.gap_summary is not None
    assert snapshot.gap_summary.claims > 0
    with Session(engine) as session:
        claims = ReportLedgerRepository(session).list_claims(snapshot.id)
        links = ReportLedgerRepository(session).list_links(snapshot.id)
    assert claims, "every narrative snapshot gets ledger claims"
    assert {row.snapshot_id for row in claims} == {snapshot.id}
    assert all(link.stance in {"supports", "neutral", "unverified"} for link in links)
    assert any("REPORT_EVIDENCE_LEDGER " in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_evidence_ledger_failure_never_blocks_snapshot(engine, monkeypatch, caplog):
    import mo_api.services.evidence_ledger as ledger
    from mo_api.config import get_settings

    monkeypatch.setattr(get_settings(), "report_evidence_gate_mode", "shadow")

    def boom(*_args, **_kwargs):
        raise RuntimeError("ledger down")

    monkeypatch.setattr(ledger, "extract_claims", boom)
    stages = FakeStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session)
        snapshot = await _pipeline(session, stages).generate("t1")
    assert snapshot.reader_ready is True
    assert snapshot.gap_summary is None
    assert any("REPORT_EVIDENCE_LEDGER_SKIPPED" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_evidence_ledger_legacy_writes_nothing(engine, monkeypatch):
    from mo_api.config import get_settings
    from mo_api.storage.report_ledger_repository import ReportLedgerRepository

    monkeypatch.setattr(get_settings(), "report_evidence_gate_mode", "legacy")
    stages = FakeStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session)
        snapshot = await _pipeline(session, stages).generate("t1")
    with Session(engine) as session:
        assert ReportLedgerRepository(session).list_claims(snapshot.id) == []


@pytest.mark.asyncio
async def test_llm_stance_judge_runs_as_cached_stage(engine, monkeypatch):
    import mo_api.services.claim_stance as stance
    from mo_api.config import get_settings
    from mo_api.models.reader_report import ClaimStanceResponse

    monkeypatch.setattr(get_settings(), "report_evidence_gate_mode", "shadow")
    monkeypatch.setattr(get_settings(), "report_claim_stance_judge", "llm")
    # FakeStages drafts carry no anchors, so force one synthetic pair.
    monkeypatch.setattr(stance, "stance_pairs", lambda *a, **k: [{
        "pair_index": 0, "claim_key": "conclusion:000000000000", "evidence_id": "e1",
        "support_claim_id": "c1", "claim": "claim text", "evidence": "evidence text",
    }])
    seen: list[dict] = []

    class StanceStages(FakeStages):
        async def judge_claim_stance(self, payload):
            seen.append(payload)
            return ClaimStanceResponse.model_validate(
                {"judgments": [{"pair_index": 0, "label": "supports", "confidence": 0.9}]}
            )

    stages = StanceStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session)
        snapshot = await _pipeline(session, stages).generate("t1")
    assert snapshot.reader_ready is True
    assert seen == [{"pairs": [{"pair_index": 0, "claim": "claim text", "evidence": "evidence text"}]}]
    with Session(engine) as session:
        stage_names = {row.stage_name for row in session.exec(select(ReportGenerationStageTable)).all()}
    assert "claim_stance_check" in stage_names


@pytest.mark.asyncio
async def test_llm_stance_judge_failure_never_blocks(engine, monkeypatch, caplog):
    from mo_api.config import get_settings

    monkeypatch.setattr(get_settings(), "report_evidence_gate_mode", "shadow")
    monkeypatch.setattr(get_settings(), "report_claim_stance_judge", "llm")
    import mo_api.services.claim_stance as stance

    monkeypatch.setattr(stance, "stance_pairs", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    stages = FakeStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session)
        snapshot = await _pipeline(session, stages).generate("t1")
    assert snapshot.reader_ready is True
    assert any("CLAIM_STANCE_SKIPPED" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_method_table_fill_runs_as_cached_stage(engine, monkeypatch):
    import json

    from mo_api.config import get_settings
    from mo_api.services.method_comparison_fill import TableFillResponse

    monkeypatch.setattr(get_settings(), "report_method_comparison_table", "on")
    seen: list[dict] = []

    class TableStages(FakeStages):
        async def fill_method_comparison_table(self, payload):
            seen.append(payload)
            return TableFillResponse()

    stages = TableStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, stages)
        first = await pipeline.generate("t1")
        second = await pipeline.generate("t1")
    assert first.reader_ready is True and second.reader_ready is True
    assert len(seen) == 1
    blob = json.dumps(seen[0], ensure_ascii=False)
    assert "evidence_id" not in blob
    assert "e1" not in blob and "r1" not in blob
    with Session(engine) as session:
        stage_names = {row.stage_name for row in session.exec(select(ReportGenerationStageTable)).all()}
    assert "method_comparison_table_fill" in stage_names


@pytest.mark.asyncio
async def test_method_table_fill_failure_never_blocks(engine, monkeypatch):
    from mo_api.config import get_settings

    monkeypatch.setattr(get_settings(), "report_method_comparison_table", "on")

    class BoomStages(FakeStages):
        async def fill_method_comparison_table(self, payload):
            raise RuntimeError("table fill down")

    stages = BoomStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session)
        snapshot = await _pipeline(session, stages).generate("t1")
        evaluation = ReportQualityEvaluationRepository(session).get_for_snapshot(snapshot.id)
    assert snapshot.reader_ready is True
    assert "METHOD_TABLE_FILL_SKIPPED" in {issue.code for issue in evaluation.non_blocking_issues}
    assert "METHOD_TABLE_FILL_SKIPPED" not in {issue.code for issue in evaluation.blocking_issues}


@pytest.mark.asyncio
async def test_method_table_fill_off_is_not_called(engine, monkeypatch):
    from mo_api.config import get_settings
    from mo_api.services.method_comparison_fill import TableFillResponse

    monkeypatch.setattr(get_settings(), "report_method_comparison_table", "off")

    class TableStages(FakeStages):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.fill_calls = 0

        async def fill_method_comparison_table(self, payload):
            self.fill_calls += 1
            return TableFillResponse()

    stages = TableStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session)
        snapshot = await _pipeline(session, stages).generate("t1")
    assert snapshot.reader_ready is True
    assert stages.fill_calls == 0


@pytest.mark.asyncio
async def test_method_table_feeds_decision_path(engine, monkeypatch):
    from mo_api.config import get_settings
    from mo_api.services.method_comparison_fill import TableFillResponse

    monkeypatch.setattr(get_settings(), "report_method_comparison_table", "on")

    class TableStages(FakeStages):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.decision_relationships = None

        async def fill_method_comparison_table(self, payload):
            ref = payload["evidence"][0]["ref"]
            return TableFillResponse.model_validate({
                "scenarios": [{
                    "scenario": "需要可复现实现",
                    "row_indexes": [0],
                    "basis_columns": ["code_availability"],
                    "rationale": "这一行有服务器确认的代码。",
                    "evidence_refs": [ref],
                }],
            })

        async def write_section(self, outline, packet, *, revision=None):
            if packet.section_key == "decision_path":
                self.decision_relationships = list(packet.support_relationships)
            return await FakeStages.write_section(self, outline, packet, revision=revision)

    stages = TableStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session)
        snapshot = await _pipeline(session, stages).generate("t1")
        evaluation = ReportQualityEvaluationRepository(session).get_for_snapshot(snapshot.id)
    assert snapshot.reader_ready is True
    assert stages.decision_relationships is not None
    assert any(item.controls_decision is True for item in stages.decision_relationships)
    assert "METHOD_TABLE_SCENARIO_UNUSED" in {
        issue.code for issue in evaluation.non_blocking_issues
    }


@pytest.mark.asyncio
async def test_method_table_claims_in_ledger(engine, monkeypatch, caplog):
    import re

    import mo_api.services.claim_stance as claim_stance
    from mo_api.config import get_settings
    from mo_api.models.reader_report import ClaimStanceResponse
    from mo_api.services.method_comparison_fill import TableFillResponse
    from mo_api.services.method_comparison_ledger import table_claims
    from mo_api.storage.report_ledger_repository import ReportLedgerRepository

    monkeypatch.setattr(get_settings(), "report_evidence_gate_mode", "shadow")
    monkeypatch.setattr(get_settings(), "report_method_comparison_table", "on")
    monkeypatch.setattr(get_settings(), "report_claim_stance_judge", "llm")
    seen_pairs: list[list[dict]] = []
    real_pairs = claim_stance.stance_pairs

    def spy(claims, links, evidence_text, **kwargs):
        pairs = real_pairs(claims, links, evidence_text, **kwargs)
        seen_pairs.append(pairs)
        return pairs

    monkeypatch.setattr(claim_stance, "stance_pairs", spy)

    class TableStages(FakeStages):
        async def fill_method_comparison_table(self, payload):
            ref = payload["evidence"][0]["ref"]
            return TableFillResponse.model_validate({
                "cells": [{
                    "row_index": 0,
                    "column": "core_idea",
                    "value": "检索后生成",
                    "status": "filled",
                    "evidence_refs": [ref],
                }],
                "scenarios": [{
                    "scenario": "需要可复现实现",
                    "row_indexes": [0],
                    "basis_columns": ["core_idea"],
                    "rationale": "核心思路有证据。",
                    "evidence_refs": [ref],
                }],
            })

        async def judge_claim_stance(self, payload):
            return ClaimStanceResponse(judgments=[])

    stages = TableStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, stages)
        with caplog.at_level("INFO", logger="mo_api.services.reader_report_pipeline"):
            snapshot = await pipeline.generate("t1")
        expected_claims, _links = table_claims(pipeline._comparison_table)
    assert expected_claims
    message = next(
        record.getMessage()
        for record in caplog.records
        if "REPORT_EVIDENCE_LEDGER " in record.getMessage()
    )
    logged = int(re.search(r"claims=(\d+)", message).group(1))
    with Session(engine) as session:
        stored = ReportLedgerRepository(session).list_claims(snapshot.id)
    stored_by_key = {row.claim_key: row for row in stored}
    assert {claim.claim_key for claim in expected_claims} <= set(stored_by_key)
    assert logged == len(stored)
    for claim in expected_claims:
        row = stored_by_key[claim.claim_key]
        assert row.kind == claim.kind
        assert row.section_key == "method_comparison"
        assert row.criticality == claim.criticality
    critical_table_keys = {
        claim.claim_key
        for claim in expected_claims
        if claim.criticality == "critical" and claim.kind == "table_scenario"
    }
    assert critical_table_keys
    assert seen_pairs
    assert critical_table_keys <= {pair["claim_key"] for pair in seen_pairs[0]}


class _AnchorValidator(_PassValidator):
    def validate(self, **kwargs):
        return [
            ValidationIssue(
                code="NARRATIVE_CLAIM_ANCHOR_INVALID",
                message="Narrative claim anchor does not match the current claim.",
                blocking=True,
                section_key="conclusion",
            )
        ]


def _enforce(monkeypatch) -> None:
    from mo_api.config import get_settings

    monkeypatch.setattr(get_settings(), "report_evidence_gate_mode", "enforce")


def _gap_claims(drafts, critical_claim_ids=()):
    """Two non-critical gaps among ten claims. Critical claims are supported."""
    from mo_api.services.evidence_ledger import LedgerClaim, LedgerLink

    claims: list[LedgerClaim] = []
    links: list[LedgerLink] = []
    critical = LedgerClaim(
        claim_key="conclusion:000000000001",
        section_key="conclusion",
        sentence_id="000000000001",
        block_id="lead",
        ordinal=0,
        text="critical supported",
        text_hash="sha256:" + "1" * 64,
        kind="claim",
        criticality="critical",
        support_claim_ids=(),
    )
    claims.append(critical)
    links.append(LedgerLink(
        claim_key=critical.claim_key,
        evidence_id="e1",
        support_claim_id=critical.claim_key,
        relationship="support",
        stance="supports",
    ))
    for index in range(1, 10):
        claim = LedgerClaim(
            claim_key=f"problem_framing:{index:012d}",
            section_key="problem_framing",
            sentence_id=f"{index:012d}",
            block_id="lead",
            ordinal=index,
            text=f"gap {index}",
            text_hash="sha256:" + f"{index % 10}" * 64,
            kind="claim",
            criticality="non_critical",
            support_claim_ids=(),
        )
        claims.append(claim)
        if index > 2:
            links.append(LedgerLink(
                claim_key=claim.claim_key,
                evidence_id="e1",
                support_claim_id=claim.claim_key,
                relationship="support",
                stance="supports",
            ))
    return claims, links


@pytest.mark.asyncio
async def test_shadow_gate_still_blocks_location_codes(engine):
    stages = FakeStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, stages, validator=_AnchorValidator())
        with pytest.raises(ReaderReportPipelineError, match="Reader-ready deterministic validation is blocked"):
            await pipeline.generate("t1")


@pytest.mark.asyncio
async def test_enforce_publishes_when_ledger_supports_location_codes(engine, monkeypatch, caplog):
    import mo_api.services.evidence_ledger as ledger

    _enforce(monkeypatch)
    monkeypatch.setattr(ledger, "claim_verdict", lambda _links: "supported")
    stages = FakeStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, stages, validator=_AnchorValidator())
        with caplog.at_level("INFO", logger="mo_api.services.reader_report_pipeline"):
            snapshot = await pipeline.generate("t1")
        evaluation = ReportQualityEvaluationRepository(session).get_for_snapshot(snapshot.id)
    assert any(
        "REPORT_EVIDENCE_GATE " in record.getMessage() and "publish=True" in record.getMessage() and "level=reader_ready" in record.getMessage()
        for record in caplog.records
    )
    assert "NARRATIVE_CLAIM_ANCHOR_INVALID" not in set(evaluation.blocking_issue_codes)
    assert "NARRATIVE_CLAIM_ANCHOR_INVALID" in {issue.code for issue in evaluation.non_blocking_issues}
    # This seed's quality gate still blocks on artifact rules outside the ledger.
    # The publication override applies only when the evaluation is not blocked.
    assert {"REPRODUCTION_RUN_LOG_REQUIRED", "DECISION_FIELD_REQUIRED"} <= set(evaluation.blocking_issue_codes)
    assert snapshot.status == ReportSnapshotStatus.BLOCKED
    assert snapshot.publication_level == "blocked"
    assert snapshot.gap_summary is not None
    assert snapshot.gap_summary.ledger_level == "reader_ready"


@pytest.mark.asyncio
async def test_enforce_blocks_critical_claim_that_is_insufficient(engine, monkeypatch):
    _enforce(monkeypatch)
    stages = FakeStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, stages)
        with pytest.raises(ReaderReportPipelineError, match="evidence ledger gate is blocked") as caught:
            await pipeline.generate("t1")
    assert "EVIDENCE_LEDGER_CRITICAL_UNSUPPORTED" in caught.value.failure.issue_codes


@pytest.mark.asyncio
async def test_enforce_blocks_critical_table_claim_that_is_insufficient(engine, monkeypatch):
    import mo_api.services.evidence_ledger as ledger
    from mo_api.config import get_settings
    from mo_api.services.method_comparison_fill import TableFillResponse

    _enforce(monkeypatch)
    monkeypatch.setattr(get_settings(), "report_method_comparison_table", "on")
    monkeypatch.setattr(ledger, "extract_claims", lambda *args, **kwargs: ([], []))

    class TableStages(FakeStages):
        async def fill_method_comparison_table(self, payload):
            return TableFillResponse.model_validate({
                "cells": [{
                    "row_index": 0,
                    "column": "metric_accuracy",
                    "value": "",
                    "status": "gap",
                }],
            })

    stages = TableStages(engine=engine)
    seen: list[list] = []
    import mo_api.services.evidence_gate as gate

    real = gate.decide_publication

    def spy(blocking_codes, claims, verdicts, **kwargs):
        seen.append(list(claims))
        return real(blocking_codes, claims, verdicts, **kwargs)

    monkeypatch.setattr(gate, "decide_publication", spy)
    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, stages)
        with pytest.raises(ReaderReportPipelineError, match="evidence ledger gate is blocked") as caught:
            await pipeline.generate("t1")
    assert "EVIDENCE_LEDGER_CRITICAL_UNSUPPORTED" in caught.value.failure.issue_codes
    assert seen
    assert any(
        claim.kind == "table_cell" and claim.criticality == "critical" and claim.section_key == "method_comparison"
        for claim in seen[0]
    )


@pytest.mark.asyncio
async def test_enforce_still_blocks_integrity_codes(engine, monkeypatch):
    _enforce(monkeypatch)

    class IntegrityValidator(_PassValidator):
        def validate(self, **kwargs):
            return [
                ValidationIssue(
                    code="EVIDENCE_TASK_MISMATCH",
                    message="Referenced evidence belongs to another task.",
                    blocking=True,
                )
            ]

    stages = FakeStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, stages, validator=IntegrityValidator())
        with pytest.raises(ReaderReportPipelineError, match="evidence ledger gate is blocked") as caught:
            await pipeline.generate("t1")
    assert "EVIDENCE_TASK_MISMATCH" in caught.value.failure.issue_codes


@pytest.mark.asyncio
async def test_enforce_publishes_noncritical_gaps_under_template_cap(engine, monkeypatch, caplog):
    import mo_api.services.evidence_ledger as ledger
    from mo_api.config import get_settings

    _enforce(monkeypatch)
    monkeypatch.setattr(ledger, "extract_claims", _gap_claims)
    stages = FakeStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session, template="research_landscape")
        pipeline = _pipeline(session, stages)
        with caplog.at_level("INFO", logger="mo_api.services.reader_report_pipeline"):
            snapshot = await pipeline.generate("t1")
        evaluation = ReportQualityEvaluationRepository(session).get_for_snapshot(snapshot.id)
    assert any("level=reader_ready_with_gaps" in record.getMessage() for record in caplog.records)
    monkeypatch.setattr(get_settings(), "report_gap_publication_enabled", False)
    with Session(engine) as session:
        _seed_approved_context(session, task_id="t2", template="research_landscape")
        pipeline = _pipeline(session, stages, task_id="t2", operation_key="t2:reader-ready:test")
        with pytest.raises(ReaderReportPipelineError, match="evidence ledger gate is blocked") as caught:
            await pipeline.generate("t2")
    assert "EVIDENCE_LEDGER_GAPS_NOT_ALLOWED" in caught.value.failure.issue_codes
    assert {"REPRODUCTION_RUN_LOG_REQUIRED", "DECISION_FIELD_REQUIRED"} <= set(evaluation.blocking_issue_codes)
    assert snapshot.publication_level == "blocked"
    assert snapshot.gap_summary is not None
    assert snapshot.gap_summary.ledger_level == "reader_ready_with_gaps"


@pytest.mark.asyncio
async def test_enforce_blocks_when_gap_ratio_exceeds_template_cap(engine, monkeypatch):
    import mo_api.services.evidence_ledger as ledger
    from mo_api.config import get_settings

    _enforce(monkeypatch)
    monkeypatch.setattr(get_settings(), "report_gap_ratio_by_template", {"research_landscape": 0.0})
    monkeypatch.setattr(ledger, "extract_claims", _gap_claims)
    stages = FakeStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session, template="research_landscape")
        pipeline = _pipeline(session, stages)
        with pytest.raises(ReaderReportPipelineError, match="evidence ledger gate is blocked") as caught:
            await pipeline.generate("t1")
    assert "EVIDENCE_LEDGER_GAP_RATIO_EXCEEDED" in caught.value.failure.issue_codes


@pytest.mark.asyncio
async def test_enforce_records_gap_items_when_quality_evaluation_is_open(engine, monkeypatch):
    """The shared seed stays quality-blocked. This test opens only its own evaluation
    so the publication override can store gap items. Production rules are unchanged."""
    import mo_api.services.evidence_ledger as ledger

    _enforce(monkeypatch)
    monkeypatch.setattr(ledger, "extract_claims", _gap_claims)
    stages = FakeStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session, template="research_landscape")
        pipeline = _pipeline(session, stages)
        original = pipeline.quality_gate.evaluate

        def evaluate(*args, **kwargs):
            evaluation = original(*args, **kwargs)
            return evaluation.model_copy(update={"blocking_issues": []})

        monkeypatch.setattr(pipeline.quality_gate, "evaluate", evaluate)
        snapshot = await pipeline.generate("t1")
    assert snapshot.status != ReportSnapshotStatus.BLOCKED
    assert snapshot.publication_level == "reader_ready_with_gaps"
    assert snapshot.gap_summary is not None
    assert len(snapshot.gap_summary.gaps) == 2
    assert {item.section_key for item in snapshot.gap_summary.gaps} == {"problem_framing"}
    assert {item.verdict for item in snapshot.gap_summary.gaps} == {"insufficient"}


@pytest.mark.asyncio
async def test_enforce_critical_rewrite_runs_once_and_unsupported_rewrite_still_blocks(engine, monkeypatch):
    from mo_api.services.critical_claim_rewrite import CriticalRewriteResponse

    _enforce(monkeypatch)

    class RewriteStages(FakeStages):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.rewrite_payloads = []

        async def rewrite_critical_claims(self, payload):
            self.rewrite_payloads.append(payload)
            return CriticalRewriteResponse.model_validate({"items": [
                {"index": item["index"], "action": "not_reported", "text": "现有资料未报告该结论"}
                for item in payload["items"]
            ]})

    stages = RewriteStages(engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, stages)
        with pytest.raises(ReaderReportPipelineError, match="evidence ledger gate is blocked") as caught:
            await pipeline.generate("t1")
    assert len(stages.rewrite_payloads) == 1  # bounded: exactly one round
    assert stages.rewrite_payloads[0]["items"]
    assert all("sentence" in item and "evidence" in item for item in stages.rewrite_payloads[0]["items"])
    # without a supporting stance judgment the critical rule still blocks
    assert "EVIDENCE_LEDGER_CRITICAL_UNSUPPORTED" in caught.value.failure.issue_codes
