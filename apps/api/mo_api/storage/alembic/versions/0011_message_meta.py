"""conversation message meta (claim labels + citation snapshot)

Revision ID: 0011_message_meta
Revises: 0010_learning_preference_defaults
Create Date: 2026-10-23 01:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0011_message_meta"
down_revision: Union[str, Sequence[str], None] = "0010_learning_preference_defaults"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {c["name"] for c in inspector.get_columns("conversation_messages")}
    if "meta" not in columns:
        with op.batch_alter_table("conversation_messages") as batch:
            batch.add_column(sa.Column("meta", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("conversation_messages") as batch:
        batch.drop_column("meta")
