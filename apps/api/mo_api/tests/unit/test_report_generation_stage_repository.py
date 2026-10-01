from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from mo_api.models.report_generation_stage import (
    ReportGenerationStageResult,
    ReportGenerationStageStatus,
)
from mo_api.storage.report_v3_repository import (
    ReportGenerationStageAmbiguous,
    ReportGenerationStageRepository,
)
from mo_api.storage.tables import ReportGenerationStageTable, TaskTable


NOW = datetime.now(timezone.utc)


def _stage(
    *,
    id: str = "stage-1",
    operation_key: str = "operation-1",
    input_fingerprint: str = "sha256:section-input-v1",
    prompt_version: str = "narrative-v1",
    logical_route: str = "report_section",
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
        logical_route=logical_route,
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
            logical_route=stage.logical_route,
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
                logical_route=duplicate.logical_route,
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
        changed_route = repo.claim(
            _stage(
                id="stage-4",
                operation_key="operation-4",
                logical_route="report_section_v2",
            )
        )
        session.commit()

    assert {first.id, changed_input.id, changed_prompt.id, changed_route.id} == {
        "stage-1",
        "stage-2",
        "stage-3",
        "stage-4",
    }


def test_needs_review_persists_safe_failure_data(engine):
    from mo_api.services.report_generation_failure import (
        failure_data_payload,
        failure_for_output,
    )

    failure = failure_for_output(
        stage_name="section_write",
        section_key="method_comparison",
        issue_codes=("DUPLICATE_JSON_KEY",),
    )
    payload = failure_data_payload(
        failure,
        stage_id="stage-1",
        provider_meta={
            "response_arrived": True,
            "finish_reason": "stop",
            "token_usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4},
            "body": "sk-live-secret-value C:\\Users\\Admin\\secret.py",
        },
    )
    with Session(engine) as session:
        repo = ReportGenerationStageRepository(session)
        stage = repo.claim(_stage())
        repo.mark_needs_review(
            stage.id,
            error_summary="provider said the hidden body",
            failure_data=payload,
            updated_at=NOW,
        )
        session.commit()
    with Session(engine) as session:
        row = session.get(ReportGenerationStageTable, "stage-1")
    assert row is not None
    assert row.failure_data["code"] == "MODEL_OUTPUT_CONTRACT_INVALID"
    assert row.failure_data["request_state"] == "response_recorded"
    assert row.failure_data["section_key"] == "method_comparison"
    assert "DUPLICATE_JSON_KEY" in row.failure_data["issue_codes"]
    assert row.failure_data["stage_id"] == "stage-1"
    assert row.failure_data["finish_reason"] == "stop"
    assert row.error_summary == "Narrative generation stage requires review"
    blob = str(row.failure_data)
    assert "sk-live-secret-value" not in blob
    assert "Users\\Admin" not in blob
    assert "body" not in row.failure_data


def test_old_stage_rows_gain_a_null_failure_snapshot(tmp_path):
    from sqlalchemy import create_engine

    from mo_api.storage.db import upgrade_sqlite_failure_data_columns

    path = tmp_path / "legacy-failure.sqlite"
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            """
            CREATE TABLE report_generation_stages (
                id TEXT PRIMARY KEY,
                status TEXT NOT NULL
            )
            """
        )
        connection.exec_driver_sql(
            """
            CREATE TABLE execution_boundaries (
                interrupt_id TEXT PRIMARY KEY,
                failure_code TEXT
            )
            """
        )
        connection.exec_driver_sql(
            "INSERT INTO report_generation_stages (id, status) VALUES ('old-1', 'needs_review')"
        )
        connection.exec_driver_sql(
            "INSERT INTO execution_boundaries (interrupt_id, failure_code) VALUES ('old-b', 'GENERATION_INTERNAL_ERROR')"
        )
    upgrade_sqlite_failure_data_columns(engine)
    upgrade_sqlite_failure_data_columns(engine)
    with engine.connect() as connection:
        stage = connection.exec_driver_sql(
            "SELECT failure_data FROM report_generation_stages WHERE id = 'old-1'"
        ).scalar_one()
        boundary = connection.exec_driver_sql(
            "SELECT failure_data FROM execution_boundaries WHERE interrupt_id = 'old-b'"
        ).scalar_one()
    assert stage is None
    assert boundary is None


def test_claim_returns_completed_winner_after_unique_conflict_reread(
    engine, monkeypatch
):
    with Session(engine) as winner_session:
        winner_repo = ReportGenerationStageRepository(winner_session)
        winner = winner_repo.claim(_stage(id="stage-winner", operation_key="op-winner"))
        completed = winner_repo.complete(
            winner.id,
            structured_output={"title": "winner"},
            output_fingerprint="sha256:winner",
            completed_at=NOW,
        )
        winner_session.commit()

    with Session(engine) as contender_session:
        contender_repo = ReportGenerationStageRepository(contender_session)
        find_row = contender_repo._find_row
        first_lookup = True

        def stale_once(**boundary):
            nonlocal first_lookup
            if first_lookup:
                first_lookup = False
                return None
            return find_row(**boundary)

        monkeypatch.setattr(contender_repo, "_find_row", stale_once)
        claimed = contender_repo.claim(
            _stage(id="stage-contender", operation_key="op-contender")
        )

    assert claimed == completed


def test_duplicate_claim_conflict_preserves_uncommitted_outer_work(engine, monkeypatch):
    with Session(engine) as winner_session:
        ReportGenerationStageRepository(winner_session).claim(
            _stage(id="stage-winner", operation_key="op-winner")
        )
        winner_session.commit()

    with Session(engine) as contender_session:
        contender_session.add(TaskTable(id="outer-task", goal="keep", status="PLANNING"))
        contender_repo = ReportGenerationStageRepository(contender_session)
        find_row = contender_repo._find_row
        first_lookup = True

        def stale_once(**boundary):
            nonlocal first_lookup
            if first_lookup:
                first_lookup = False
                return None
            return find_row(**boundary)

        monkeypatch.setattr(contender_repo, "_find_row", stale_once)
        with pytest.raises(ReportGenerationStageAmbiguous):
            contender_repo.claim(
                _stage(id="stage-contender", operation_key="op-contender")
            )
        contender_session.commit()

    with Session(engine) as verification_session:
        assert verification_session.get(TaskTable, "outer-task") is not None


def test_approved_attempt_appends_without_deleting_needs_review(engine):
    with Session(engine) as session:
        repo = ReportGenerationStageRepository(session)
        failed = repo.claim(_stage())
        repo.mark_needs_review(
            failed.id,
            error_summary="provider outcome unknown",
            updated_at=NOW,
        )
        retry = _stage(id="stage-2", operation_key="operation-2")
        appended = repo.claim(retry.model_copy(update={"attempt_number": 2}))
        saved = repo.complete(
            appended.id,
            structured_output={"title": "recovered"},
            output_fingerprint="sha256:recovered",
            completed_at=NOW,
        )
        session.commit()
        reused = repo.find_reusable(
            task_id=failed.task_id,
            plan_version=failed.plan_version,
            artifact_source_fingerprint=failed.artifact_source_fingerprint,
            stage_name=failed.stage_name,
            section_key=failed.section_key,
            input_fingerprint=failed.input_fingerprint,
            prompt_version=failed.prompt_version,
            logical_route=failed.logical_route,
            model_profile_id=failed.model_profile_id,
        )
        stored_v1 = repo.read_stored_input_fingerprint(failed.id, version=1)
        stored_v2 = repo.read_stored_input_fingerprint(failed.id, version=2)
        kept = repo.get(failed.id)

    assert appended.id == "stage-2"
    assert appended.attempt_number == 2
    assert kept is not None
    assert kept.status is ReportGenerationStageStatus.NEEDS_REVIEW
    assert kept.input_fingerprint == "sha256:section-input-v1"
    assert reused == saved
    assert stored_v1 == kept.input_fingerprint
    assert stored_v2 == kept.input_fingerprint
    with pytest.raises(ValueError):
        repo.read_stored_input_fingerprint(failed.id, version=3)


def test_same_approved_attempt_has_one_winner(engine):
    from concurrent.futures import ThreadPoolExecutor

    from sqlmodel import select

    def claim_once(number: int):
        with Session(engine) as session:
            repo = ReportGenerationStageRepository(session)
            try:
                claimed = repo.claim(
                    _stage(id=f"race-{number}", operation_key=f"race-op-{number}")
                )
                session.commit()
                return "won", claimed.id
            except ReportGenerationStageAmbiguous:
                return "ambiguous", None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(claim_once, (1, 2)))

    assert sorted(item[0] for item in results) == ["ambiguous", "won"]
    with Session(engine) as session:
        rows = session.exec(select(ReportGenerationStageTable)).all()
    assert len(rows) == 1
    assert rows[0].attempt_number == 1
    assert rows[0].input_fingerprint == "sha256:section-input-v1"


def test_attempt_migration_on_a_copy_preserves_historical_rows(tmp_path):
    import shutil
    import sqlite3

    from sqlalchemy import create_engine

    from mo_api.storage.db import upgrade_sqlite_stage_attempt_identity

    source = tmp_path / "historical.sqlite"
    copied = tmp_path / "historical-copy.sqlite"
    connection = sqlite3.connect(source)
    connection.executescript(
        """
        CREATE TABLE report_generation_stages (
            id TEXT NOT NULL PRIMARY KEY,
            operation_key TEXT NOT NULL,
            task_id TEXT NOT NULL,
            plan_version INTEGER NOT NULL,
            artifact_source_fingerprint TEXT NOT NULL,
            stage_name TEXT NOT NULL,
            section_key TEXT NOT NULL,
            input_fingerprint TEXT NOT NULL,
            prompt_version TEXT NOT NULL,
            logical_route TEXT NOT NULL,
            model_profile_id TEXT NOT NULL,
            status TEXT NOT NULL,
            attempt_number INTEGER NOT NULL,
            structured_output JSON,
            output_fingerprint TEXT,
            error_summary TEXT,
            created_at DATETIME NOT NULL,
            updated_at DATETIME NOT NULL,
            CONSTRAINT uq_report_generation_stage_input UNIQUE (
                task_id, plan_version, artifact_source_fingerprint,
                stage_name, section_key, input_fingerprint, prompt_version,
                logical_route, model_profile_id
            )
        );
        INSERT INTO report_generation_stages VALUES (
            'needs-review-row', 'op', 'task-old', 1, 'sha256:artifacts',
            'section_write', 'method_comparison', 'sha256:historical-input',
            'narrative-v1', 'report.section', 'fast-profile', 'needs_review',
            1, NULL, NULL, 'Narrative generation stage requires review',
            '2026-09-27T00:00:00', '2026-09-27T00:00:00'
        );
        INSERT INTO report_generation_stages VALUES (
            'failed-row', 'op', 'task-old', 1, 'sha256:artifacts',
            'section_write', 'conclusion', 'sha256:other-input',
            'narrative-v1', 'report.section', 'fast-profile', 'failed',
            1, NULL, NULL, 'Narrative generation stage requires review',
            '2026-09-27T00:00:00', '2026-09-27T00:00:00'
        );
        """
    )
    connection.commit()
    original_sql = connection.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'report_generation_stages'"
    ).fetchone()[0]
    connection.close()
    shutil.copy(source, copied)
    upgraded = create_engine(f"sqlite:///{copied}")
    upgrade_sqlite_stage_attempt_identity(upgraded)
    upgraded.dispose()
    untouched = sqlite3.connect(source)
    assert (
        untouched.execute(
            "SELECT sql FROM sqlite_master WHERE name = 'report_generation_stages'"
        ).fetchone()[0]
        == original_sql
    )
    assert untouched.execute("SELECT COUNT(*) FROM report_generation_stages").fetchone()[0] == 2
    untouched.close()
    migrated = sqlite3.connect(copied)
    migrated_sql = migrated.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'report_generation_stages'"
    ).fetchone()[0]
    assert "attempt_number" in migrated_sql.split("UNIQUE", 1)[1]
    kept = migrated.execute(
        "SELECT status, input_fingerprint FROM report_generation_stages WHERE id = 'needs-review-row'"
    ).fetchone()
    failed = migrated.execute(
        "SELECT status, input_fingerprint FROM report_generation_stages WHERE id = 'failed-row'"
    ).fetchone()
    assert kept == ("needs_review", "sha256:historical-input")
    assert failed == ("failed", "sha256:other-input")
    migrated.execute(
        """
        INSERT INTO report_generation_stages (
            id, operation_key, task_id, plan_version, artifact_source_fingerprint,
            stage_name, section_key, input_fingerprint, prompt_version,
            logical_route, model_profile_id, status, attempt_number,
            created_at, updated_at
        ) VALUES (
            'attempt-2', 'op-2', 'task-old', 1, 'sha256:artifacts',
            'section_write', 'method_comparison', 'sha256:historical-input',
            'narrative-v1', 'report.section', 'fast-profile', 'running',
            2, '2026-09-29T00:00:00', '2026-09-29T00:00:00'
        )
        """
    )
    migrated.commit()
    assert migrated.execute("SELECT COUNT(*) FROM report_generation_stages").fetchone()[0] == 3
    migrated.close()
