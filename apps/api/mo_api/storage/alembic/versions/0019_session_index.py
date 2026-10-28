"""conversation session index (summary / compaction watermark)

Revision ID: 0019_session_index
Revises: 0018_memory_tables
Create Date: 2026-10-29 00:20:00.000000

Each create is guarded: a legacy database adopted via ``create_all`` already has the table.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel

import mo_api.storage.types


revision: str = "0019_session_index"
down_revision: Union[str, Sequence[str], None] = "0018_memory_tables"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has(table: str) -> bool:
    return table in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    bind = op.get_bind()  # noqa: F841
    if not _has('session_index'):
        op.create_table('session_index',
        sa.Column('id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('conversation_id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('kind', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('title', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('summary', sa.Text(), nullable=True),
        sa.Column('token_estimate', sa.Integer(), nullable=False),
        sa.Column('compacted_until_message_id', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('last_message_at', mo_api.storage.types.UTCDateTime(), nullable=True),
        sa.Column('updated_at', mo_api.storage.types.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id')
        )
        with op.batch_alter_table('session_index', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_session_index_conversation_id'), ['conversation_id'], unique=True)
            batch_op.create_index(batch_op.f('ix_session_index_kind'), ['kind'], unique=False)


def downgrade() -> None:
    bind = op.get_bind()  # noqa: F841
    if _has('session_index'):
        op.drop_table('session_index')
