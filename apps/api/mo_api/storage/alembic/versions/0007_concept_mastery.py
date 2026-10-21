"""notebooks: per-concept mastery shared by flashcards, quiz and guided learning

Revision ID: 0007_concept_mastery
Revises: 0006_notebooks
Create Date: 2026-10-20 15:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel

import mo_api.storage.types  # noqa: F401


revision: str = "0007_concept_mastery"
down_revision: Union[str, Sequence[str], None] = "0006_notebooks"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_S = sqlmodel.sql.sqltypes.AutoString
_DT = mo_api.storage.types.UTCDateTime


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("notebook_concept_mastery"):
        return
    op.create_table(
        "notebook_concept_mastery",
        sa.Column("id", _S(), nullable=False),
        sa.Column("conversation_id", _S(), nullable=False),
        sa.Column("concept_key", _S(), nullable=False),
        sa.Column("term", _S(), nullable=False),
        sa.Column("status", _S(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("mastered_count", sa.Integer(), nullable=False),
        sa.Column("review_count", sa.Integer(), nullable=False),
        sa.Column("last_source", _S(), nullable=True),
        sa.Column("last_note_id", _S(), nullable=True),
        sa.Column("last_seen", _DT(), nullable=False),
        sa.Column("created_at", _DT(), nullable=False),
        sa.Column("updated_at", _DT(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("conversation_id", "concept_key", name="uq_notebook_concept_mastery_key"),
    )
    for column in ("conversation_id", "status"):
        op.create_index(op.f(f"ix_notebook_concept_mastery_{column}"), "notebook_concept_mastery", [column], unique=False)


def downgrade() -> None:
    op.drop_table("notebook_concept_mastery")
