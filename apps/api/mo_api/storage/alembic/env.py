from __future__ import annotations

from alembic import context
from sqlmodel import SQLModel

from mo_api.storage import agent_tables, repo_ingest_tables, tables  # noqa: F401  register models

target_metadata = SQLModel.metadata


def run_migrations_online() -> None:
    engine = context.config.attributes["engine"]
    with engine.begin() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,   # SQLite 需要 batch 模式做 ALTER
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
