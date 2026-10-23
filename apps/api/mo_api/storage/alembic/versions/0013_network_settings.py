"""network settings singleton (Settings → 网络)

Revision ID: 0013_network_settings
Revises: 0012_notebook_discovery
Create Date: 2026-10-23 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0013_network_settings"
down_revision: Union[str, Sequence[str], None] = "0012_notebook_discovery"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if "network_settings" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "network_settings",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("mode", sa.String(), nullable=False, server_default="auto"),
        sa.Column("proxy_url", sa.String(), nullable=False, server_default=""),
        sa.Column("trust_fake_ip", sa.Boolean(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("network_settings")
