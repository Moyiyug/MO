"""paper cache

Revision ID: 0005_paper_cache
Revises: 0004_mechanism_explainers
Create Date: 2026-10-15 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel

import mo_api.storage.types  # noqa: F401  UTCDateTime rendered by autogenerate


revision: str = "0005_paper_cache"
down_revision: Union[str, Sequence[str], None] = "0004_mechanism_explainers"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Legacy startup runs create_all (current metadata) and then upgrades from
    # 0001_baseline. Tables may already exist; a plain create_table would fail.
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("paper_records"):
        op.create_table(
            "paper_records",
            sa.Column("paper_key", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("record_json", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("fulltext_kind", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
            sa.Column("fulltext", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
            sa.Column("fetched_at", mo_api.storage.types.UTCDateTime(), nullable=False),
            sa.Column("updated_at", mo_api.storage.types.UTCDateTime(), nullable=False),
            sa.PrimaryKeyConstraint("paper_key"),
        )
    if not inspector.has_table("paper_cards"):
        op.create_table(
            "paper_cards",
            sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("paper_key", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("card_version", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("input_fingerprint", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("card_json", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("created_at", mo_api.storage.types.UTCDateTime(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "paper_key",
                "card_version",
                "input_fingerprint",
                name="uq_paper_cards_fingerprint",
            ),
        )
        with op.batch_alter_table("paper_cards", schema=None) as batch_op:
            batch_op.create_index(batch_op.f("ix_paper_cards_paper_key"), ["paper_key"], unique=False)
    if not inspector.has_table("paper_scout_results"):
        op.create_table(
            "paper_scout_results",
            sa.Column("id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("task_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("plan_version", sa.Integer(), nullable=True),
            sa.Column("fingerprint", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("result_json", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("created_at", mo_api.storage.types.UTCDateTime(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "task_id",
                "plan_version",
                "fingerprint",
                name="uq_paper_scout_results_fingerprint",
            ),
        )
        with op.batch_alter_table("paper_scout_results", schema=None) as batch_op:
            batch_op.create_index(
                batch_op.f("ix_paper_scout_results_task_id"), ["task_id"], unique=False
            )


def downgrade() -> None:
    """Downgrade schema."""
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("paper_scout_results"):
        with op.batch_alter_table("paper_scout_results", schema=None) as batch_op:
            batch_op.drop_index(batch_op.f("ix_paper_scout_results_task_id"))
        op.drop_table("paper_scout_results")
    if inspector.has_table("paper_cards"):
        with op.batch_alter_table("paper_cards", schema=None) as batch_op:
            batch_op.drop_index(batch_op.f("ix_paper_cards_paper_key"))
        op.drop_table("paper_cards")
    if inspector.has_table("paper_records"):
        op.drop_table("paper_records")
