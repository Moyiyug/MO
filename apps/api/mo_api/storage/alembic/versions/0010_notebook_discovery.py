"""notebook discovery runs (discover-sources dialog)

Revision ID: 0010_notebook_discovery
Revises: 0009_message_meta
Create Date: 2026-10-23 03:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0010_notebook_discovery"
down_revision: Union[str, Sequence[str], None] = "0009_message_meta"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "notebook_discovery_runs" in inspector.get_table_names():
        return
    op.create_table(
        "notebook_discovery_runs",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("conversation_id", sa.String(), nullable=False),
        sa.Column("goal", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_notebook_discovery_runs_conversation_id", "notebook_discovery_runs", ["conversation_id"])
    op.create_index("ix_notebook_discovery_runs_created_at", "notebook_discovery_runs", ["created_at"])


def downgrade() -> None:
    op.drop_table("notebook_discovery_runs")
