from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from mo_api.models.report_generation_stage import (
    ReportGenerationStageResult,
    ReportGenerationStageStatus,
)
from mo_api.storage.report_v3_repository import ReportGenerationStageRepository
from mo_api.storage.report_v3_repository import ReportGenerationStageAmbiguous
from mo_api.storage.tables import ReportGenerationStageTable


NOW = datetime.now(timezone.utc)


def _stage(
    *,
    id: str = "stage-1",
    operation_key: str = "operation-1",
    input_fingerprint: str = "sha256:section-input-v1",
    prompt_version: str = "narrative-v1",
) -> ReportGenerationStageResult:
    return ReportGenerationStageResult(
        id=id,
        operation_key=operation_key,
        task_id="task-1",
        plan_version=2,
        artifact_source_fingerprint="sha256:artifacts-v1",
        stage_name="section_narrative",
        section_key="research_landscape",
        input_fingerprint=input_fingerprint,
        prompt_version=prompt_version,
        model_profile_id="research-writer",
        status=ReportGenerationStageStatus.RUNNING,
        created_at=NOW,
        updated_at=NOW,
    )


def test_completed_stage_is_reused_by_the_full_fingerprint_boundary(engine):
    with Session(engine) as session:
        repo = ReportGenerationStageRepository(session)
        stage = repo.claim(_stage())
        saved = repo.complete(
            stage.id,
            structured_output={"title": "outline"},
            output_fingerprint="sha256:output",
            completed_at=NOW,
        )
        session.commit()

        reused = repo.find_reusable(
            task_id=stage.task_id,
            plan_version=stage.plan_version,
            artifact_source_fingerprint=stage.artifact_source_fingerprint,
            stage_name=stage.stage_name,
            section_key=stage.section_key,
            input_fingerprint=stage.input_fingerprint,
            prompt_version=stage.prompt_version,
            model_profile_id=stage.model_profile_id,
        )
        reclaimed = repo.claim(
            _stage(id="stage-retry", operation_key="operation-retry")
        )

    assert reused == saved
    assert reclaimed == saved
    assert reused.structured_output == {"title": "outline"}


def test_database_rejects_a_second_row_with_the_same_full_boundary(engine):
    with Session(engine) as session:
        repo = ReportGenerationStageRepository(session)
        first = repo.claim(_stage())
        duplicate = _stage(id="stage-2", operation_key="operation-2")
        session.add(
            ReportGenerationStageTable(
                id=duplicate.id,
                operation_key=duplicate.operation_key,
                task_id=duplicate.task_id,
                plan_version=duplicate.plan_version,
                artifact_source_fingerprint=duplicate.artifact_source_fingerprint,
                stage_name=duplicate.stage_name,
                section_key=duplicate.section_key,
                input_fingerprint=duplicate.input_fingerprint,
                prompt_version=duplicate.prompt_version,
                model_profile_id=duplicate.model_profile_id,
                status=duplicate.status.value,
                attempt_number=duplicate.attempt_number,
                created_at=duplicate.created_at,
                updated_at=duplicate.updated_at,
            )
        )

        with pytest.raises(IntegrityError):
            session.flush()
        session.rollback()

    assert first.id == "stage-1"


def test_ambiguous_paid_stage_becomes_needs_review_with_a_sanitized_error(engine):
    with Session(engine) as session:
        repo = ReportGenerationStageRepository(session)
        stage = repo.claim(_stage())
        updated = repo.mark_needs_review(
            stage.id,
            error_summary=(
                "Traceback: provider exception for prompt=private draft at "
                "C:\\secrets\\worker.py api_key=top-secret"
            ),
            updated_at=NOW,
        )
        session.commit()

        restored = repo.get(stage.id)

    assert updated.status is ReportGenerationStageStatus.NEEDS_REVIEW
    assert updated.error_summary == "Narrative generation stage requires review"
    assert restored == updated
    with Session(engine) as session:
        with pytest.raises(ReportGenerationStageAmbiguous):
            ReportGenerationStageRepository(session).claim(_stage())


def test_changed_prompt_or_section_input_fingerprint_creates_distinct_stage(engine):
    with Session(engine) as session:
        repo = ReportGenerationStageRepository(session)
        first = repo.claim(_stage())
        changed_input = repo.claim(
            _stage(
                id="stage-2",
                operation_key="operation-2",
                input_fingerprint="sha256:section-input-v2",
            )
        )
        changed_prompt = repo.claim(
            _stage(
                id="stage-3",
                operation_key="operation-3",
                prompt_version="narrative-v2",
            )
        )
        session.commit()

    assert {first.id, changed_input.id, changed_prompt.id} == {
        "stage-1",
        "stage-2",
        "stage-3",
    }
