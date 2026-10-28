"""freeze the pre-Alembic hand-written SQLite upgrades into a revision

Revision ID: 0016_legacy_sqlite_patches
Revises: 0015_proposal_projects
Create Date: 2026-10-29 00:10:00.000000

Before this revision ``storage/db.py`` ran eight in-place ``ALTER TABLE`` / table-rebuild
patches on every legacy adoption. They are frozen in ``storage/legacy_sqlite_patches.py`` and
run exactly here: SQLite only, each step checks ``PRAGMA table_info`` first, so on a database
that already has the columns (every database created through Alembic) this is a no-op.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0016_legacy_sqlite_patches"
down_revision: Union[str, Sequence[str], None] = "0015_proposal_projects"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "sqlite":
        return
    from mo_api.storage.legacy_sqlite_patches import ALL_PATCHES

    class _BoundEngine:
        """The patches take an Engine and call ``begin()``; run them on this migration's
        connection instead (nested transaction semantics: they share the outer one)."""
        dialect = bind.dialect

        def begin(self):
            from contextlib import nullcontext
            return nullcontext(bind)

        def connect(self):
            from contextlib import nullcontext
            return nullcontext(bind)

    for patch in ALL_PATCHES:
        patch(_BoundEngine())


def downgrade() -> None:
    # The patched columns are part of the baseline schema; nothing to undo.
    pass
