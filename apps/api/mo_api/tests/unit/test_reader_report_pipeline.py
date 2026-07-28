from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone

import pytest
from sqlmodel import Session, select

from mo_api.models.enums import EvidenceStrength, OutputLanguage, SourceType, TaskStatus
from mo_api.models.evidence import EvidenceItem
from mo_api.models.plan import Plan
from mo_api.models.reader_report import (
    GlobalEditResult,
    GroundingReview,
    NarrativeParagraph,
    NarrativeSectionDraft,
    PedagogyReview,
    ReaderReportChapterPlan,
    ReaderReportOutline,
)
from mo_api.models.repo import RepoCard
from mo_api.models.report_v3 import (
    CANONICAL_SECTION_KEYS,
    ReportConclusionStatus,
    ReportSnapshotStatus,
)
from mo_api.models.research_artifact import ArtifactType
from mo_api.models.report_generation_stage import ReportGenerationStageStatus
from mo_api.services.artifact_builders import (
    ArtifactBuildRequest,
    ArtifactBuilderRegistry,
)
from mo_api.services.reader_report_pipeline import (
    ReaderReadyReportPipeline,
    ReaderReportPipelineError,
    ReaderReportStageIdentity,
)
from mo_api.services.report_context import ReportContextService
from mo_api.storage.report_v3_repository import (
    ReportQualityEvaluationRepository,
    ReportSnapshotRepository,
)
from mo_api.storage.research_artifact_repository import ResearchArtifactRepository
from mo_api.storage.tables import (
    EvidenceTable,
    PlanTable,
    RepoCardTable,
    ReportGenerationStageTable,
    TaskTable,
)


NOW = datetime.now(timezone.utc)


def _seed_approved_context(
    session: Session,
    *,
    task_id: str = "t1",
    language: OutputLanguage = OutputLanguage.EN,
    repo_url: str = "https://github.com/owner/method-a",
) -> None:
    session.add(
        TaskTable(
            id=task_id,
            goal="Choose a reproducible method",
            repo_urls=[repo_url],
            paper_urls=[],
            output_language=language.value,
            template="method_selection",
            permissions={"allow_repo_clone": True},
            status=TaskStatus.EXECUTING.value,
            created_at=NOW,
        )
    )
    plan = Plan(
        id="plan-1",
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
        id="r1",
        task_id=task_id,
        repo_url=repo_url,
        repo_name="method-a",
        summary="A documented research implementation",
        project_type="library",
        evidence_ids=["e1"],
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
        id="e1",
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


def _build_artifacts(session: Session, task_id: str = "t1"):
    context = ReportContextService(session).build(task_id)
    candidates = ArtifactBuilderRegistry.deterministic().build_all(
        ArtifactBuildRequest(context=context, generation_reason="workflow")
    )
    repo = ResearchArtifactRepository(session)
    artifacts = {
        kind: repo.create_next(candidates[kind])
        for kind in ArtifactType
    }
    session.commit()
    return context, artifacts


def _outline(language: str = "en") -> ReaderReportOutline:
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
                required_claim_ids=[],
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
        return _outline(self.language)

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
        return GroundingReview(status="pass", summary="grounded")

    async def review_pedagogy(self, payload):
        self._called("pedagogy")
        return PedagogyReview(status="pass", summary="teachable")

    async def edit(self, outline, drafts):
        self._called("editor")
        return GlobalEditResult(
            edited_section_drafts=list(drafts),
            change_summary="No unsafe changes.",
        )


def _pipeline(session: Session, stages: FakeStages, *, validator=None):
    context, artifacts = _build_artifacts(session)
    return ReaderReadyReportPipeline(
        session,
        context=context,
        artifacts=artifacts,
        operation_key="t1:reader-ready:test",
        stages=stages,
        validator=validator or _PassValidator(),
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


@pytest.mark.asyncio
async def test_restart_reuses_every_completed_stage_with_exact_call_counts(engine):
    stages = FakeStages()
    with Session(engine) as session:
        _seed_approved_context(session)
        pipeline = _pipeline(session, stages)
        await pipeline.generate("t1")
        first_counts = stages.call_counts.copy()
        await pipeline.generate("t1")
        assert stages.call_counts == first_counts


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
