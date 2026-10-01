from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlmodel import Session, select

from mo_api.models.enums import TaskStatus
from mo_api.models.report_v3 import (
    QualityDimension,
    QualityDimensionResult,
    QualityIssue,
    ReportQualityEvaluation,
)
from mo_api.services.report_progress import ReportProgressService
from mo_api.storage.tables import (
    ExecutionBoundaryTable,
    PendingInterruptTable,
    ReportGenerationStageTable,
    ReportQualityEvaluationTable,
    ReportSnapshotTable,
    ResearchGenerationOperationTable,
    TaskTable,
)


NOW = datetime(2026, 8, 10, 12, 0, tzinfo=timezone.utc)


def _operation(
    *,
    status: str = "running",
    completed_at: datetime | None = None,
    result_snapshot_id: str | None = None,
) -> ResearchGenerationOperationTable:
    return ResearchGenerationOperationTable(
        operation_key="task-1:workflow:v3:plan:1:progress-fixture",
        task_id="task-1",
        owner="test-owner",
        target_kind="report",
        target_key="full",
        input_fingerprint="sha256:fixture",
        status=status,
        result_snapshot_id=result_snapshot_id,
        started_at=NOW - timedelta(minutes=20),
        completed_at=completed_at,
    )


def _stage(
    section_key: str,
    *,
    status: str,
    created_at: datetime,
    stage_name: str = "section_write",
    stage_id: str | None = None,
) -> ReportGenerationStageTable:
    return ReportGenerationStageTable(
        id=stage_id or f"stage-{section_key}",
        operation_key="task-1:workflow:v3:plan:1:progress-fixture",
        task_id="task-1",
        plan_version=1,
        artifact_source_fingerprint="sha256:artifacts",
        stage_name=stage_name,
        section_key=section_key,
        input_fingerprint=f"sha256:{section_key}",
        prompt_version="section-v1",
        logical_route="report_section",
        model_profile_id="private-profile-id",
        status=status,
        attempt_number=1,
        created_at=created_at,
        updated_at=created_at,
    )


def test_running_progress_uses_durable_sections_and_bounded_estimate(engine) -> None:
    with Session(engine) as session:
        session.add(_operation())
        session.add(
            _stage(
                "conclusion",
                status="completed",
                created_at=NOW - timedelta(minutes=12),
            )
        )
        session.add(
            _stage(
                "problem_framing",
                status="completed",
                created_at=NOW - timedelta(minutes=9),
            )
        )
        session.add(
            _stage(
                "research_landscape",
                status="running",
                created_at=NOW - timedelta(minutes=6),
            )
        )
        session.commit()

        progress = ReportProgressService(
            session,
            now=lambda: NOW,
        ).get("task-1")

    assert progress.status == "running"
    assert progress.phase == "section_writing"
    assert progress.phase_label == "分章节撰写"
    assert progress.current_section_key == "research_landscape"
    assert progress.current_section_label == "研究全景"
    assert progress.phase_completed_items == 2
    assert progress.phase_total_items == 8
    assert 25 <= progress.progress_percent < 55
    assert progress.elapsed_seconds == 20 * 60
    assert progress.stage_elapsed_seconds == 6 * 60
    assert progress.wait_state == "long_running"
    assert progress.estimated_remaining_seconds_low is not None
    assert (
        progress.estimated_remaining_seconds_high
        > progress.estimated_remaining_seconds_low
    )
    assert progress.can_leave_page is True
    dumped = progress.model_dump(mode="json")
    assert "operation_key" not in dumped
    assert "model_profile_id" not in dumped


def test_completed_progress_is_exact_and_has_no_remaining_estimate(engine) -> None:
    with Session(engine) as session:
        session.add(
            _operation(
                status="completed",
                completed_at=NOW,
                result_snapshot_id="snap-complete",
            )
        )
        session.add(
            ReportSnapshotTable(
                id="snap-complete",
                task_id="task-1",
                version=1,
                schema_version="reader-report-v3",
                report_template="method_selection",
                markdown="# done",
                status="draft",
                reader_ready=True,
            )
        )
        session.commit()
        progress = ReportProgressService(
            session,
            now=lambda: NOW,
        ).get("task-1")

    assert progress.status == "completed"
    assert progress.phase == "completed"
    assert progress.progress_percent == 100
    assert progress.wait_state == "complete"
    assert progress.estimated_remaining_seconds_low is None
    assert progress.estimated_remaining_seconds_high is None


def test_no_operation_returns_truthful_not_started_state(engine) -> None:
    with Session(engine) as session:
        progress = ReportProgressService(
            session,
            now=lambda: NOW,
        ).get("task-missing")

    assert progress.status == "not_started"
    assert progress.phase == "not_started"
    assert progress.progress_percent == 0
    assert progress.wait_state == "idle"
    assert progress.can_leave_page is False


def test_terminal_task_stops_timing_for_unclosed_operation(engine) -> None:
    """任务已进入终态时，未收尾的 operation 不能再报告 running（问题 2a）。"""

    with Session(engine) as session:
        session.add(
            TaskTable(
                id="task-1",
                goal="Choose a reproducible method",
                repo_urls=["repo:a"],
                paper_urls=[],
                output_language="en",
                template="method_selection",
                permissions={"allow_repo_clone": True},
                status=TaskStatus.FAILED.value,
                created_at=NOW - timedelta(minutes=25),
            )
        )
        session.add(_operation())
        session.add(
            _stage(
                "conclusion",
                status="needs_review",
                created_at=NOW - timedelta(minutes=19),
            )
        )
        session.commit()

        progress = ReportProgressService(session, now=lambda: NOW).get("task-1")

    assert progress.status == "needs_review"
    assert progress.wait_state == "needs_review"
    assert progress.can_leave_page is False
    assert progress.estimated_remaining_seconds_low is None
    assert progress.estimated_remaining_seconds_high is None
    # 计时终点取阶段记录的最后更新时间，而不是 now，因此不再随时间增长。
    assert progress.elapsed_seconds == 60


def test_recovery_wait_freezes_elapsed_and_does_not_say_work_continues(engine) -> None:
    from mo_api.storage.tables import ExecutionBoundaryTable, PendingInterruptTable

    with Session(engine) as session:
        session.add(_operation())
        session.add(
            _stage(
                "research_landscape",
                status="running",
                created_at=NOW - timedelta(minutes=6),
            )
        )
        session.add(
            PendingInterruptTable(
                id="int-progress",
                task_id="task-1",
                node="report_writer",
                kind="report_recovery",
                status="waiting_user",
                reason="report generation needs an approved retry",
                required_action="approve a bounded retry",
                risk="medium",
                idempotency_key="progress-recovery-0001",
                created_at=NOW - timedelta(minutes=6),
            )
        )
        session.add(
            ExecutionBoundaryTable(
                interrupt_id="int-progress",
                task_id="task-1",
                plan_version=1,
                input_fingerprint="sha256:" + "a" * 64,
                failure_code="MODEL_OUTCOME_UNKNOWN",
            )
        )
        session.commit()
        progress = ReportProgressService(session, now=lambda: NOW).get("task-1")

    assert progress.recovery is not None
    assert progress.elapsed_seconds == 14 * 60
    assert progress.elapsed_seconds != 20 * 60
    assert progress.can_leave_page is False
    assert progress.wait_state == "needs_review"
    assert progress.estimated_remaining_seconds_low is None
    assert "后台继续" not in progress.message
    assert "已暂停" in progress.message
    assert "等待决定" in progress.message
    assert progress.next_action == "确认费用后批准；批准不会开始执行"
    assert progress.required_input is None
    assert progress.progress_percent < 100


def _blocking_evaluation(code: str) -> ReportQualityEvaluation:
    return ReportQualityEvaluation(
        id="eval-1",
        snapshot_id="snap-missing",
        task_id="task-1",
        evaluator_version="reader-v1",
        deterministic_gate_passed=False,
        dimensions=[
            QualityDimensionResult(dimension=item, score=0)
            for item in QualityDimension
        ],
        aggregate_score=0,
        blocking_issues=[
            QualityIssue(code=code, message="blocked", blocking=True),
        ],
        created_at=NOW,
    )


def test_completed_candidate_with_a_source_gap_is_not_one_hundred(engine) -> None:
    evaluation = _blocking_evaluation("EVIDENCE_INSUFFICIENT")
    with Session(engine) as session:
        session.add(
            _operation(
                status="completed",
                completed_at=NOW,
                result_snapshot_id="snap-source",
            )
        )
        session.add(
            ReportSnapshotTable(
                id="snap-source",
                task_id="task-1",
                version=1,
                schema_version="reader-report-v3",
                report_template="method_selection",
                markdown="# candidate",
                status="draft",
                reader_ready=True,
            )
        )
        session.add(
            ReportQualityEvaluationTable(
                id=evaluation.id,
                snapshot_id=evaluation.snapshot_id,
                task_id=evaluation.task_id,
                evaluator_version=evaluation.evaluator_version,
                evaluation_data=evaluation.model_dump(mode="json"),
                created_at=NOW,
            )
        )
        session.commit()
        before_snapshots = len(list(session.exec(select(ReportSnapshotTable))))
        progress = ReportProgressService(session, now=lambda: NOW).get("task-1")
        assert list(session.new) == []
        assert len(list(session.exec(select(ReportSnapshotTable)))) == before_snapshots

    assert progress.status == "completed"
    assert progress.progress_percent == 99
    assert progress.blocker_reason == "missing_sources"
    assert "缺少来源" in progress.message


def test_unready_snapshot_does_not_report_complete(engine) -> None:
    with Session(engine) as session:
        session.add(
            _operation(
                status="completed",
                completed_at=NOW,
                result_snapshot_id="snap-1",
            )
        )
        session.add(
            ReportSnapshotTable(
                id="snap-1",
                task_id="task-1",
                version=1,
                schema_version="reader-report-v3",
                report_template="method_selection",
                markdown="# draft",
                status="draft",
                reader_ready=False,
            )
        )
        session.commit()
        progress = ReportProgressService(session, now=lambda: NOW).get("task-1")

    assert progress.progress_percent == 99
    assert progress.blocker_reason == "reader_not_ready"
    assert "不能阅读" in progress.message


def test_experiment_plan_regeneration_names_the_repair(engine) -> None:
    with Session(engine) as session:
        session.add(_operation())
        session.add(
            _stage(
                "experiment_plan",
                status="running",
                created_at=NOW - timedelta(minutes=2),
                stage_name="section_grounding_regeneration",
            )
        )
        session.commit()
        progress = ReportProgressService(session, now=lambda: NOW).get("task-1")

    assert progress.status == "running"
    assert progress.current_section_key == "experiment_plan"
    assert progress.message == "正在修复实验计划"
    assert progress.progress_percent < 100


def test_repeated_evidence_failure_asks_for_new_input(engine) -> None:
    with Session(engine) as session:
        session.add(_operation())
        session.add(
            _stage(
                "research_landscape",
                status="running",
                created_at=NOW - timedelta(minutes=6),
            )
        )
        session.add(
            PendingInterruptTable(
                id="int-old",
                task_id="task-1",
                node="report_writer",
                kind="report_recovery",
                status="resolved",
                reason="earlier evidence gap",
                required_action="supply sources",
                risk="medium",
                idempotency_key="progress-recovery-old",
                created_at=NOW - timedelta(minutes=30),
                resolved_at=NOW - timedelta(minutes=20),
            )
        )
        session.add(
            PendingInterruptTable(
                id="int-evidence",
                task_id="task-1",
                node="report_writer",
                kind="report_recovery",
                status="waiting_user",
                reason="evidence is still missing",
                required_action="supply sources",
                risk="medium",
                idempotency_key="progress-recovery-evidence",
                created_at=NOW - timedelta(minutes=6),
            )
        )
        session.add(
            ExecutionBoundaryTable(
                interrupt_id="int-evidence",
                task_id="task-1",
                plan_version=1,
                input_fingerprint="sha256:" + "b" * 64,
                failure_code="EVIDENCE_INSUFFICIENT",
            )
        )
        session.commit()
        progress = ReportProgressService(session, now=lambda: NOW).get("task-1")

    assert progress.next_action == "补研究或批准有限报告"
    assert progress.required_input == "需要新的研究输入或修复策略，不能只重试同一问题。"
    assert "已暂停" in progress.message
    assert "等待决定" in progress.message


def _folded_stages() -> dict:
    stages = {
        name: {"status": "pending", "output_hash": None, "completed_at": None}
        for name in (
            "ingest",
            "snapshot",
            "select",
            "split",
            "embed",
            "index",
            "card",
            "publish",
        )
    }
    for name in ("index", "card", "publish"):
        stages[name] = {
            "status": "completed",
            "output_hash": "abc",
            "completed_at": "2026-09-27T00:00:00Z",
        }
    return stages


def test_progress_shows_folded_ingest_and_does_not_rewrite_it(engine) -> None:
    from mo_api.storage.repo_ingest_tables import RepoIngestRecordTable

    with Session(engine) as session:
        session.add(
            TaskTable(
                id="task-1",
                goal="show ingest",
                repo_urls=["https://github.com/keras-team/keras"],
                paper_urls=[],
                output_language="zh",
                template="method_selection",
                permissions={},
                status=TaskStatus.EXECUTING.value,
                created_at=NOW,
            )
        )
        session.add(
            RepoIngestRecordTable(
                id="ing-1",
                task_id="task-1",
                plan_version=1,
                source_uri="https://github.com/keras-team/keras",
                canonical_source_uri="https://github.com/keras-team/keras",
                input_config={},
                config_hash="abc",
                stages=_folded_stages(),
            )
        )
        session.commit()
        progress = ReportProgressService(session, now=lambda: NOW).get("task-1")
        session.commit()
        stored = session.get(RepoIngestRecordTable, "ing-1")

    assert progress.ingest_note == "早期摄取子阶段没有单独完成记录，已被后续索引导出覆盖。"
    assert stored is not None
    assert stored.stages["ingest"]["status"] == "pending"


def test_progress_shows_a_zero_page_literature_gap(engine) -> None:
    from mo_api.storage.tables import EvidenceTable

    with Session(engine) as session:
        session.add(
            EvidenceTable(
                id="ev-gap",
                task_id="task-1",
                source_uri="web_research_gap",
                locator="fetched_pages",
                evidence_data={
                    "source_uri": "web_research_gap",
                    "quote_or_summary": "调研调用已完成，但没有抓到可引用页面。",
                    "strength": "missing",
                },
                created_at=NOW,
            )
        )
        session.commit()
        before = session.get(EvidenceTable, "ev-gap").evidence_data
        progress = ReportProgressService(session, now=lambda: NOW).get("task-1")
        after = session.get(EvidenceTable, "ev-gap").evidence_data

    assert progress.literature_note == "调研调用已完成，但没有抓到可引用页面。"
    assert after == before


def test_progress_embedding_failed_locator_names_the_embedding(engine) -> None:
    from mo_api.storage.tables import EvidenceTable

    with Session(engine) as session:
        session.add(
            EvidenceTable(
                id="ev-embed",
                task_id="task-1",
                source_uri="web_research_partial",
                locator="web_research_embedding_failed",
                evidence_data={
                    "source_uri": "web_research_partial",
                    "locator": "web_research_embedding_failed",
                    "strength": "missing",
                },
                created_at=NOW,
            )
        )
        session.commit()
        progress = ReportProgressService(session, now=lambda: NOW).get("task-1")

    assert progress.literature_note == (
        "已保留返回的来源，但嵌入未完成，结论不能超过这些来源。"
    )


def test_progress_unverified_context_locator_does_not_claim_embedding_failure(
    engine,
) -> None:
    from mo_api.storage.tables import EvidenceTable

    with Session(engine) as session:
        session.add(
            EvidenceTable(
                id="ev-unverified",
                task_id="task-1",
                source_uri="web_research_partial",
                locator="web_research_context_unverified",
                evidence_data={
                    "source_uri": "web_research_partial",
                    "locator": "web_research_context_unverified",
                    "strength": "missing",
                },
                created_at=NOW,
            )
        )
        session.commit()
        progress = ReportProgressService(session, now=lambda: NOW).get("task-1")

    assert progress.literature_note == (
        "已返回来源，但检索正文未能核实。结论不能超过这些已返回来源。"
    )


def test_progress_literature_gap_hides_embedding_and_unverified_notes(engine) -> None:
    from mo_api.storage.tables import EvidenceTable

    with Session(engine) as session:
        session.add(
            EvidenceTable(
                id="ev-gap-hides",
                task_id="task-1",
                source_uri="web_research_gap",
                locator="fetched_pages",
                evidence_data={
                    "source_uri": "web_research_gap",
                    "locator": "fetched_pages",
                    "strength": "missing",
                },
                created_at=NOW,
            )
        )
        session.add(
            EvidenceTable(
                id="ev-embed-hidden",
                task_id="task-1",
                source_uri="web_research_partial",
                locator="web_research_embedding_failed",
                evidence_data={
                    "source_uri": "web_research_partial",
                    "locator": "web_research_embedding_failed",
                    "strength": "missing",
                },
                created_at=NOW,
            )
        )
        session.add(
            EvidenceTable(
                id="ev-unverified-hidden",
                task_id="task-1",
                source_uri="web_research_partial",
                locator="web_research_context_unverified",
                evidence_data={
                    "source_uri": "web_research_partial",
                    "locator": "web_research_context_unverified",
                    "strength": "missing",
                },
                created_at=NOW,
            )
        )
        session.commit()
        progress = ReportProgressService(session, now=lambda: NOW).get("task-1")

    assert progress.literature_note == "调研调用已完成，但没有抓到可引用页面。"


def test_progress_shows_an_incomplete_approved_repo_set(engine) -> None:
    from mo_api.models.repo import RepoCard
    from mo_api.storage.repositories import RepoCardRepository

    urls = [
        "https://github.com/keras-team/keras",
        "https://github.com/facebookresearch/detectron2",
        "https://github.com/apple-aiml-research/ml-cvnets",
    ]
    with Session(engine) as session:
        session.add(
            TaskTable(
                id="task-1",
                goal="three repos",
                repo_urls=urls,
                paper_urls=[],
                output_language="zh",
                template="method_selection",
                permissions={},
                status=TaskStatus.EXECUTING.value,
                created_at=NOW,
            )
        )
        session.commit()
        RepoCardRepository(session).create(
            RepoCard(
                id="card-keras",
                task_id="task-1",
                repo_url=urls[0],
                repo_name="keras",
                summary="one card",
                primary_language="Python",
            )
        )
        progress = ReportProgressService(session, now=lambda: NOW).get("task-1")

    assert progress.comparison_note == "批准的仓库还没有全部摄取完成，比较先停下来。"
