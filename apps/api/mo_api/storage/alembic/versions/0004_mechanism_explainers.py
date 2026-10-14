"""mechanism explainers

Revision ID: 0004_mechanism_explainers
Revises: 0003_publication_level
Create Date: 2026-10-13 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel

import mo_api.storage.types  # noqa: F401  UTCDateTime rendered by autogenerate


# revision identifiers, used by Alembic.
revision: str = "0004_mechanism_explainers"
down_revision: Union[str, Sequence[str], None] = "0003_publication_level"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Legacy startup runs create_all (current metadata) and then upgrades from
    # 0001_baseline. The table already exists; a plain create_table would fail.
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("mechanism_explainers"):
        op.create_table(
            "mechanism_explainers",
            sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("task_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("plan_version", sa.Integer(), nullable=True),
            sa.Column("source_uri", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("snapshot_ref", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
            sa.Column("schema_version", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("input_fingerprint", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("status", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("payload", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("created_at", mo_api.storage.types.UTCDateTime(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "task_id",
                "plan_version",
                "source_uri",
                "input_fingerprint",
                name="uq_mechanism_explainers_fingerprint",
            ),
        )
        with op.batch_alter_table("mechanism_explainers", schema=None) as batch_op:
            batch_op.create_index(batch_op.f("ix_mechanism_explainers_task_id"), ["task_id"], unique=False)
            batch_op.create_index(
                batch_op.f("ix_mechanism_explainers_plan_version"), ["plan_version"], unique=False
            )


def downgrade() -> None:
    """Downgrade schema."""
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("mechanism_explainers"):
        with op.batch_alter_table("mechanism_explainers", schema=None) as batch_op:
            batch_op.drop_index(batch_op.f("ix_mechanism_explainers_plan_version"))
            batch_op.drop_index(batch_op.f("ix_mechanism_explainers_task_id"))
        op.drop_table("mechanism_explainers")
