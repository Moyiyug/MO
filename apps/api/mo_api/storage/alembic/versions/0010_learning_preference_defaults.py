"""learning preference defaults: level, response length, chat mode

Revision ID: 0010_learning_preference_defaults
Revises: 0009_lens_preferences
Create Date: 2026-10-23 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0010_learning_preference_defaults"
down_revision: Union[str, Sequence[str], None] = "0009_lens_preferences"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLUMNS = (("level", "intermediate"), ("response_length", "default"), ("chat_mode", "default"))


def upgrade() -> None:
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("learning_preferences")}
    with op.batch_alter_table("learning_preferences") as batch:
        for name, default in _COLUMNS:
            if name not in existing:
                batch.add_column(sa.Column(name, sa.String(), nullable=False, server_default=default))


def downgrade() -> None:
    with op.batch_alter_table("learning_preferences") as batch:
        for name, _default in reversed(_COLUMNS):
            batch.drop_column(name)
