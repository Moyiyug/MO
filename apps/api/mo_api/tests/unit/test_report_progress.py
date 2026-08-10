from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlmodel import Session

from mo_api.services.report_progress import ReportProgressService
from mo_api.storage.tables import (
    ReportGenerationStageTable,
    ResearchGenerationOperationTable,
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
