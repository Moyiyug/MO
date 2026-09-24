from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlmodel import Session

from mo_api.models.enums import TaskStatus
from mo_api.services.report_progress import ReportProgressService
from mo_api.storage.tables import (
    ReportGenerationStageTable,
    ResearchGenerationOperationTable,
    TaskTable,
)


NOW = datetime(2026, 8, 10, 12, 0, tzinfo=timezone.utc)


def _operation(
    *,
    status: str = "running",
    completed_at: datetime | None = None,
) -> ResearchGenerationOperationTable:
    return ResearchGenerationOperationTable(
        operation_key="task-1:workflow:v3:plan:1:progress-fixture",
        task_id="task-1",
        owner="test-owner",
        target_kind="report",
        target_key="full",
        input_fingerprint="sha256:fixture",
        status=status,
        started_at=NOW - timedelta(minutes=20),
        completed_at=completed_at,
    )


def _stage(
    section_key: str,
    *,
    status: str,
    created_at: datetime,
) -> ReportGenerationStageTable:
    return ReportGenerationStageTable(
        id=f"stage-{section_key}",
        operation_key="task-1:workflow:v3:plan:1:progress-fixture",
        task_id="task-1",
        plan_version=1,
        artifact_source_fingerprint="sha256:artifacts",
        stage_name="section_write",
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
        session.add(_operation(status="completed", completed_at=NOW))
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
