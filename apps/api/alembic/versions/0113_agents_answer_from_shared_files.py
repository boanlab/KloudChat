"""An agent's owner may let the people it is shared with be answered from its files.

`agents.share_knowledge`: off for every existing agent, so nothing already shared starts lending.

Revision ID: 0113
Revises: 0112
Create Date: 2026-12-30
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0113"
down_revision = "0112"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agents", sa.Column(
        "share_knowledge", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("agents", "share_knowledge")
