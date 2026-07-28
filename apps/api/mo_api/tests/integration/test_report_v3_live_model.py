"""Explicitly approved, bounded acceptance coverage for the live DeepSeek lane.

This module is deliberately skipped unless ``MO_RUN_LIVE_MODEL_TESTS=1``.  It
uses the production reader-report stages and gateway; default collection and
the normal suite never instantiate a provider client or make a network call.
"""

from __future__ import annotations

import os
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlmodel import Session, select

from mo_api.adapters.model_gateway.gateway import ModelGateway, get_model_gateway
from mo_api.models.enums import EvidenceStrength, OutputLanguage, SourceType, TaskStatus
from mo_api.models.evidence import EvidenceItem
from mo_api.models.plan import Plan
from mo_api.models.repo import RepoCard
from mo_api.models.report_v3 import CANONICAL_SECTION_KEYS, RegenerateSectionRequest
from mo_api.models.research_artifact import ArtifactType
from mo_api.services.artifact_builders import ArtifactBuildRequest, ArtifactBuilderRegistry
from mo_api.services.reader_report_pipeline import (
    DefaultReaderReportStages,
    ReaderReadyReportPipeline,
)
from mo_api.services.report_context import ReportContextService
from mo_api.services.report_v3_regeneration import ResearchReportRegenerationService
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
from mo_api.tests.live_acceptance_artifacts import write_live_acceptance_artifacts


pytestmark = [
    pytest.mark.live_model,
    pytest.mark.skipif(
        os.getenv("MO_RUN_LIVE_MODEL_TESTS") != "1",
        reason="set MO_RUN_LIVE_MODEL_TESTS=1 for approved live DeepSeek tests",
    ),
]


_LIVE_ARTIFACT_DIR = (
    Path(__file__).resolve().parents[5] / ".superpowers" / "sdd" / "live-deepseek"
)
_EXPECTED_ROUTES = {
    "report_outline",
    "report_section",
    "report_grounding",
    "report_pedagogy",
    "report_editor",
}
_TARGET_SECTION = "problem_framing"
_TARGET_FEEDBACK = (
    "请在不新增事实、不改变证据边界的前提下，为本节增加适合本科生理解的分步解释，"
    "并澄清一个常见误解。"
)


class _CountingModelGateway:
    """Transparent gateway decorator that retains only route/profile counts."""

    def __init__(self, delegate: ModelGateway) -> None:
        self._delegate = delegate
        self.store = delegate.store
        self.current_route: str | None = None
        self.calls: Counter[tuple[str, str]] = Counter()

    async def complete(self, profile, messages, **kwargs):
        route = self.current_route or "unattributed"
        self.calls[(route, profile.id)] += 1
        # Forward without retaining prompts, headers, keys, or provider text.
        # The decorator intentionally never stores prompts, headers, keys, or text.
        return await self._delegate.complete(profile, messages, **kwargs)


class _CountingReaderReportStages:
    """Preserve DefaultReaderReportStages behavior while labelling gateway calls."""

    def __init__(self, delegate: DefaultReaderReportStages, gateway: _CountingModelGateway) -> None:
        self._delegate = delegate
        self._gateway = gateway
        self.last_stage = "setup"

    def identity(self, stage_name: str):
        return self._delegate.identity(stage_name)

    async def _call(self, stage_name: str, method, *args, **kwargs):
        self.last_stage = stage_name
        self._gateway.current_route = self.identity(stage_name).logical_route
        try:
            return await method(*args, **kwargs)
        finally:
            self._gateway.current_route = None

    async def plan_outline(self, *args, **kwargs):
        return await self._call("outline_candidate", self._delegate.plan_outline, *args, **kwargs)

    async def write_section(self, *args, **kwargs):
        return await self._call("section_write", self._delegate.write_section, *args, **kwargs)

    async def review_grounding(self, *args, **kwargs):
        return await self._call("grounding_review", self._delegate.review_grounding, *args, **kwargs)

    async def review_pedagogy(self, *args, **kwargs):
        return await self._call("pedagogy_review", self._delegate.review_pedagogy, *args, **kwargs)

    async def edit(self, *args, **kwargs):
        return await self._call("constrained_editor", self._delegate.edit, *args, **kwargs)


def _seed_chinese_reader_context(session: Session, task_id: str) -> set[str]:
    now = datetime.now(timezone.utc)
    repo_urls = [
        "https://github.com/example/retrieval-a",
        "https://github.com/example/retrieval-b",
    ]
    session.add(
        TaskTable(
            id=task_id,
            goal="比较两种检索增强生成流程，并形成面向本科生的证据受限方法报告。",
            repo_urls=repo_urls,
            paper_urls=["https://example.org/retrieval-study"],
            output_language=OutputLanguage.ZH.value,
            template="method_selection",
            permissions={"allow_repo_clone": False},
            status=TaskStatus.EXECUTING.value,
            created_at=now,
        )
    )
    plan = Plan(
        id=f"{task_id}-plan-v1",
        task_id=task_id,
        task_summary="在已批准范围内比较两个检索流程，保留不确定性和证据边界。",
        confirmed_context=repo_urls,
        unknowns=["真实部署成本仍需在受控实验中验证。"],
        risk_summary=["本验收只生成文本，不执行仓库或外部工具。"],
    )
    session.add(
        PlanTable(
            id=plan.id,
            task_id=task_id,
            version=1,
            thread_id=f"{task_id}:v1",
            plan_data=plan.model_dump(mode="json"),
            approved=True,
            created_at=now,
        )
    )
    for index, repo_url in enumerate(repo_urls, start=1):
        card = RepoCard(
            id=f"{task_id}-repo-{index}",
            task_id=task_id,
            repo_url=repo_url,
            repo_name=f"retrieval-{index}",
            summary=f"检索流程 {index} 的公开实现与使用说明。",
            project_type="library",
            evidence_ids=[f"{task_id}-e{index}"],
        )
        session.add(
            RepoCardTable(
                id=card.id,
                task_id=task_id,
                repo_url=repo_url,
                card_data=card.model_dump(mode="json"),
            )
        )

    evidence_rows = [
        (SourceType.REPO_FILE, repo_urls[0], "README", "流程 A 公开了索引、检索与生成三个可复查步骤。"),
        (SourceType.REPO_FILE, repo_urls[1], "README", "流程 B 公开了分块策略、检索接口与评估入口。"),
        (SourceType.PAPER, "https://example.org/retrieval-study", "section-2", "对照研究指出检索设置会影响回答的可追溯性。"),
        (SourceType.WEB, "https://example.org/evaluation-guide", "guide", "评估指南要求把结论与可定位来源对应。"),
        (SourceType.RUN_LOG, "local:acceptance-fixture", "run-1", "固定夹具校验了八个章节所需的证据对象均可解析。"),
        (SourceType.PAPER, "https://example.org/retrieval-study", "section-4", "该研究将数据覆盖不足列为需要明确披露的不确定性。"),
        (SourceType.REPO_FILE, repo_urls[0], "docs/evaluation", "流程 A 的文档列出可比较的评估指标与失败条件。"),
        (SourceType.REPO_FILE, repo_urls[1], "docs/evaluation", "流程 B 的文档列出复现实验的输入、输出与限制。"),
    ]
    known_ids: set[str] = set()
    for index, (source_type, source_uri, locator, summary) in enumerate(evidence_rows, start=1):
        evidence_id = f"{task_id}-e{index}"
        known_ids.add(evidence_id)
        item = EvidenceItem(
            id=evidence_id,
            task_id=task_id,
            source_type=source_type,
            source_uri=source_uri,
            locator=locator,
            quote_or_summary=summary,
            strength=EvidenceStrength.STRONG,
            created_at=now,
        )
        session.add(
            EvidenceTable(
                id=item.id,
                task_id=task_id,
                source_uri=item.source_uri,
                locator=item.locator,
                evidence_data=item.model_dump(mode="json"),
            )
        )
    session.commit()
    return known_ids


def _stage_route_counts(session: Session, task_id: str, profile_id: str) -> Counter[str]:
    rows = session.exec(
        select(ReportGenerationStageTable).where(
            ReportGenerationStageTable.task_id == task_id
        )
    ).all()
    return Counter(
        row.logical_route
        for row in rows
        if row.model_profile_id == profile_id
    )


def _primary_section_write_count(session: Session, task_id: str) -> int:
    return len(
        session.exec(
            select(ReportGenerationStageTable).where(
                ReportGenerationStageTable.task_id == task_id
            ).where(ReportGenerationStageTable.stage_name == "section_write")
        ).all()
    )


def _write_failure_artifacts(
    gateway: _CountingModelGateway,
    stages: _CountingReaderReportStages,
    exc: Exception,
) -> None:
    write_live_acceptance_artifacts(
        _LIVE_ARTIFACT_DIR,
        call_summary={
            "route_profile_call_counts": [
                {"route": route, "profile_id": profile_id, "call_count": count}
                for (route, profile_id), count in sorted(gateway.calls.items())
            ],
            "total_calls": sum(gateway.calls.values()),
        },
        snapshot_summary={"error": {"class": type(exc).__name__, "stage": stages.last_stage}},
        report_before="",
        report_after="",
        acceptance_note="Live acceptance stopped after the first failure; no automatic retry was attempted.",
    )


@pytest.mark.asyncio
async def test_live_deepseek_chinese_reader_report_and_targeted_regeneration(engine):
    """Run one approved full report and one bounded section revision through production code."""

    task_id = "live-deepseek-reader-report"
    gateway = _CountingModelGateway(get_model_gateway())
    configured_profile_id = gateway.store.default_routes["report_outline"]
    configured_profile = gateway.store.by_id(configured_profile_id)
    assert configured_profile is not None
    assert configured_profile.provider == "deepseek"
    assert {
        gateway.store.default_routes[route]
        for route in _EXPECTED_ROUTES
    } == {configured_profile_id}

    stages = _CountingReaderReportStages(DefaultReaderReportStages(gateway), gateway)
    before_snapshot = None
    after_snapshot = None
    try:
        with Session(engine) as session:
            known_evidence_ids = _seed_chinese_reader_context(session, task_id)
            context = ReportContextService(session).build(task_id)
            candidates = ArtifactBuilderRegistry.deterministic().build_all(
                ArtifactBuildRequest(context=context, generation_reason="live_acceptance")
            )
            artifact_repo = ResearchArtifactRepository(session)
            artifacts = {
                artifact_type: artifact_repo.create_next(candidates[artifact_type])
                for artifact_type in ArtifactType
            }
            session.commit()
            assert set(artifacts) == set(ArtifactType)
            assert all(artifact.evidence_ids for artifact in artifacts.values())

            before_snapshot = await ReaderReadyReportPipeline(
                session,
                context=context,
                artifacts=artifacts,
                operation_key=f"{task_id}:live:full",
                stages=stages,
            ).generate(task_id)
            before_primary_writes = _primary_section_write_count(session, task_id)

            def reader_pipeline_factory(regeneration_session, **kwargs):
                return ReaderReadyReportPipeline(
                    regeneration_session,
                    stages=stages,
                    **kwargs,
                )

            request = RegenerateSectionRequest(
                base_version=before_snapshot.version,
                feedback=_TARGET_FEEDBACK,
                feedback_category="depth",
                idempotency_key="live-deepseek-depth-0001",
            )
            regeneration = await ResearchReportRegenerationService(
                session,
                reader_pipeline_factory=reader_pipeline_factory,
            ).regenerate_section(task_id, _TARGET_SECTION, request)
            after_snapshot = ReportSnapshotRepository(session).get_by_id(
                regeneration.snapshot.id
            )
            assert after_snapshot is not None
            repeated = await ResearchReportRegenerationService(
                session,
                reader_pipeline_factory=reader_pipeline_factory,
            ).regenerate_section(task_id, _TARGET_SECTION, request)
            assert repeated.snapshot.id == after_snapshot.id
            assert _primary_section_write_count(session, task_id) == before_primary_writes + 1

            evaluations = [
                ReportQualityEvaluationRepository(session).get_for_snapshot(snapshot.id)
                for snapshot in (before_snapshot, after_snapshot)
            ]
            assert all(evaluation is not None for evaluation in evaluations)
            assert all(evaluation.evaluator_version == "deterministic-v1" for evaluation in evaluations)
            assert all(evaluation.deterministic_gate_passed for evaluation in evaluations)

            assert before_snapshot.version == 1
            assert after_snapshot.version == 2
            assert after_snapshot.supersedes_id == before_snapshot.id
            assert [section.key for section in before_snapshot.sections] == list(CANONICAL_SECTION_KEYS)
            assert [section.key for section in after_snapshot.sections] == list(CANONICAL_SECTION_KEYS)
            assert len(re.findall(r"[\u4e00-\u9fff]", after_snapshot.markdown)) >= 40
            assert after_snapshot.output_language is OutputLanguage.ZH
            assert before_snapshot.sections[1].markdown != after_snapshot.sections[1].markdown
            assert len(after_snapshot.sections[1].markdown) > len(before_snapshot.sections[1].markdown)
            assert any(
                marker in after_snapshot.sections[1].markdown
                for marker in ("误解", "误以为", "错误理解", "常见错误")
            )
            for snapshot in (before_snapshot, after_snapshot):
                for section in snapshot.sections:
                    for claim in section.claims:
                        if claim.label.value != "pending":
                            assert claim.evidence_ids
                        assert set(claim.evidence_ids) <= known_evidence_ids
                    assert set(section.evidence_ids) <= known_evidence_ids

            route_counts = _stage_route_counts(session, task_id, configured_profile_id)
            assert _EXPECTED_ROUTES <= set(route_counts)
            assert all(route_counts[route] >= 1 for route in _EXPECTED_ROUTES)
            assert sum(gateway.calls.values()) >= 18
            assert all(profile_id == configured_profile_id for _, profile_id in gateway.calls)
    except Exception as exc:
        _write_failure_artifacts(gateway, stages, exc)
        pytest.fail(
            f"live reader-report acceptance stopped at {stages.last_stage}: {type(exc).__name__}"
        )

    assert before_snapshot is not None and after_snapshot is not None
    write_live_acceptance_artifacts(
        _LIVE_ARTIFACT_DIR,
        call_summary={
            "route_profile_call_counts": [
                {"route": route, "profile_id": profile_id, "call_count": count}
                for (route, profile_id), count in sorted(gateway.calls.items())
            ],
            "total_calls": sum(gateway.calls.values()),
        },
        snapshot_summary={
            "snapshot_versions": [before_snapshot.version, after_snapshot.version],
            "quality": {"evaluator_version": "deterministic-v1", "deterministic_gate_passed": True},
        },
        report_before=before_snapshot.markdown,
        report_after=after_snapshot.markdown,
        acceptance_note="Live acceptance completed: one full Chinese report, one targeted depth revision, and one idempotent reuse check.",
    )
