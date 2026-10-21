"""notebooks: sources, source chunks, notes, settings

Revision ID: 0006_notebooks
Revises: 0005_paper_cache
Create Date: 2026-10-20 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel

import mo_api.storage.types  # noqa: F401


revision: str = "0006_notebooks"
down_revision: Union[str, Sequence[str], None] = "0005_paper_cache"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_S = sqlmodel.sql.sqltypes.AutoString
_DT = mo_api.storage.types.UTCDateTime


def upgrade() -> None:
    # Legacy startup may have created these tables via create_all already.
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("notebook_notes"):
        op.create_table(
            "notebook_notes",
            sa.Column("id", _S(), nullable=False),
            sa.Column("conversation_id", _S(), nullable=False),
            sa.Column("title", _S(), nullable=False),
            sa.Column("content", _S(), nullable=False),
            sa.Column("origin", _S(), nullable=False),
            sa.Column("kind", _S(), nullable=True),
            sa.Column("status", _S(), nullable=False, server_default="ready"),
            sa.Column("meta", sa.JSON(), nullable=True),
            sa.Column("source_message_id", _S(), nullable=True),
            sa.Column("evidence_ids", sa.JSON(), nullable=True),
            sa.Column("created_at", _DT(), nullable=False),
            sa.Column("updated_at", _DT(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        for column in ("conversation_id", "created_at", "kind", "source_message_id", "status", "updated_at"):
            op.create_index(op.f(f"ix_notebook_notes_{column}"), "notebook_notes", [column], unique=False)
    if not inspector.has_table("notebook_source_chunks"):
        op.create_table(
            "notebook_source_chunks",
            sa.Column("id", _S(), nullable=False),
            sa.Column("source_id", _S(), nullable=False),
            sa.Column("conversation_id", _S(), nullable=False),
            sa.Column("chunk_index", sa.Integer(), nullable=False),
            sa.Column("text", _S(), nullable=False),
            sa.Column("meta", sa.JSON(), nullable=True),
            sa.Column("created_at", _DT(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("source_id", "chunk_index", name="uq_notebook_source_chunks_index"),
        )
        for column in ("conversation_id", "source_id"):
            op.create_index(
                op.f(f"ix_notebook_source_chunks_{column}"), "notebook_source_chunks", [column], unique=False
            )
    if not inspector.has_table("notebook_sources"):
        op.create_table(
            "notebook_sources",
            sa.Column("id", _S(), nullable=False),
            sa.Column("conversation_id", _S(), nullable=False),
            sa.Column("ordinal", sa.Integer(), nullable=False),
            sa.Column("kind", _S(), nullable=False),
            sa.Column("title", _S(), nullable=False),
            sa.Column("status", _S(), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False),
            sa.Column("task_id", _S(), nullable=True),
            sa.Column("url", _S(), nullable=True),
            sa.Column("mime_type", _S(), nullable=True),
            sa.Column("char_count", sa.Integer(), nullable=False),
            sa.Column("error_message", _S(), nullable=True),
            sa.Column("meta", sa.JSON(), nullable=True),
            sa.Column("created_at", _DT(), nullable=False),
            sa.Column("updated_at", _DT(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("conversation_id", "ordinal", name="uq_notebook_sources_ordinal"),
        )
        for column in ("conversation_id", "created_at", "kind", "ordinal", "status", "task_id"):
            op.create_index(op.f(f"ix_notebook_sources_{column}"), "notebook_sources", [column], unique=False)


    if not inspector.has_table("notebook_settings"):
        op.create_table(
            "notebook_settings",
            sa.Column("conversation_id", _S(), nullable=False),
            sa.Column("settings", sa.JSON(), nullable=True),
            sa.Column("updated_at", _DT(), nullable=False),
            sa.PrimaryKeyConstraint("conversation_id"),
        )


def downgrade() -> None:
    op.drop_table("notebook_settings")
    op.drop_table("notebook_sources")
    op.drop_table("notebook_source_chunks")
    op.drop_table("notebook_notes")
