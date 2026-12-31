"""Passwords someone else set are changed at the next sign-in.

Revision ID: 0117
Revises: 0116
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0117"
down_revision = "0116"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column(
        "must_change_password", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("users", "must_change_password")
