"""guided learning: sessions, events, mastery score + misconceptions

Revision ID: 0008_guided_learning
Revises: 0007_concept_mastery
Create Date: 2026-10-20 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel

import mo_api.storage.types  # noqa: F401


revision: str = "0008_guided_learning"
down_revision: Union[str, Sequence[str], None] = "0007_concept_mastery"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_S = sqlmodel.sql.sqltypes.AutoString
_DT = mo_api.storage.types.UTCDateTime


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {c["name"] for c in inspector.get_columns("notebook_concept_mastery")}
    with op.batch_alter_table("notebook_concept_mastery") as batch:
        if "score" not in columns:
            batch.add_column(sa.Column("score", sa.Float(), nullable=False, server_default="0"))
        if "misconceptions" not in columns:
            batch.add_column(sa.Column("misconceptions", sa.JSON(), nullable=True))
    if not inspector.has_table("notebook_learning_sessions"):
        op.create_table(
            "notebook_learning_sessions",
            sa.Column("id", _S(), nullable=False),
            sa.Column("conversation_id", _S(), nullable=False),
            sa.Column("status", _S(), nullable=False),
            sa.Column("goal", _S(), nullable=False),
            sa.Column("level", _S(), nullable=False),
            sa.Column("phase", _S(), nullable=False),
            sa.Column("current_step", sa.Integer(), nullable=False),
            sa.Column("steps", sa.JSON(), nullable=True),
            sa.Column("state", sa.JSON(), nullable=True),
            sa.Column("summary", sa.JSON(), nullable=True),
            sa.Column("busy", _S(), nullable=True),
            sa.Column("busy_since", _DT(), nullable=True),
            sa.Column("error", _S(), nullable=True),
            sa.Column("created_at", _DT(), nullable=False),
            sa.Column("updated_at", _DT(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        for column in ("conversation_id", "status"):
            op.create_index(op.f(f"ix_notebook_learning_sessions_{column}"), "notebook_learning_sessions", [column], unique=False)
    if not inspector.has_table("notebook_learning_events"):
        op.create_table(
            "notebook_learning_events",
            sa.Column("id", _S(), nullable=False),
            sa.Column("session_id", _S(), nullable=False),
            sa.Column("conversation_id", _S(), nullable=False),
            sa.Column("seq", sa.Integer(), nullable=False),
            sa.Column("step_index", sa.Integer(), nullable=False),
            sa.Column("kind", _S(), nullable=False),
            sa.Column("payload", sa.JSON(), nullable=True),
            sa.Column("created_at", _DT(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("session_id", "seq", name="uq_notebook_learning_events_seq"),
        )
        for column in ("conversation_id", "session_id"):
            op.create_index(op.f(f"ix_notebook_learning_events_{column}"), "notebook_learning_events", [column], unique=False)


def downgrade() -> None:
    op.drop_table("notebook_learning_events")
    op.drop_table("notebook_learning_sessions")
    with op.batch_alter_table("notebook_concept_mastery") as batch:
        batch.drop_column("misconceptions")
        batch.drop_column("score")
