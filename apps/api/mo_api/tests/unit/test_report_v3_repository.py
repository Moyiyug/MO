from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlmodel import SQLModel, Session, create_engine

from mo_api.models.enums import OutputLanguage
from mo_api.models.report_v3 import (
    ArtifactReference,
    GapSummary,
    PublicationLevel,
    QualityDimension,
    QualityDimensionResult,
    ReportFeedback,
    ReportQualityEvaluation,
    ReportSnapshot,
    ReportSnapshotProvenance,
    ReportSnapshotStatus,
)
from mo_api.models.reader_report import ReportConclusionStatus
from mo_api.storage.db import (
    upgrade_sqlite_report_generation_stage_route,
    upgrade_sqlite_report_snapshot_columns,
)
from mo_api.models.research_artifact import ArtifactType, AuthoringSource
from mo_api.models.research_generation import GenerationOperationStatus, ResearchGenerationOperation
from mo_api.storage.report_v3_repository import (
    GenerationOperationAmbiguous,
    ReportFeedbackRepository,
    ReportQualityEvaluationRepository,
    ReportSnapshotRepository,
    ResearchGenerationOperationRepository,
    SnapshotVersionConflict,
)
from mo_api.storage.tables import (
    ReportGenerationStageTable,
    ReportSnapshotTable,
)


NOW = datetime.now(timezone.utc)


def _snapshot(task_id: str = "t1") -> ReportSnapshot:
    return ReportSnapshot(
        id=uuid.uuid4().hex, task_id=task_id, version=1, report_template="method_selection",
        artifact_references=[ArtifactReference(artifact_type=ArtifactType.RESEARCH_BRIEF, artifact_id="a1", version=1)],
        sections=[], markdown="# Report", status=ReportSnapshotStatus.DRAFT,
        provenance=ReportSnapshotProvenance(renderer_name="v3", renderer_version="1", source_fingerprint="sha256:x"),
        created_at=NOW,
    )


def _evaluation(snapshot_id: str = "s1") -> ReportQualityEvaluation:
    return ReportQualityEvaluation(
        id="q1", snapshot_id=snapshot_id, task_id="t1", evaluator_version="deterministic-v1",
        deterministic_gate_passed=True,
        dimensions=[QualityDimensionResult(dimension=item, score=80) for item in QualityDimension],
        aggregate_score=80, created_at=NOW,
    )


def _operation(status=GenerationOperationStatus.RUNNING, fingerprint="sha256:x"):
    return ResearchGenerationOperation(
        operation_key="operation-1", task_id="t1", owner="worker-1",
        target_kind="report", target_key="full", input_fingerprint=fingerprint,
        status=status, started_at=NOW,
    )


def test_snapshot_versions_append_and_reject_stale_base(engine):
    with Session(engine) as session:
        repo = ReportSnapshotRepository(session)
        first = repo.create_next(_snapshot())
        session.commit()
        second = repo.create_next(_snapshot(), expected_base_version=1)
        session.commit()
        assert [item.version for item in repo.list_versions("t1")] == [2, 1]
        assert second.supersedes_id == first.id
        with pytest.raises(SnapshotVersionConflict):
            repo.create_next(_snapshot(), expected_base_version=1)


def test_snapshot_reader_metadata_round_trips_with_legacy_rows(engine):
    legacy = _snapshot("legacy-task")
    with Session(engine) as session:
        session.add(
            ReportSnapshotTable(
                id=legacy.id,
                task_id=legacy.task_id,
                version=legacy.version,
                schema_version=legacy.schema_version,
                report_template=legacy.report_template,
                artifact_references=[],
                sections=[],
                markdown=legacy.markdown,
                pending_warnings=[],
                dependency_warnings=[],
                status=legacy.status.value,
                provenance=legacy.provenance.model_dump(mode="json"),
                created_at=legacy.created_at,
            )
        )
        session.commit()
        restored_legacy = ReportSnapshotRepository(session).get_latest("legacy-task")

        reader_ready = _snapshot("reader-task").model_copy(
            update={
                "conclusion_status": ReportConclusionStatus.CONDITIONAL,
                "reading_time_minutes": 12,
                "narrative_workflow_version": "reader-v1",
                "reader_ready": True,
                "output_language": OutputLanguage.EN,
            }
        )
        created = ReportSnapshotRepository(session).create_next(reader_ready)
        session.commit()
        restored_reader_ready = ReportSnapshotRepository(session).get_by_id(created.id)

    assert restored_legacy is not None
    assert restored_legacy.conclusion_status is None
    assert restored_legacy.reading_time_minutes is None
    assert restored_legacy.narrative_workflow_version is None
    assert restored_legacy.reader_ready is False
    assert restored_reader_ready is not None
    assert restored_reader_ready.conclusion_status is ReportConclusionStatus.CONDITIONAL
    assert restored_reader_ready.reading_time_minutes == 12
    assert restored_reader_ready.narrative_workflow_version == "reader-v1"
    assert restored_reader_ready.reader_ready is True
    assert restored_reader_ready.output_language.value == "en"


def test_snapshot_publication_fields_round_trip_and_legacy_rows_stay_empty(engine):
    source = _snapshot("pub-task").model_copy(
        update={
            "publication_level": PublicationLevel.READER_READY_WITH_GAPS,
            "gap_summary": GapSummary(
                claims=4,
                supported=2,
                contradicted=1,
                insufficient=1,
                critical_not_supported=1,
                unverified_links=0,
                ledger_level=PublicationLevel.READER_READY_WITH_GAPS,
            ),
        }
    )
    with Session(engine) as session:
        created = ReportSnapshotRepository(session).create_next(source)
        session.commit()
        restored = ReportSnapshotRepository(session).get_by_id(created.id)
        bare = ReportSnapshotRepository(session).create_next(_snapshot("bare-task"))
        session.commit()
        restored_bare = ReportSnapshotRepository(session).get_by_id(bare.id)

    assert restored is not None
    assert restored.publication_level is PublicationLevel.READER_READY_WITH_GAPS
    assert restored.gap_summary == source.gap_summary
    assert restored_bare is not None
    assert restored_bare.publication_level is None
    assert restored_bare.gap_summary is None


def test_snapshot_column_upgrade_adds_only_missing_nullable_columns(tmp_path):
    legacy_engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with legacy_engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE report_snapshots (id TEXT PRIMARY KEY, task_id TEXT NOT NULL)"
        )

    upgrade_sqlite_report_snapshot_columns(legacy_engine)
    upgrade_sqlite_report_snapshot_columns(legacy_engine)

    with legacy_engine.connect() as connection:
        column_names = {
            row[1]
            for row in connection.exec_driver_sql("PRAGMA table_info(report_snapshots)")
        }

    assert {
        "conclusion_status",
        "reading_time_minutes",
        "narrative_workflow_version",
        "reader_ready",
        "output_language",
    } <= column_names


def test_generation_stage_route_upgrade_rebuilds_legacy_unique_boundary(tmp_path):
    legacy_engine = create_engine(f"sqlite:///{tmp_path / 'legacy-stages.db'}")
    with legacy_engine.begin() as connection:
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
            INSERT INTO report_generation_stages VALUES (
                'old', 'op-old', 't1', 1, 'artifact', 'outline', '',
                'input', 'prompt', 'profile', 'completed', 1, NULL, NULL,
                NULL, '2026-01-01', '2026-01-01'
            )
            """
        )

    upgrade_sqlite_report_generation_stage_route(legacy_engine)
    upgrade_sqlite_report_generation_stage_route(legacy_engine)

    with legacy_engine.begin() as connection:
        restored_route = connection.exec_driver_sql(
            "SELECT logical_route FROM report_generation_stages WHERE id = 'old'"
        ).scalar_one()
        connection.exec_driver_sql(
            """
            INSERT INTO report_generation_stages (
                id, operation_key, task_id, plan_version,
                artifact_source_fingerprint, stage_name, section_key,
                input_fingerprint, prompt_version, logical_route,
                model_profile_id, status, attempt_number, created_at, updated_at
            ) VALUES (
                'new', 'op-new', 't1', 1, 'artifact', 'outline', '',
                'input', 'prompt', 'report_outline', 'profile', 'running', 1,
                '2026-01-01', '2026-01-01'
            )
            """
        )

    assert restored_route == "legacy"


def test_generation_stage_route_upgrade_normalizes_prior_legacy_route_schema(
    tmp_path,
):
    engine = create_engine(f"sqlite:///{tmp_path / 'prior-route-upgrade.db'}")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(
            ReportGenerationStageTable(
                id="legacy-running",
                operation_key="legacy-operation",
                task_id="t1",
                plan_version=1,
                artifact_source_fingerprint="sha256:artifact",
                stage_name="outline_candidate",
                section_key="",
                input_fingerprint="sha256:legacy-input",
                prompt_version="prompt-v1",
                logical_route="legacy",
                model_profile_id="writer",
                status="running",
                attempt_number=1,
                created_at=NOW,
                updated_at=NOW,
            )
        )
        session.add(
            ReportGenerationStageTable(
                id="current-running",
                operation_key="current-operation",
                task_id="t1",
                plan_version=1,
                artifact_source_fingerprint="sha256:artifact",
                stage_name="outline_candidate",
                section_key="",
                input_fingerprint="sha256:current-input",
                prompt_version="prompt-v1",
                logical_route="report_outline",
                model_profile_id="writer",
                status="running",
                attempt_number=1,
                created_at=NOW,
                updated_at=NOW,
            )
        )
        session.commit()

    upgrade_sqlite_report_generation_stage_route(engine)

    with Session(engine) as session:
        restored = session.get(ReportGenerationStageTable, "legacy-running")
        current = session.get(ReportGenerationStageTable, "current-running")
    assert restored.logical_route == "report_outline"
    assert restored.status == "needs_review"
    assert restored.error_summary == "Narrative generation stage requires review"
    assert current.logical_route == "report_outline"
    assert current.status == "running"


def test_snapshot_output_language_survives_repository_restart(tmp_path):
    database_path = tmp_path / "snapshot-restart.db"
    database_url = f"sqlite:///{database_path}"
    first_engine = create_engine(database_url)
    SQLModel.metadata.create_all(first_engine)
    snapshot = _snapshot("restart-task").model_copy(
        update={"output_language": OutputLanguage.ZH}
    )

    with Session(first_engine) as session:
        created = ReportSnapshotRepository(session).create_next(snapshot)
        session.commit()
    first_engine.dispose()

    second_engine = create_engine(database_url)
    with Session(second_engine) as session:
        restored = ReportSnapshotRepository(session).get_by_id(created.id)
    second_engine.dispose()

    assert restored is not None
    assert restored.output_language.value == "zh"


def test_quality_feedback_and_operation_round_trip_without_internal_commit(engine):
    feedback = ReportFeedback(
        id="f1", task_id="t1", target_kind="artifact", target_key="research_brief",
        base_version=1, feedback="improve", idempotency_key="feedback-1",
        authoring_source=AuthoringSource.USER_REVISION, created_at=NOW,
    )
    with Session(engine) as session:
        quality_repo = ReportQualityEvaluationRepository(session)
        feedback_repo = ReportFeedbackRepository(session)
        operation_repo = ResearchGenerationOperationRepository(session)
        quality_repo.add(_evaluation())
        feedback_repo.add(feedback)
        operation_repo.claim(_operation())
        session.commit()
        assert quality_repo.get("q1").evaluator_version == "deterministic-v1"
        assert feedback_repo.get_by_idempotency_key("t1", "feedback-1").id == "f1"
        assert operation_repo.get("operation-1").status is GenerationOperationStatus.RUNNING


def test_completed_same_fingerprint_is_reused_and_ambiguous_attempt_is_blocked(engine):
    with Session(engine) as session:
        repo = ResearchGenerationOperationRepository(session)
        repo.claim(_operation())
        repo.complete("operation-1", result_artifact_ids=["a1"], result_snapshot_id="s1", completed_at=NOW)
        session.commit()
        reused = repo.claim(_operation(fingerprint="sha256:x"))
        assert reused.status is GenerationOperationStatus.COMPLETED
        assert reused.result_snapshot_id == "s1"
        with pytest.raises(GenerationOperationAmbiguous):
            repo.claim(_operation(fingerprint="sha256:other"))


def test_needs_review_operation_blocks_retry_before_model_work(engine):
    with Session(engine) as session:
        repo = ResearchGenerationOperationRepository(session)
        repo.claim(_operation())
        repo.mark_needs_review("operation-1", error_summary="gateway failed", completed_at=NOW)
        session.commit()
        with pytest.raises(GenerationOperationAmbiguous):
            repo.claim(_operation())


def test_needs_review_sanitizes_and_bounds_long_error_summary(engine):
    with Session(engine) as session:
        repo = ResearchGenerationOperationRepository(session)
        repo.claim(_operation())
        updated = repo.mark_needs_review(
            "operation-1",
            error_summary="gateway failed: " + ("x" * 5000),
            completed_at=NOW,
        )
        session.commit()

        assert updated.status is GenerationOperationStatus.NEEDS_REVIEW
        assert updated.error_summary is not None
        assert len(updated.error_summary) <= 1000
        assert repo.get("operation-1").status is GenerationOperationStatus.NEEDS_REVIEW
