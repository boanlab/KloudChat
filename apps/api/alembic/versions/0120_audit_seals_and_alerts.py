"""Seals over the audit trail, a guard on sealed events, and security alerts.

Revision ID: 0120
Revises: 0119
Create Date: 2027-01-01
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0120"
down_revision = "0119"
branch_labels = None
depends_on = None

_GUARD = """
CREATE FUNCTION kchat_audit_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF coalesce(current_setting('kchat.audit_purge', true), '') <> 'on' THEN
    IF TG_OP = 'TRUNCATE' THEN
      RAISE EXCEPTION 'the audit trail cannot be truncated';
    ELSIF TG_TABLE_NAME = 'audit_seals' THEN
      RAISE EXCEPTION 'audit seals cannot be changed';
    ELSIF EXISTS (SELECT 1 FROM audit_seals WHERE event_id = OLD.id) THEN
      RAISE EXCEPTION 'a sealed audit event cannot be changed';
    END IF;
  END IF;
  IF TG_OP = 'UPDATE' THEN RETURN NEW; END IF;
  RETURN OLD;
END $$
"""


def upgrade() -> None:
    op.create_table(
        "audit_seals",
        sa.Column("seq", sa.BigInteger(), primary_key=True, autoincrement=False),
        sa.Column("event_id", sa.String(), nullable=False),
        sa.Column("mac", sa.String(), nullable=False),
    )
    op.create_index("ix_audit_seals_event_id", "audit_seals", ["event_id"], unique=True)
    op.create_table(
        "audit_chain",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("key_id", sa.String(), nullable=False),
        sa.Column("start_seq", sa.BigInteger(), nullable=False),
        sa.Column("start_mac", sa.String(), nullable=False),
        sa.Column("head_seq", sa.BigInteger(), nullable=False),
        sa.Column("head_mac", sa.String(), nullable=False),
        sa.Column("signature", sa.String(), nullable=False),
        sa.Column("swept_at", sa.DateTime(timezone=True)),
        sa.Column("checked_at", sa.DateTime(timezone=True)),
        sa.Column("result", JSONB()),
    )
    op.create_table(
        "security_alerts",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("subject", sa.String(), nullable=False),
        sa.Column("detail", JSONB()),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("first_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("mailed_at", sa.DateTime(timezone=True)),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True)),
        sa.Column("acknowledged_by", sa.String()),
    )
    op.create_index("ix_security_alerts_kind", "security_alerts", ["kind"])
    op.execute(_GUARD)
    for table in ("audit_events", "audit_seals"):
        op.execute(f"CREATE TRIGGER {table}_guard BEFORE UPDATE OR DELETE ON {table} "
                   "FOR EACH ROW EXECUTE FUNCTION kchat_audit_guard()")
        op.execute(f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
                   "FOR EACH STATEMENT EXECUTE FUNCTION kchat_audit_guard()")


def downgrade() -> None:
    for table in ("audit_events", "audit_seals"):
        op.execute(f"DROP TRIGGER {table}_guard ON {table}")
        op.execute(f"DROP TRIGGER {table}_no_truncate ON {table}")
    op.execute("DROP FUNCTION kchat_audit_guard()")
    op.drop_table("security_alerts")
    op.drop_table("audit_chain")
    op.drop_table("audit_seals")
