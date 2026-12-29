"""Super Agent is gone: a conversation runs on the model picked for it.

- `sessions.routing_mode`: `super_strict` becomes `manual` with `local_only` on, `super` becomes
  `manual`; both keep the stored model, or the surface's default when none is stored.
- `users.preferences.model_by_kind`: `super` and `super_strict` picks go; the surface's default
  applies.
- `system_settings`: the start modes (`routing.*`) and `api_super_agent_enabled` go; the stored
  surface models apply.
- `governance.super_agent_rules` is dropped.

The downgrade restores the empty column only.

Revision ID: 0111
Revises: 0110
Create Date: 2026-12-29
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0111"
down_revision = "0110"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE sessions SET local_only = true WHERE routing_mode = 'super_strict'")
    op.execute(
        "UPDATE sessions SET routing_mode = 'manual' WHERE routing_mode IN ('super', 'super_strict')"
    )
    for key in ("model_by_kind", "modelByKind"):
        op.execute(sa.text(
            "UPDATE users SET preferences = jsonb_set(preferences::jsonb, ARRAY[:key], ("
            " SELECT coalesce(jsonb_object_agg(k, v), '{}'::jsonb)"
            " FROM jsonb_each(preferences::jsonb -> :key) AS picks(k, v)"
            " WHERE v NOT IN ('\"super\"'::jsonb, '\"super_strict\"'::jsonb)))"
            " WHERE jsonb_typeof(preferences::jsonb -> :key) = 'object'"
        ).bindparams(key=key))
    op.execute(
        "DELETE FROM system_settings WHERE key IN ('routing.chat', 'routing.report',"
        " 'routing.slides', 'routing.sheet', 'api_super_agent_enabled')"
    )
    op.drop_column("governance", "super_agent_rules")


def downgrade() -> None:
    op.add_column("governance", sa.Column(
        "super_agent_rules", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")))
