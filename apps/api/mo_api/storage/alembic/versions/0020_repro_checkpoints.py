"""Durable reproduction history and execution ownership.

Revision ID: 0020_repro_checkpoints
Revises: 0019_session_index
"""
import sqlalchemy as sa
from alembic import op

revision = "0020_repro_checkpoints"
down_revision = "0019_session_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("repro_checkpoints"):
        op.create_table(
            "repro_checkpoints",
            sa.Column("run_id", sa.String(), sa.ForeignKey("repro_runs.id"), primary_key=True),
            sa.Column("snapshot", sa.JSON(), nullable=False),
            sa.Column("reports", sa.JSON(), nullable=False),
            sa.Column("plan_hash", sa.String()),
            sa.Column("owner", sa.String()),
            sa.Column("heartbeat", sa.Float()),
            sa.Column("checkpoint", sa.String(), nullable=False),
        )


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("repro_checkpoints"):
        op.drop_table("repro_checkpoints")
