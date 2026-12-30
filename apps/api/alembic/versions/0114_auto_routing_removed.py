"""Auto model routing is gone, and leftover templates become agents.

- `sessions.routing_mode`: conversations left on `auto` keep their stored model, which now simply
  answers; one with no model follows the surface's default.
- The five `governance.adaptive_*` settings.
- `user_templates.agent_id`: the agent a leftover template is moved to when the API starts.

The audit log keeps its `routing.*` rows. The downgrade restores the empty columns, off.

Revision ID: 0114
Revises: 0113
Create Date: 2026-12-30
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0114"
down_revision = "0113"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("sessions", "routing_mode")
    for name in ("adaptive_routing_enabled", "adaptive_classifier_model_id",
                 "adaptive_economy_model_ids", "adaptive_quality_enabled",
                 "adaptive_quality_model_ids"):
        op.drop_column("governance", name)
    op.add_column("user_templates", sa.Column("agent_id", sa.String()))


def downgrade() -> None:
    op.drop_column("user_templates", "agent_id")
    off = {"nullable": False, "server_default": sa.false()}
    none = {"nullable": False, "server_default": sa.text("'[]'::jsonb")}
    op.add_column("governance", sa.Column("adaptive_routing_enabled", sa.Boolean(), **off))
    op.add_column("governance", sa.Column("adaptive_classifier_model_id", sa.String()))
    op.add_column("governance", sa.Column("adaptive_economy_model_ids", JSONB(), **none))
    op.add_column("governance", sa.Column("adaptive_quality_enabled", sa.Boolean(), **off))
    op.add_column("governance", sa.Column("adaptive_quality_model_ids", JSONB(), **none))
    op.add_column("sessions", sa.Column(
        "routing_mode", sa.String(), nullable=False, server_default="manual"))
