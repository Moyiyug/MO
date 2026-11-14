"""Alembic baseline: empty, legacy, refused startup, and the migrate CLI."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect
from sqlmodel import Session, SQLModel, create_engine

from mo_api.storage.db import init_db
from mo_api.storage.migrations import alembic_config, current_revision, head_revision
from mo_api.storage.migrate import main
from mo_api.storage.agent_tables import ConversationTable
from mo_api.storage.repro_memory_tables import ResearchExperimentTable
from mo_api.storage.tables import TaskTable
from mo_api.storage.migrations import include_object


def _engine(tmp_path, monkeypatch):
    database = tmp_path / "migrations.db"
    engine = create_engine(
        f"sqlite:///{database.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    return engine


def test_empty_database_matches_metadata(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch)
    init_db()
    assert current_revision(engine) == head_revision(engine) == "0023_research_experiments"
    with engine.connect() as connection:
        diff = compare_metadata(
            MigrationContext.configure(connection, opts={"compare_type": True, "include_object": include_object}),
            SQLModel.metadata,
        )
    assert diff == []


def test_legacy_database_is_stamped_without_losing_rows(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(TaskTable(id="t1", goal="keep", status="DRAFT"))
        session.commit()
    init_db()
    assert current_revision(engine) == "0023_research_experiments"
    with Session(engine) as session:
        row = session.get(TaskTable, "t1")
    assert row is not None
    assert row.goal == "keep"


def test_research_experiments_upgrade_preserves_data_and_repairs_missing_index(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch)
    config = alembic_config(engine)
    command.upgrade(config, "0022_step_approval_scope")
    assert not inspect(engine).has_table("research_experiments")
    with Session(engine) as session:
        session.add(ConversationTable(id="proposal-1", status="active", kind="proposal"))
        session.commit()

    command.upgrade(config, "head")
    assert current_revision(engine) == "0023_research_experiments"
    with Session(engine) as session:
        assert session.get(ConversationTable, "proposal-1").kind == "proposal"
        session.add(ResearchExperimentTable(id="experiment-1", conversation_id="proposal-1",
                                            request_hash="original", versions=[{"revision": 1}]))
        session.commit()

    # Recover a table created before Alembic was stamped, even if its index is missing.
    with engine.begin() as connection:
        connection.exec_driver_sql("DROP INDEX ix_research_experiments_conversation_id")
    command.stamp(config, "0022_step_approval_scope")
    command.upgrade(config, "head")

    assert {"ix_research_experiments_conversation_id"} <= {
        index["name"] for index in inspect(engine).get_indexes("research_experiments")
    }
    with Session(engine) as session:
        assert session.get(ResearchExperimentTable, "experiment-1").versions == [{"revision": 1}]
    _assert_matches_metadata(engine)


def test_stale_revision_without_auto_upgrade_refuses_startup(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch)
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"
        )
        connection.exec_driver_sql(
            "INSERT INTO alembic_version (version_num) VALUES ('0000_fake')"
        )
    monkeypatch.setattr(
        "mo_api.storage.db.get_settings",
        lambda: SimpleNamespace(db_auto_upgrade=False),
    )
    with pytest.raises(RuntimeError, match="migrate upgrade"):
        init_db()


def test_cli_current_prints_head(tmp_path, monkeypatch, capsys):
    _engine(tmp_path, monkeypatch)
    init_db()
    assert main(["current"]) == 0
    assert "head=0023_research_experiments" in capsys.readouterr().out


def _assert_matches_metadata(engine):
    with engine.connect() as connection:
        diff = compare_metadata(
            MigrationContext.configure(connection, opts={"compare_type": True, "include_object": include_object}),
            SQLModel.metadata,
        )
    assert diff == []


def _seed_legacy(engine):
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(TaskTable(id="t1", goal="keep", status="DRAFT"))
        session.commit()


def test_cli_upgrade_adopts_legacy_database(tmp_path, monkeypatch, capsys):
    engine = _engine(tmp_path, monkeypatch)
    _seed_legacy(engine)
    assert main(["upgrade"]) == 0
    out = capsys.readouterr().out
    assert "stamped legacy database at 0001_baseline" in out
    assert "upgraded to 0023_research_experiments" in out
    assert current_revision(engine) == head_revision(engine)
    with Session(engine) as session:
        assert session.get(TaskTable, "t1").goal == "keep"
    _assert_matches_metadata(engine)


def test_empty_version_table_with_business_tables_is_adopted(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch)
    _seed_legacy(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"
        )
    monkeypatch.setattr(
        "mo_api.storage.db.get_settings",
        lambda: SimpleNamespace(db_auto_upgrade=False),
    )
    with pytest.raises(RuntimeError, match="migrate upgrade"):
        init_db()
    assert current_revision(engine) == "0001_baseline"
    with Session(engine) as session:
        assert session.get(TaskTable, "t1").goal == "keep"
    _assert_matches_metadata(engine)


def test_legacy_database_missing_old_columns_gets_them_added(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch)
    _seed_legacy(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE repo_ingest_records DROP COLUMN budget")
    init_db()
    assert current_revision(engine) == "0023_research_experiments"
    _assert_matches_metadata(engine)


def test_evidence_ledger_migration_round_trips(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch)
    config = alembic_config(engine)
    command.upgrade(config, "head")
    names = set(inspect(engine).get_table_names())
    assert {"report_ledger_claims", "report_ledger_links"} <= names
    _assert_matches_metadata(engine)
    command.downgrade(config, "0001_baseline")
    names = set(inspect(engine).get_table_names())
    assert "report_ledger_claims" not in names
    assert "report_ledger_links" not in names
    command.upgrade(config, "head")
    names = set(inspect(engine).get_table_names())
    assert {"report_ledger_claims", "report_ledger_links"} <= names
    _assert_matches_metadata(engine)


def test_publication_level_backfill_round_trips(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch)
    config = alembic_config(engine)
    command.upgrade(config, "0002_evidence_ledger")
    with engine.begin() as connection:
        for snapshot_id, status, reader_ready, version in (
            ("s-blocked", "blocked", 0, 1),
            ("s-ready", "draft", 1, 2),
            ("s-legacy", "draft", 0, 3),
        ):
            connection.exec_driver_sql(
                "INSERT INTO report_snapshots "
                "(id, task_id, version, schema_version, report_template, markdown, status, created_at, reader_ready) "
                "VALUES (?, 'task-1', ?, '1', 'method_selection', '', ?, '2026-10-11 00:00:00', ?)",
                (snapshot_id, version, status, reader_ready),
            )
    command.upgrade(config, "head")
    with engine.connect() as connection:
        rows = connection.exec_driver_sql(
            "SELECT id, publication_level, gap_summary FROM report_snapshots ORDER BY id"
        ).fetchall()
    assert [tuple(row) for row in rows] == [
        ("s-blocked", "blocked", None),
        ("s-legacy", "legacy", None),
        ("s-ready", "reader_ready", None),
    ]
    command.downgrade(config, "0002_evidence_ledger")
    names = {column["name"] for column in inspect(engine).get_columns("report_snapshots")}
    assert "publication_level" not in names
    assert "gap_summary" not in names


def test_lens_migration_preserves_old_rows_on_a_copy(tmp_path) -> None:
    """Upgrade a copy of a 0008 database. Settings JSON, turns, notes, and mastery stay."""

    import shutil

    database = tmp_path / "old.db"
    engine = create_engine(
        f"sqlite:///{database.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    config = alembic_config(engine)
    command.upgrade(config, "0008_guided_learning")
    settings_json = '{"goal":"keep-goal","level":"expert"}'
    continuation = '{"frozen":"yes"}'
    note_content = "keep-body"
    state_json = '{"phase":"teaching"}'
    misconceptions = '["off-by-one"]'
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO notebook_settings (conversation_id, settings, updated_at) VALUES (?, ?, ?)",
            ("nb1", settings_json, "2026-10-01 00:00:00"),
        )
        connection.exec_driver_sql(
            "INSERT INTO notebook_notes (id, conversation_id, title, content, origin, status, meta, created_at, updated_at) "
            "VALUES ('note1', 'nb1', 'keep-note', ?, 'manual', 'ready', '{\"stage\":\"ready\"}', '2026-10-01 00:00:00', '2026-10-01 00:00:00')",
            (note_content,),
        )
        connection.exec_driver_sql(
            "INSERT INTO agent_turns (id, conversation_id, user_message_id, status, proposed_call_count, continuation, created_at, updated_at) "
            "VALUES ('turn1', 'nb1', 'msg1', 'completed', 0, ?, '2026-10-01 00:00:00', '2026-10-01 00:00:00')",
            (continuation,),
        )
        connection.exec_driver_sql(
            "INSERT INTO notebook_learning_sessions "
            "(id, conversation_id, status, goal, level, phase, current_step, steps, state, summary, created_at, updated_at) "
            "VALUES ('s1', 'nb1', 'active', 'learn queue', 'mainline', 'teaching', 1, '[{\"id\":\"a\"}]', ?, '{}', "
            "'2026-10-01 00:00:00', '2026-10-01 00:00:00')",
            (state_json,),
        )
        connection.exec_driver_sql(
            "INSERT INTO notebook_concept_mastery "
            "(id, conversation_id, concept_key, term, status, attempts, mastered_count, review_count, score, misconceptions, last_seen, created_at, updated_at) "
            "VALUES ('m1', 'nb1', 'queue', 'queue', 'mastered', 2, 1, 1, 0.5, ?, '2026-10-01 00:00:00', '2026-10-01 00:00:00', '2026-10-01 00:00:00')",
            (misconceptions,),
        )
    engine.dispose()

    copy_path = tmp_path / "copy.db"
    shutil.copy(database, copy_path)
    copy_engine = create_engine(
        f"sqlite:///{copy_path.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    copy_config = alembic_config(copy_engine)
    command.upgrade(copy_config, "head")
    assert current_revision(copy_engine) == "0023_research_experiments"

    def _snapshot(connection):
        settings = connection.exec_driver_sql("SELECT settings, revision FROM notebook_settings").one()
        note = connection.exec_driver_sql("SELECT content FROM notebook_notes").scalar()
        turn = connection.exec_driver_sql("SELECT continuation FROM agent_turns").scalar()
        session = connection.exec_driver_sql("SELECT state, preference_snapshot FROM notebook_learning_sessions").one()
        mastery = connection.exec_driver_sql(
            "SELECT term, score, misconceptions FROM notebook_concept_mastery"
        ).one()
        preferences = connection.exec_driver_sql("SELECT COUNT(*) FROM learning_preferences").scalar()
        return settings, note, turn, session, mastery, preferences

    with copy_engine.connect() as connection:
        settings, note, turn, session, mastery, preferences = _snapshot(connection)
    assert settings[0] == settings_json
    assert settings[1] == 0
    assert note == note_content
    assert turn == continuation
    assert session[0] == state_json
    assert session[1] in ("{}", "{}") or session[1] == {}
    assert mastery[0] == "queue"
    assert mastery[1] == 0.5
    assert "off-by-one" in str(mastery[2])
    assert preferences == 0
    _assert_matches_metadata(copy_engine)

    command.downgrade(copy_config, "0008_guided_learning")
    assert current_revision(copy_engine) == "0008_guided_learning"
    assert "learning_preferences" not in set(inspect(copy_engine).get_table_names())
    assert "revision" not in {column["name"] for column in inspect(copy_engine).get_columns("notebook_settings")}
    assert "preference_snapshot" not in {
        column["name"] for column in inspect(copy_engine).get_columns("notebook_learning_sessions")
    }
    with copy_engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT settings FROM notebook_settings").scalar() == settings_json
        assert connection.exec_driver_sql("SELECT term, score FROM notebook_concept_mastery").one() == ("queue", 0.5)
    command.upgrade(copy_config, "head")
    with copy_engine.connect() as connection:
        settings, note, turn, session, mastery, preferences = _snapshot(connection)
    assert settings[0] == settings_json
    assert note == note_content
    assert turn == continuation
    assert mastery[0] == "queue"
    copy_engine.dispose()


@pytest.mark.parametrize("old_revision", ["0009_message_meta", "0010_notebook_discovery"])
def test_renamed_branch_revision_upgrades_to_head(tmp_path, monkeypatch, old_revision):
    """A DB stamped by feature/p1-papers-discover before the 0011/0012 renumbering still upgrades."""
    from sqlalchemy import text

    from mo_api.storage.migrations import upgrade_to_head

    engine = _engine(tmp_path, monkeypatch)
    config = alembic_config(engine)
    command.upgrade(config, "0008_guided_learning")
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE conversation_messages ADD COLUMN meta JSON"))
        connection.execute(text(f"UPDATE alembic_version SET version_num = '{old_revision}'"))
    upgrade_to_head(engine)
    assert current_revision(engine) == head_revision(engine) == "0023_research_experiments"
    assert "learning_preferences" in set(inspect(engine).get_table_names())
