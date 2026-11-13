"""Persistent acceptance of reproduction continuation and design revision requests."""
import sqlalchemy as sa
from alembic import op

revision = "0021_repro_requests"
down_revision = "0020_repro_checkpoints"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("repro_requests"):
        op.create_table(
            "repro_requests",
            sa.Column("source_run_id", sa.String(), sa.ForeignKey("repro_runs.id"), primary_key=True),
            sa.Column("request_id", sa.String(), primary_key=True),
            sa.Column("input_hash", sa.String(), nullable=False),
            sa.Column("receipt", sa.JSON(), nullable=False),
        )


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("repro_requests"):
        op.drop_table("repro_requests")
