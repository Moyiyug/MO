"""Persist the exact public step approval object alongside its interrupt."""
import sqlalchemy as sa
from alembic import op

revision = "0022_step_approval_scope"
down_revision = "0021_repro_requests"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "approval_scope" not in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("pending_interrupts")}:
        op.add_column("pending_interrupts", sa.Column("approval_scope", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("pending_interrupts", "approval_scope")
