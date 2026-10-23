"""开题 projects: conversations.kind, proposal tables, task research_mode / proposal link

Revision ID: 0015_proposal_projects
Revises: 0014_network_fake_ip_ranges
Create Date: 2026-10-23 22:10:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel

import mo_api.storage.types  # noqa: F401


revision: str = "0015_proposal_projects"
down_revision: Union[str, Sequence[str], None] = "0014_network_fake_ip_ranges"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_S = sqlmodel.sql.sqltypes.AutoString
_DT = mo_api.storage.types.UTCDateTime


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    conv = {c["name"] for c in inspector.get_columns("conversations")}
    if "kind" not in conv:
        with op.batch_alter_table("conversations") as batch:
            batch.add_column(sa.Column("kind", _S(), nullable=False, server_default="notebook"))
        op.create_index(op.f("ix_conversations_kind"), "conversations", ["kind"], unique=False)
    tasks = {c["name"] for c in inspector.get_columns("tasks")}
    with op.batch_alter_table("tasks") as batch:
        if "research_mode" not in tasks:
            batch.add_column(sa.Column("research_mode", _S(), nullable=False, server_default="repo"))
        if "proposal_id" not in tasks:
            batch.add_column(sa.Column("proposal_id", _S(), nullable=True))
        if "contract_version" not in tasks:
            batch.add_column(sa.Column("contract_version", sa.Integer(), nullable=True))
        if "research_contract" not in tasks:
            batch.add_column(sa.Column("research_contract", sa.JSON(), nullable=True))
    if "proposal_id" not in tasks:
        op.create_index(op.f("ix_tasks_proposal_id"), "tasks", ["proposal_id"], unique=False)
    if not inspector.has_table("proposal_projects"):
        op.create_table(
            "proposal_projects",
            sa.Column("id", _S(), nullable=False),
            sa.Column("conversation_id", _S(), nullable=False),
            sa.Column("depth", _S(), nullable=False),
            sa.Column("stage", _S(), nullable=False),
            sa.Column("status", _S(), nullable=False),
            sa.Column("seed", _S(), nullable=False),
            sa.Column("round_count", sa.Integer(), nullable=False),
            sa.Column("state", sa.JSON(), nullable=True),
            sa.Column("busy", _S(), nullable=True),
            sa.Column("busy_since", _DT(), nullable=True),
            sa.Column("error", _S(), nullable=True),
            sa.Column("created_at", _DT(), nullable=False),
            sa.Column("updated_at", _DT(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        for column in ("conversation_id", "status"):
            op.create_index(op.f(f"ix_proposal_projects_{column}"), "proposal_projects", [column], unique=False)
    if not inspector.has_table("proposal_events"):
        op.create_table(
            "proposal_events",
            sa.Column("id", _S(), nullable=False),
            sa.Column("project_id", _S(), nullable=False),
            sa.Column("conversation_id", _S(), nullable=False),
            sa.Column("stage", _S(), nullable=False),
            sa.Column("kind", _S(), nullable=False),
            sa.Column("payload", sa.JSON(), nullable=True),
            sa.Column("created_at", _DT(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        for column in ("project_id", "conversation_id"):
            op.create_index(op.f(f"ix_proposal_events_{column}"), "proposal_events", [column], unique=False)


def downgrade() -> None:
    op.drop_table("proposal_events")
    op.drop_table("proposal_projects")
    op.drop_index(op.f("ix_tasks_proposal_id"), table_name="tasks")
    with op.batch_alter_table("tasks") as batch:
        batch.drop_column("research_contract")
        batch.drop_column("contract_version")
        batch.drop_column("proposal_id")
        batch.drop_column("research_mode")
    op.drop_index(op.f("ix_conversations_kind"), table_name="conversations")
    with op.batch_alter_table("conversations") as batch:
        batch.drop_column("kind")
