"""D1 SQLite upgrade: frozen legacy patches, new tables, FTS5, backups, busy_timeout, #10."""

from datetime import datetime, timezone

from alembic import command
from sqlalchemy import create_engine, inspect, text
from sqlmodel import Session

from mo_api.storage import db
from mo_api.storage.migrations import alembic_config, current_revision, head_revision

NEW = {"repro_projects", "repro_runs", "repro_steps", "repro_artifacts", "memory_items",
       "memory_audit", "memory_fts", "session_index", "research_experiments"}


def _file_engine(tmp_path, name="d1.db"):
    engine = create_engine(f"sqlite:///{(tmp_path / name).as_posix()}",
                           connect_args={"check_same_thread": False})
    db.enable_sqlite_wal(engine)
    return engine


def test_upgrade_downgrade_upgrade_round_trip(tmp_path):
    engine = _file_engine(tmp_path)
    cfg = alembic_config(engine)
    command.upgrade(cfg, "head")
    assert NEW <= set(inspect(engine).get_table_names())
    command.downgrade(cfg, "0015_proposal_projects")
    assert not (NEW & set(inspect(engine).get_table_names()))
    command.upgrade(cfg, "head")
    assert current_revision(engine) == head_revision(engine) == "0023_research_experiments"
    assert NEW <= set(inspect(engine).get_table_names())


def test_memory_fts_trigram_finds_chinese_substring(tmp_path):
    engine = _file_engine(tmp_path)
    command.upgrade(alembic_config(engine), "head")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with engine.begin() as c:
        for i, body in enumerate(["组里服务器 gpu01 用 ssh 跳板登录", "用户偏好：回答用中文"]):
            c.execute(text("INSERT INTO memory_items (id, scope, kind, content, status, confidence, "
                           "created_at, updated_at) VALUES (:i, 'user', 'fact', :b, 'active', 1, :t, :t)"),
                      {"i": f"m{i}", "b": body, "t": now})
        hit = c.execute(text("SELECT m.id FROM memory_fts f JOIN memory_items m ON m.rowid = f.rowid "
                             "WHERE memory_fts MATCH '服务器'")).scalars().all()
        assert hit == ["m0"]
        c.execute(text("UPDATE memory_items SET content='跳板机已换成 gpu02' WHERE id='m0'"))
        assert c.execute(text("SELECT count(*) FROM memory_fts WHERE memory_fts MATCH '服务器'")).scalar() == 0
        c.execute(text("DELETE FROM memory_items WHERE id='m1'"))
        assert c.execute(text("SELECT count(*) FROM memory_fts WHERE memory_fts MATCH '偏好'")).scalar() == 0


def test_busy_timeout_pragma(tmp_path):
    engine = _file_engine(tmp_path)
    with engine.connect() as c:
        assert c.exec_driver_sql("PRAGMA busy_timeout").scalar() == 30000
        assert c.exec_driver_sql("PRAGMA journal_mode").scalar() == "wal"


def test_daily_backup_is_idempotent_and_retained(tmp_path):
    engine = _file_engine(tmp_path)
    command.upgrade(alembic_config(engine), "head")
    out = tmp_path / "bk"
    for day in range(1, 11):
        p = db.backup_sqlite(engine, str(out), keep=3, now=datetime(2026, 10, day, tzinfo=timezone.utc))
    assert db.backup_sqlite(engine, str(out), keep=3, now=datetime(2026, 10, 10, tzinfo=timezone.utc)) == p
    assert sorted(f.name for f in out.iterdir()) == ["mo-20261008.db", "mo-20261009.db", "mo-20261010.db"]
    snap = create_engine(f"sqlite:///{p}")
    assert "memory_items" in inspect(snap).get_table_names()


def test_backup_skips_memory_db():
    assert db.backup_sqlite(create_engine("sqlite://"), "/nonexistent") is None


def test_release_ends_read_transaction_but_keeps_pending_writes(tmp_path):
    engine = _file_engine(tmp_path)
    command.upgrade(alembic_config(engine), "head")
    with Session(engine) as s, db.release_during_model_calls(s):
        s.exec(text("SELECT 1"))  # type: ignore[call-overload]
        assert s.in_transaction()
        assert db.release_sessions_for_await() == 1
        assert not s.in_transaction()
        s.exec(text("INSERT INTO session_index (id, conversation_id, kind, token_estimate, updated_at) "  # type: ignore[call-overload]
                    "VALUES ('a', 'c', 'notebook', 0, '2026-10-29')"))
        assert db.release_sessions_for_await() == 0  # uncommitted write: never auto-committed
        assert s.in_transaction()
    assert db.release_sessions_for_await() == 0  # outside the context: nothing marked


def test_legacy_patches_migration_is_noop_when_already_applied(tmp_path):
    engine = _file_engine(tmp_path)
    cfg = alembic_config(engine)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0015_proposal_projects")
    # Revision 0016's downgrade leaves its columns in place. Later revisions can remove
    # their own columns while downgrading from head, so take the baseline after that step.
    inspector = inspect(engine)
    before = {table: [column["name"] for column in inspector.get_columns(table)]
              for table in inspector.get_table_names()}
    command.upgrade(cfg, "0016_legacy_sqlite_patches")
    inspector = inspect(engine)
    after = {table: [column["name"] for column in inspector.get_columns(table)]
             for table in inspector.get_table_names()}
    assert before == after
