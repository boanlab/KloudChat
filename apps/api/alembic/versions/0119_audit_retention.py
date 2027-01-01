"""How long the audit log is kept.

Revision ID: 0119
Revises: 0118
Create Date: 2027-01-01
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0119"
down_revision = "0118"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("governance", sa.Column(
        "audit_retention_years", sa.Integer(), nullable=False, server_default="0"))
    op.create_index("ix_audit_events_at", "audit_events", ["at"])


def downgrade() -> None:
    op.drop_index("ix_audit_events_at", table_name="audit_events")
    op.drop_column("governance", "audit_retention_years")
