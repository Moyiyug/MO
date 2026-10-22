"""lens preferences: global default, notebook revision, guided snapshot

Revision ID: 0009_lens_preferences
Revises: 0008_guided_learning
Create Date: 2026-10-22 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel

import mo_api.storage.types  # noqa: F401


revision: str = "0009_lens_preferences"
down_revision: Union[str, Sequence[str], None] = "0008_guided_learning"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_S = sqlmodel.sql.sqltypes.AutoString
_DT = mo_api.storage.types.UTCDateTime


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    settings_columns = {column["name"] for column in inspector.get_columns("notebook_settings")}
    if "revision" not in settings_columns:
        with op.batch_alter_table("notebook_settings") as batch:
            batch.add_column(sa.Column("revision", sa.Integer(), nullable=False, server_default="0"))
    session_columns = {column["name"] for column in inspector.get_columns("notebook_learning_sessions")}
    if "preference_snapshot" not in session_columns:
        with op.batch_alter_table("notebook_learning_sessions") as batch:
            batch.add_column(sa.Column("preference_snapshot", sa.JSON(), nullable=True))
        op.execute(
            "UPDATE notebook_learning_sessions SET preference_snapshot = '{}' "
            "WHERE preference_snapshot IS NULL"
        )
    if not inspector.has_table("learning_preferences"):
        op.create_table(
            "learning_preferences",
            sa.Column("id", _S(), nullable=False),
            sa.Column("lens", _S(), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("updated_at", _DT(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )


def downgrade() -> None:
    op.drop_table("learning_preferences")
    with op.batch_alter_table("notebook_learning_sessions") as batch:
        batch.drop_column("preference_snapshot")
    with op.batch_alter_table("notebook_settings") as batch:
        batch.drop_column("revision")
