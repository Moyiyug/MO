"""Frozen pre-Alembic SQLite in-place upgrades (formerly in ``storage/db.py``).

Do not edit: these are a historical record. They run only from migration
``0016_legacy_sqlite_patches`` (SQLite only, every step idempotent via PRAGMA checks), so a
database created before Alembic, or one that skipped a hand patch, ends up identical to a
fresh one. New schema changes go in a new Alembic revision, never here.
"""

from __future__ import annotations

from sqlalchemy.engine import Engine


def upgrade_sqlite_report_snapshot_columns(engine: Engine) -> None:
    """Add nullable reader-ready columns to an existing SQLite snapshot table."""
    if engine.dialect.name != "sqlite":
        return

    column_definitions = {
        "conclusion_status": "TEXT",
        "reading_time_minutes": "INTEGER",
        "narrative_workflow_version": "TEXT",
        "reader_ready": "BOOLEAN",
        "output_language": "TEXT",
        "support_manifest": "JSON",
        "reader_contract_version": "TEXT",
    }
    with engine.begin() as connection:
        existing_columns = {
            row[1]
            for row in connection.exec_driver_sql("PRAGMA table_info(report_snapshots)")
        }
        for name, column_type in column_definitions.items():
            if name not in existing_columns:
                connection.exec_driver_sql(
                    f"ALTER TABLE report_snapshots ADD COLUMN {name} {column_type}"
                )


def upgrade_sqlite_report_generation_stage_route(engine: Engine) -> None:
    """Add the logical route to legacy durable-stage identity boundaries."""
    if engine.dialect.name != "sqlite":
        return

    with engine.begin() as connection:
        table_exists = connection.exec_driver_sql(
            "SELECT 1 FROM sqlite_master "
            "WHERE type = 'table' AND name = 'report_generation_stages'"
        ).first()
        if table_exists is None:
            return
        existing_columns = {
            row[1]
            for row in connection.exec_driver_sql(
                "PRAGMA table_info(report_generation_stages)"
            )
        }

        def normalize_legacy_paid_rows() -> None:
            connection.exec_driver_sql(
                """
                UPDATE report_generation_stages
                SET
                    status = 'needs_review',
                    error_summary = 'Narrative generation stage requires review'
                WHERE logical_route = 'legacy'
                    AND status = 'running'
                    AND stage_name IN (
                    'outline_candidate',
                    'section_write',
                    'section_grounding_regeneration',
                    'section_pedagogy_regeneration',
                    'grounding_review',
                    'pedagogy_review',
                    'constrained_editor'
                )
                """
            )
            connection.exec_driver_sql(
                """
                UPDATE report_generation_stages
                SET logical_route = CASE
                    WHEN stage_name = 'outline_candidate'
                        THEN 'report_outline'
                    WHEN stage_name IN (
                        'section_write',
                        'section_grounding_regeneration',
                        'section_pedagogy_regeneration'
                    ) THEN 'report_section'
                    WHEN stage_name = 'grounding_review'
                        THEN 'report_grounding'
                    WHEN stage_name = 'pedagogy_review'
                        THEN 'report_pedagogy'
                    WHEN stage_name = 'constrained_editor'
                        THEN 'report_editor'
                    ELSE logical_route
                END
                WHERE logical_route = 'legacy'
                """
            )

        if "logical_route" in existing_columns:
            normalize_legacy_paid_rows()
        else:
            _rebuild_stage_route_table(connection, normalize_legacy_paid_rows)
    upgrade_sqlite_stage_validation_status(engine)
    upgrade_sqlite_failure_data_columns(engine)


def _rebuild_stage_route_table(connection, normalize_legacy_paid_rows) -> None:
    # SQLite cannot drop the old anonymous unique auto-index. Rebuild the
        # table so route changes create a distinct durable ownership boundary.
        connection.exec_driver_sql(
            """
            CREATE TABLE report_generation_stages_route_upgrade (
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
            )
            """
        )
        connection.exec_driver_sql(
            """
            INSERT INTO report_generation_stages_route_upgrade (
                id, operation_key, task_id, plan_version,
                artifact_source_fingerprint, stage_name, section_key,
                input_fingerprint, prompt_version, logical_route,
                model_profile_id, status, attempt_number, structured_output,
                output_fingerprint, error_summary, created_at, updated_at
            )
            SELECT
                id, operation_key, task_id, plan_version,
                artifact_source_fingerprint, stage_name, section_key,
                input_fingerprint, prompt_version,
                CASE
                    WHEN stage_name = 'outline_candidate'
                        THEN 'report_outline'
                    WHEN stage_name IN (
                        'section_write',
                        'section_grounding_regeneration',
                        'section_pedagogy_regeneration'
                    ) THEN 'report_section'
                    WHEN stage_name = 'grounding_review'
                        THEN 'report_grounding'
                    WHEN stage_name = 'pedagogy_review'
                        THEN 'report_pedagogy'
                    WHEN stage_name = 'constrained_editor'
                        THEN 'report_editor'
                    ELSE 'legacy'
                END,
                model_profile_id,
                CASE
                    WHEN status = 'running' AND stage_name IN (
                        'outline_candidate',
                        'section_write',
                        'section_grounding_regeneration',
                        'section_pedagogy_regeneration',
                        'grounding_review',
                        'pedagogy_review',
                        'constrained_editor'
                    ) THEN 'needs_review'
                    ELSE status
                END,
                attempt_number, structured_output, output_fingerprint,
                CASE
                    WHEN status = 'running' AND stage_name IN (
                        'outline_candidate',
                        'section_write',
                        'section_grounding_regeneration',
                        'section_pedagogy_regeneration',
                        'grounding_review',
                        'pedagogy_review',
                        'constrained_editor'
                    ) THEN 'Narrative generation stage requires review'
                    ELSE error_summary
                END,
                created_at, updated_at
            FROM report_generation_stages
            """
        )
        connection.exec_driver_sql("DROP TABLE report_generation_stages")
        connection.exec_driver_sql(
            "ALTER TABLE report_generation_stages_route_upgrade "
            "RENAME TO report_generation_stages"
        )
        for column in (
            "operation_key", "task_id", "plan_version", "stage_name",
            "section_key", "status", "created_at", "updated_at",
        ):
            connection.exec_driver_sql(
                "CREATE INDEX "
                f"ix_report_generation_stages_{column} "
                f"ON report_generation_stages ({column})"
            )
        normalize_legacy_paid_rows()


def upgrade_sqlite_repo_ingest_budget_column(engine: Engine) -> None:
    """Add the nullable per-repo budget grant column."""
    if engine.dialect.name != "sqlite":
        return
    with engine.begin() as connection:
        table_exists = connection.exec_driver_sql(
            "SELECT 1 FROM sqlite_master "
            "WHERE type = 'table' AND name = 'repo_ingest_records'"
        ).first()
        if table_exists is None:
            return
        existing_columns = {
            row[1]
            for row in connection.exec_driver_sql("PRAGMA table_info(repo_ingest_records)")
        }
        if "budget" not in existing_columns:
            connection.exec_driver_sql(
                "ALTER TABLE repo_ingest_records ADD COLUMN budget JSON"
            )


def upgrade_sqlite_report_operation_contract(engine: Engine) -> None:
    """Remember the reader-contract mode on an in-flight generation operation."""
    if engine.dialect.name != "sqlite":
        return
    with engine.begin() as connection:
        table_exists = connection.exec_driver_sql(
            "SELECT 1 FROM sqlite_master "
            "WHERE type = 'table' AND name = 'report_generation_operations'"
        ).first()
        if table_exists is None:
            return
        existing_columns = {
            row[1]
            for row in connection.exec_driver_sql(
                "PRAGMA table_info(report_generation_operations)"
            )
        }
        if "reader_contract_version" not in existing_columns:
            connection.exec_driver_sql(
                "ALTER TABLE report_generation_operations "
                "ADD COLUMN reader_contract_version TEXT"
            )


def upgrade_sqlite_stage_validation_status(engine: Engine) -> None:
    """Add the acceptance column without marking old rows accepted."""
    if engine.dialect.name != "sqlite":
        return
    with engine.begin() as connection:
        exists = connection.exec_driver_sql(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'report_generation_stages'"
        ).first()
        if exists is None:
            return
        columns = {
            row[1]
            for row in connection.exec_driver_sql("PRAGMA table_info(report_generation_stages)")
        }
        if "output_validation_status" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE report_generation_stages ADD COLUMN output_validation_status TEXT"
            )


def upgrade_sqlite_failure_data_columns(engine: Engine) -> None:
    """Add the nullable failure snapshot without rewriting old rows."""
    if engine.dialect.name != "sqlite":
        return
    with engine.begin() as connection:
        for table in ("report_generation_stages", "execution_boundaries"):
            exists = connection.exec_driver_sql(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                (table,),
            ).first()
            if exists is None:
                continue
            columns = {
                row[1]
                for row in connection.exec_driver_sql(f"PRAGMA table_info({table})")
            }
            if "failure_data" not in columns:
                connection.exec_driver_sql(
                    f"ALTER TABLE {table} ADD COLUMN failure_data JSON"
                )


def upgrade_sqlite_report_budget_columns(engine: Engine) -> None:
    """Add grant links without rewriting existing reservation or ledger rows."""
    if engine.dialect.name != "sqlite":
        return
    additions = {
        "report_call_reservations": {"grant_id": "TEXT"},
        "report_transport_ledger": {"grant_id": "TEXT", "stage_key": "TEXT"},
    }
    with engine.begin() as connection:
        for table, columns in additions.items():
            exists = connection.exec_driver_sql(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                (table,),
            ).first()
            if exists is None:
                continue
            present = {
                row[1]
                for row in connection.exec_driver_sql(f"PRAGMA table_info({table})")
            }
            for name, column_type in columns.items():
                if name not in present:
                    connection.exec_driver_sql(
                        f"ALTER TABLE {table} ADD COLUMN {name} {column_type}"
                    )


def _stage_unique_includes_attempt(create_sql: str) -> bool:
    """True only when the UNIQUE (...) clause lists attempt_number."""
    lowered = create_sql.lower()
    marker = lowered.find("uq_report_generation_stage_input")
    unique_at = lowered.find("unique", marker if marker >= 0 else 0)
    if unique_at < 0:
        return False
    paren = lowered.find("(", unique_at)
    if paren < 0:
        return False
    depth = 0
    for index in range(paren, len(lowered)):
        character = lowered[index]
        if character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
            if depth == 0:
                return "attempt_number" in lowered[paren:index]
    return False


_STAGE_ATTEMPT_COLUMNS = (
    "id",
    "operation_key",
    "task_id",
    "plan_version",
    "artifact_source_fingerprint",
    "stage_name",
    "section_key",
    "input_fingerprint",
    "prompt_version",
    "logical_route",
    "model_profile_id",
    "status",
    "attempt_number",
    "structured_output",
    "output_fingerprint",
    "error_summary",
    "output_validation_status",
    "failure_data",
    "created_at",
    "updated_at",
)


def upgrade_sqlite_stage_attempt_identity(engine: Engine) -> None:
    """Let one stable input keep its failed row and append an approved attempt.

    Historical fingerprints and stage keys are copied unchanged. needs_review
    and unknown rows stay. The rebuild runs on the engine it is given.
    """
    if engine.dialect.name != "sqlite":
        return
    with engine.begin() as connection:
        row = connection.exec_driver_sql(
            "SELECT sql FROM sqlite_master "
            "WHERE type = 'table' AND name = 'report_generation_stages'"
        ).first()
        if row is None or not row[0]:
            return
        if _stage_unique_includes_attempt(str(row[0])):
            return
        present = {
            info[1]
            for info in connection.exec_driver_sql(
                "PRAGMA table_info(report_generation_stages)"
            )
        }
        connection.exec_driver_sql(
            """
            CREATE TABLE report_generation_stages_attempt_upgrade (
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
                output_validation_status TEXT,
                failure_data JSON,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL,
                CONSTRAINT uq_report_generation_stage_input UNIQUE (
                    task_id, plan_version, artifact_source_fingerprint,
                    stage_name, section_key, input_fingerprint, prompt_version,
                    logical_route, model_profile_id, attempt_number
                )
            )
            """
        )
        selected = [
            column if column in present else f"NULL AS {column}"
            for column in _STAGE_ATTEMPT_COLUMNS
        ]
        connection.exec_driver_sql(
            "INSERT INTO report_generation_stages_attempt_upgrade ("
            + ", ".join(_STAGE_ATTEMPT_COLUMNS)
            + ") SELECT "
            + ", ".join(selected)
            + " FROM report_generation_stages"
        )
        connection.exec_driver_sql("DROP TABLE report_generation_stages")
        connection.exec_driver_sql(
            "ALTER TABLE report_generation_stages_attempt_upgrade "
            "RENAME TO report_generation_stages"
        )
        for column in (
            "operation_key",
            "task_id",
            "plan_version",
            "stage_name",
            "section_key",
            "status",
            "output_validation_status",
            "created_at",
            "updated_at",
        ):
            connection.exec_driver_sql(
                "CREATE INDEX "
                f"ix_report_generation_stages_{column} "
                f"ON report_generation_stages ({column})"
            )


ALL_PATCHES = (
    upgrade_sqlite_report_snapshot_columns,
    upgrade_sqlite_report_generation_stage_route,
    upgrade_sqlite_repo_ingest_budget_column,
    upgrade_sqlite_report_operation_contract,
    upgrade_sqlite_stage_validation_status,
    upgrade_sqlite_failure_data_columns,
    upgrade_sqlite_report_budget_columns,
    upgrade_sqlite_stage_attempt_identity,
)


def apply_all(engine: Engine) -> None:
    for patch in ALL_PATCHES:
        patch(engine)
