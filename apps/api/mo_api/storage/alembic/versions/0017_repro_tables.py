"""reproduction projects, runs, steps, artifacts

Revision ID: 0017_repro_tables
Revises: 0016_legacy_sqlite_patches
Create Date: 2026-10-29 00:20:00.000000

Each create is guarded: a legacy database adopted via ``create_all`` already has the table.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel

import mo_api.storage.types


revision: str = "0017_repro_tables"
down_revision: Union[str, Sequence[str], None] = "0016_legacy_sqlite_patches"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has(table: str) -> bool:
    return table in sa.inspect(op.get_bind()).get_table_names()


def upgrade() -> None:
    bind = op.get_bind()  # noqa: F841
    if not _has('repro_projects'):
        op.create_table('repro_projects',
        sa.Column('id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('notebook_id', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('title', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('repo_url', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('paper_ref', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('status', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('workspace_path', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('env_snapshot', sa.JSON(), nullable=True),
        sa.Column('created_at', mo_api.storage.types.UTCDateTime(), nullable=False),
        sa.Column('updated_at', mo_api.storage.types.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint('id')
        )
        with op.batch_alter_table('repro_projects', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_repro_projects_notebook_id'), ['notebook_id'], unique=False)
            batch_op.create_index(batch_op.f('ix_repro_projects_status'), ['status'], unique=False)

    if not _has('repro_runs'):
        op.create_table('repro_runs',
        sa.Column('id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('project_id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('attempt', sa.Integer(), nullable=False),
        sa.Column('status', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('stage', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('summary', sa.Text(), nullable=True),
        sa.Column('started_at', mo_api.storage.types.UTCDateTime(), nullable=False),
        sa.Column('finished_at', mo_api.storage.types.UTCDateTime(), nullable=True),
        sa.ForeignKeyConstraint(['project_id'], ['repro_projects.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id', 'attempt', name='uq_repro_runs_project_attempt')
        )
        with op.batch_alter_table('repro_runs', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_repro_runs_project_id'), ['project_id'], unique=False)
            batch_op.create_index(batch_op.f('ix_repro_runs_status'), ['status'], unique=False)

    if not _has('repro_steps'):
        op.create_table('repro_steps',
        sa.Column('id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('run_id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('seq', sa.Integer(), nullable=False),
        sa.Column('stage', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('kind', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('command', sa.Text(), nullable=True),
        sa.Column('exit_code', sa.Integer(), nullable=True),
        sa.Column('outcome', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('evidence', sa.JSON(), nullable=True),
        sa.Column('started_at', mo_api.storage.types.UTCDateTime(), nullable=False),
        sa.Column('finished_at', mo_api.storage.types.UTCDateTime(), nullable=True),
        sa.ForeignKeyConstraint(['run_id'], ['repro_runs.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('run_id', 'seq', name='uq_repro_steps_run_seq')
        )
        with op.batch_alter_table('repro_steps', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_repro_steps_run_id'), ['run_id'], unique=False)

    if not _has('repro_artifacts'):
        op.create_table('repro_artifacts',
        sa.Column('id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('run_id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('step_id', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('kind', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('path', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column('sha256', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column('size_bytes', sa.Integer(), nullable=True),
        sa.Column('meta', sa.JSON(), nullable=True),
        sa.Column('created_at', mo_api.storage.types.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(['run_id'], ['repro_runs.id'], ),
        sa.PrimaryKeyConstraint('id')
        )
        with op.batch_alter_table('repro_artifacts', schema=None) as batch_op:
            batch_op.create_index(batch_op.f('ix_repro_artifacts_run_id'), ['run_id'], unique=False)
            batch_op.create_index(batch_op.f('ix_repro_artifacts_step_id'), ['step_id'], unique=False)


def downgrade() -> None:
    bind = op.get_bind()  # noqa: F841
    if _has('repro_artifacts'):
        op.drop_table('repro_artifacts')
    if _has('repro_steps'):
        op.drop_table('repro_steps')
    if _has('repro_runs'):
        op.drop_table('repro_runs')
    if _has('repro_projects'):
        op.drop_table('repro_projects')
