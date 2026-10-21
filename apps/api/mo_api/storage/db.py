"""数据库引擎与会话管理。

MVP 使用 SQLite。engine 在首次访问时按配置创建（lru_cache 单例），
便于测试通过覆盖 get_session 依赖注入临时库。
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from ..config import get_settings

# 确保表模型在 create_all 之前被导入注册
from . import tables as _tables  # noqa: F401
from . import agent_tables as _agent_tables  # noqa: F401
from . import repo_ingest_tables as _repo_ingest_tables  # noqa: F401


def _ensure_sqlite_dir(database_url: str) -> None:
    """对 sqlite 文件库，确保其所在目录存在。"""
    prefix = "sqlite:///"
    if database_url.startswith(prefix):
        path = database_url[len(prefix):]
        if path and path != ":memory:":
            directory = os.path.dirname(path)
            if directory:
                os.makedirs(directory, exist_ok=True)


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    database_url = settings.database_url
    _ensure_sqlite_dir(database_url)
    connect_args = (
        # timeout: wait for a concurrent writer instead of failing with "database is locked"
        # (a long report generation and a new chat message can overlap).
        {"check_same_thread": False, "timeout": 30}
        if database_url.startswith("sqlite")
        else {}
    )
    engine = create_engine(database_url, connect_args=connect_args)
    if database_url.startswith("sqlite") and ":memory:" not in database_url:
        enable_sqlite_wal(engine)
    return engine


def enable_sqlite_wal(engine: Engine) -> None:
    """Use WAL so a reader never blocks a writer.

    In the default rollback journal an open read transaction (a session that read a row
    and then awaits minutes of LLM work, e.g. a report regeneration or a learning plan)
    keeps a SHARED lock, and every commit elsewhere waits 30 s and fails with
    "database is locked". Real run: a chat turn and a paper scout failed that way while a
    section regeneration ran. WAL lets readers and the single writer proceed together.
    """
    from sqlalchemy import event

    @event.listens_for(engine, "connect")
    def _wal(dbapi_connection, _record) -> None:  # pragma: no cover - exercised via engine
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
        finally:
            cursor.close()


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


def _legacy_upgrade(engine: Engine) -> None:
    """创建所有表，并沿用就地升级把旧库带到基线。"""
    SQLModel.metadata.create_all(engine)
    upgrade_sqlite_report_snapshot_columns(engine)
    upgrade_sqlite_report_generation_stage_route(engine)
    upgrade_sqlite_repo_ingest_budget_column(engine)
    upgrade_sqlite_report_operation_contract(engine)
    upgrade_sqlite_stage_validation_status(engine)
    upgrade_sqlite_failure_data_columns(engine)
    upgrade_sqlite_report_budget_columns(engine)
    upgrade_sqlite_stage_attempt_identity(engine)


def adopt_legacy_database(engine: Engine) -> bool:
    """Business tables but no recorded revision (no or empty alembic_version): upgrade in place, stamp.

    Covers databases created before Alembic and half-stamped ones (version table created, row missing).
    Returns True when the database was adopted.
    """
    from sqlalchemy import inspect

    from .migrations import current_revision, stamp_baseline

    business = set(inspect(engine).get_table_names()) - {"alembic_version"}
    if not business or current_revision(engine) is not None:
        return False
    _legacy_upgrade(engine)   # 旧库：沿用就地升级，带到基线
    stamp_baseline(engine)
    return True


def init_db() -> None:
    """Bring the database to the Alembic head. Legacy databases are upgraded in place, then stamped."""
    from .migrations import current_revision, head_revision, upgrade_to_head

    engine = get_engine()
    adopt_legacy_database(engine)
    current = current_revision(engine)
    head = head_revision(engine)
    if current == head:
        return
    if current is None or get_settings().db_auto_upgrade:
        upgrade_to_head(engine)   # 新库（current 为空）总是迁移建表
        return
    raise RuntimeError(
        f"database schema is at {current}, expected {head}; "
        "run: python -m mo_api.storage.migrate upgrade"
    )


def get_session() -> Iterator[Session]:
    """FastAPI 依赖：每请求一个会话。"""
    with Session(get_engine()) as session:
        yield session
