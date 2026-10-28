"""Programmatic Alembic helpers. No alembic.ini; the script dir ships inside the package."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Engine

BASELINE_REVISION = "0001_baseline"
_SCRIPT_DIR = Path(__file__).resolve().parent / "alembic"


def alembic_config(engine: Engine) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(_SCRIPT_DIR))
    cfg.attributes["engine"] = engine
    return cfg


def head_revision(engine: Engine) -> str:
    return ScriptDirectory.from_config(alembic_config(engine)).get_current_head()


def current_revision(engine: Engine) -> str | None:
    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


# Revision ids that only existed on feature/p1-papers-discover before the integration
# renumbering (0009_message_meta -> 0011, 0010_notebook_discovery -> 0012). A database
# stamped with one of them is moved back to the shared parent; every later migration
# checks for its columns/tables first, so replaying them is safe.
_RENAMED_REVISIONS = {"0009_message_meta", "0010_notebook_discovery"}


def _restamp_renamed_revision(engine: Engine) -> None:
    from sqlalchemy import text

    with engine.begin() as connection:
        try:
            rows = connection.execute(text("SELECT version_num FROM alembic_version")).fetchall()
        except Exception:
            return
        if any(row[0] in _RENAMED_REVISIONS for row in rows):
            connection.execute(text("UPDATE alembic_version SET version_num = '0008_guided_learning'"))


def upgrade_to_head(engine: Engine) -> None:
    _restamp_renamed_revision(engine)
    command.upgrade(alembic_config(engine), "head")


def stamp_baseline(engine: Engine) -> None:
    command.stamp(alembic_config(engine), BASELINE_REVISION)


def include_object(obj, name, type_, reflected, compare_to) -> bool:
    """Autogenerate/compare filter: the SQLite FTS5 index (``memory_fts`` + its shadow tables)
    is managed by raw SQL in migration 0018 and has no ORM model."""
    return not (type_ == "table" and name and name.startswith("memory_fts"))
