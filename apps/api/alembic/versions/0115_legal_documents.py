"""Terms, privacy policy and notices, and what each account agreed to.

Revision ID: 0115
Revises: 0114
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0115"
down_revision = "0114"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "legal_documents",
        sa.Column("kind", sa.String(20), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("body_ko", sa.Text(), nullable=False, server_default=""),
        sa.Column("body_en", sa.Text(), nullable=False, server_default=""),
        sa.Column("effective_on", sa.Date()),
        sa.Column("ask_again", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("saved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("saved_by", sa.String()),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True)),
    )
    op.add_column("users", sa.Column(
        "agreements", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")))


def downgrade() -> None:
    op.drop_column("users", "agreements")
    op.drop_table("legal_documents")
