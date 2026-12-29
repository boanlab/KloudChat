"""What a deleted project leaves behind: its notes, studio items and source guides go, and its
memories are marked `deleted`.

A memory counts as left behind when its scope is neither `global` nor an existing project or
conversation. Downgrade changes nothing: the rows had no owner to go back to.

Revision ID: 0109
Revises: 0108
Create Date: 2026-12-28
"""

from __future__ import annotations

from alembic import op

revision = "0109"
down_revision = "0108"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("project_notes", "studio_items", "source_guides"):
        op.execute(f"DELETE FROM {table} WHERE project_id NOT IN (SELECT id FROM projects)")
    op.execute(
        "UPDATE memories SET scope = 'deleted' WHERE scope NOT IN ('global', 'deleted') "
        "AND scope NOT IN (SELECT id FROM projects) AND scope NOT IN (SELECT id FROM sessions)"
    )


def downgrade() -> None:
    pass
