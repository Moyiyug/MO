"""long-term memory items + audit log + SQLite FTS5 trigram index

Revision ID: 0018_memory_tables
Revises: 0017_repro_tables
Create Date: 2026-10-29 00:20:00.000000

Each create is guarded: a legacy database adopted via ``create_all`` already has the table.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel

import mo_api.storage.types


revision: str = "0018_memory_tables"
down_revision: Union[str, Sequence[str], None] = "0017_repro_tables"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has(table: str) -> bool:
    return table in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    bind = op.get_bind()  # noqa: F841
    if not _has('memory_items'):
        op.create_table('memory_items',
        sa.Column('id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('scope', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('scope_id', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('kind', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('source_ref', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('status', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('superseded_by', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('confidence', sa.Float(), nullable=False),
        sa.Column('created_at', mo_api.storage.types.UTCDateTime(), nullable=False),
        sa.Column('updated_at', mo_api.storage.types.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id')
        )
        with op.batch_alter_table('memory_items', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_memory_items_kind'), ['kind'], unique=False)
            batch_op.create_index(batch_op.f('ix_memory_items_scope'), ['scope'], unique=False)
            batch_op.create_index(batch_op.f('ix_memory_items_scope_id'), ['scope_id'], unique=False)
            batch_op.create_index(batch_op.f('ix_memory_items_status'), ['status'], unique=False)

    if not _has('memory_audit'):
        op.create_table('memory_audit',
        sa.Column('id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('item_id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('action', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('actor', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('before', sa.JSON(), nullable=True),
        sa.Column('after', sa.JSON(), nullable=True),
        sa.Column('created_at', mo_api.storage.types.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id')
        )
        with op.batch_alter_table('memory_audit', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_memory_audit_item_id'), ['item_id'], unique=False)

    if bind.dialect.name == "sqlite" and not _has("memory_fts"):
        # External-content FTS5 index; trigram tokenizer gives CJK substring search
        # (SQLite >= 3.34). Postgres would use a tsvector/pg_trgm index instead.
        op.execute("CREATE VIRTUAL TABLE memory_fts USING fts5("
                   "content, content='memory_items', content_rowid='rowid', tokenize='trigram')")
        op.execute("CREATE TRIGGER memory_items_ai AFTER INSERT ON memory_items BEGIN "
                   "INSERT INTO memory_fts(rowid, content) VALUES (new.rowid, new.content); END")
        op.execute("CREATE TRIGGER memory_items_ad AFTER DELETE ON memory_items BEGIN "
                   "INSERT INTO memory_fts(memory_fts, rowid, content) VALUES('delete', old.rowid, old.content); END")
        op.execute("CREATE TRIGGER memory_items_au AFTER UPDATE OF content ON memory_items BEGIN "
                   "INSERT INTO memory_fts(memory_fts, rowid, content) VALUES('delete', old.rowid, old.content); "
                   "INSERT INTO memory_fts(rowid, content) VALUES (new.rowid, new.content); END")
        op.execute("INSERT INTO memory_fts(memory_fts) VALUES('rebuild')")


def downgrade() -> None:
    bind = op.get_bind()  # noqa: F841
    if bind.dialect.name == "sqlite":
        for trig in ("memory_items_ai", "memory_items_ad", "memory_items_au"):
            op.execute(f"DROP TRIGGER IF EXISTS {trig}")
        op.execute("DROP TABLE IF EXISTS memory_fts")
    if _has('memory_audit'):
        op.drop_table('memory_audit')
    if _has('memory_items'):
        op.drop_table('memory_items')
