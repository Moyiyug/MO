"""Versioned research proposals associated with a discussion."""

import sqlalchemy as sa
from alembic import op

revision = "0023_research_experiments"
down_revision = "0022_step_approval_scope"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Legacy startup can create current metadata before replaying the migrations.
    table = "research_experiments"
    index = "ix_research_experiments_conversation_id"
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(table):
        op.create_table(
            table,
            sa.Column("id", sa.String(), primary_key=True),
            sa.Column("conversation_id", sa.String(), sa.ForeignKey("conversations.id"), nullable=False),
            sa.Column("request_hash", sa.String(), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("versions", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
    if index not in {item["name"] for item in inspector.get_indexes(table)}:
        op.create_index(index, table, ["conversation_id"])


def downgrade() -> None:
    op.drop_table("research_experiments")
