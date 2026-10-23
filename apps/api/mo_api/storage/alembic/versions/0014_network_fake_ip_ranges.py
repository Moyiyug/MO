"""network settings: user and learned fake-ip ranges

Revision ID: 0014_network_fake_ip_ranges
Revises: 0013_network_settings
Create Date: 2026-10-23 15:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0014_network_fake_ip_ranges"
down_revision: Union[str, Sequence[str], None] = "0013_network_settings"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("network_settings")}
    with op.batch_alter_table("network_settings") as batch:
        for name in ("fake_ip_ranges", "learned_fake_ip_ranges"):
            if name not in columns:
                batch.add_column(sa.Column(name, sa.String(), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("network_settings") as batch:
        batch.drop_column("learned_fake_ip_ranges")
        batch.drop_column("fake_ip_ranges")
