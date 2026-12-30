"""Chatbot sharing is gone, and what it stored with it.

- The chatbots, their versions, visitors, counters, slots, questions and keys: seven tables.
- Conversations visitors had with a chatbot (`sessions.publication_id`), their messages and
  pipeline runs, and the five `sessions` columns that marked them.
- The hidden agent copies a version answered from (`agents.snapshot_of`) and their knowledge text.
- `credit_ledger.publication_id` goes; the ledger rows stay, so past usage and credits hold.
- `governance.published_concurrency_max`, and the `shared` notice switch in `users.preferences`.

The audit log keeps its rows. Nothing deleted here comes back: the downgrade restores the empty
columns and tables only.

Revision ID: 0112
Revises: 0111
Create Date: 2026-12-30
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0112"
down_revision = "0111"
branch_labels = None
depends_on = None

_TABLES = (
    "publication_keys", "publication_questions", "publication_slots", "publication_counters",
    "publication_visitors", "publication_versions", "publications",
)


def upgrade() -> None:
    bots = "SELECT id FROM sessions WHERE publication_id IS NOT NULL"
    for table in ("messages", "pipeline_runs"):
        op.execute(f"DELETE FROM {table} WHERE session_id IN ({bots})")
    op.execute("DELETE FROM sessions WHERE publication_id IS NOT NULL")

    copies = "SELECT id FROM agents WHERE snapshot_of IS NOT NULL"
    op.execute(f"DELETE FROM files WHERE agent_id IN ({copies})")
    op.execute("DELETE FROM agents WHERE snapshot_of IS NOT NULL")

    for table in _TABLES:
        op.drop_table(table)

    op.drop_index("ix_sessions_visitor_id", table_name="sessions")
    op.drop_index("ix_sessions_publication_id", table_name="sessions")
    for name in ("viewable", "shared_at", "publication_version_id", "visitor_id",
                 "publication_id"):
        op.drop_column("sessions", name)
    op.drop_index("ix_agents_snapshot_of", table_name="agents")
    op.drop_column("agents", "snapshot_of")
    op.drop_column("credit_ledger", "publication_id")
    op.drop_column("governance", "published_concurrency_max")

    # an unknown event name in stored preferences would be refused on read
    for key in ("push_events", "pushEvents"):
        op.execute(sa.text(
            "UPDATE users SET preferences = preferences::jsonb #- ARRAY[:key, 'shared']"
            " WHERE jsonb_typeof(preferences::jsonb -> :key) = 'object'"
        ).bindparams(sa.bindparam("key", key, type_=sa.Text)))


def downgrade() -> None:
    text = sa.String
    json = JSONB
    ts = sa.DateTime(timezone=True)

    op.create_table(
        "publications",
        sa.Column("id", text(), nullable=False),
        sa.Column("owner_id", text(), nullable=False),
        sa.Column("agent_id", text(), nullable=False, server_default=""),
        sa.Column("slug", text(), nullable=False),
        sa.Column("title", text(), nullable=False, server_default=""),
        sa.Column("description", text(), nullable=False, server_default=""),
        sa.Column("visibility", text(length=20), nullable=False, server_default="internal"),
        sa.Column("status", text(length=20), nullable=False, server_default="draft"),
        sa.Column("pause_reason", text(length=40), nullable=False, server_default=""),
        sa.Column("active_version_id", text(), nullable=True),
        sa.Column("branding", json, nullable=True),
        sa.Column("limits", json, nullable=True),
        sa.Column("features", json, nullable=True),
        sa.Column("show_process", text(length=20), nullable=False, server_default="summary"),
        sa.Column("show_sources", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("retention_days", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("conversation_view", text(length=8), nullable=False, server_default="off"),
        sa.Column("consent_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", ts, nullable=False),
        sa.Column("updated_at", ts, nullable=False),
        sa.Column("published_at", ts, nullable=True),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_publications_owner_id", "publications", ["owner_id"])
    op.create_index("ix_publications_agent_id", "publications", ["agent_id"])
    op.create_index("ix_publications_slug", "publications", ["slug"], unique=True)

    op.create_table(
        "publication_versions",
        sa.Column("id", text(), nullable=False),
        sa.Column("publication_id", text(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("agent_snapshot_id", text(), nullable=False, server_default=""),
        sa.Column("model", text(), nullable=False, server_default=""),
        sa.Column("note", text(), nullable=False, server_default=""),
        sa.Column("summary", json, nullable=True),
        sa.Column("created_by", text(), nullable=True),
        sa.Column("created_at", ts, nullable=False),
        sa.ForeignKeyConstraint(["publication_id"], ["publications.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("publication_id", "number", name="ux_publication_versions_number"),
    )
    op.create_index("ix_publication_versions_publication_id", "publication_versions",
                    ["publication_id"])

    op.create_table(
        "publication_visitors",
        sa.Column("id", text(), nullable=False),
        sa.Column("publication_id", text(), nullable=False),
        sa.Column("user_id", text(), nullable=True),
        sa.Column("consent_version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("consented_at", ts, nullable=True),
        sa.Column("blocked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("first_seen_at", ts, nullable=False),
        sa.Column("last_seen_at", ts, nullable=False),
        sa.ForeignKeyConstraint(["publication_id"], ["publications.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("publication_id", "user_id", name="ux_publication_visitors_user"),
    )
    op.create_index("ix_publication_visitors_publication_id", "publication_visitors",
                    ["publication_id"])
    op.create_index("ix_publication_visitors_user_id", "publication_visitors", ["user_id"])

    op.create_table(
        "publication_counters",
        sa.Column("publication_id", text(), nullable=False),
        sa.Column("window", text(length=20), nullable=False),
        sa.Column("key", text(length=120), nullable=False),
        sa.Column("value", sa.BigInteger(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(["publication_id"], ["publications.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("publication_id", "window", "key"),
    )

    op.create_table(
        "publication_slots",
        sa.Column("id", text(), nullable=False),
        sa.Column("publication_id", text(), nullable=False),
        sa.Column("acquired_at", ts, nullable=False),
        sa.ForeignKeyConstraint(["publication_id"], ["publications.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_publication_slots_acquired", "publication_slots",
                    ["publication_id", "acquired_at"])

    op.create_table(
        "publication_questions",
        sa.Column("id", text(), nullable=False),
        sa.Column("publication_id", text(), nullable=False),
        sa.Column("version_id", text(), nullable=True),
        sa.Column("text", text(), nullable=False, server_default=""),
        sa.Column("at", ts, nullable=False),
        sa.ForeignKeyConstraint(["publication_id"], ["publications.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_publication_questions_at", "publication_questions",
                    ["publication_id", "at"])

    op.add_column("sessions", sa.Column("publication_id", text(), nullable=True))
    op.add_column("sessions", sa.Column("visitor_id", text(), nullable=True))
    op.add_column("sessions", sa.Column("publication_version_id", text(), nullable=True))
    op.add_column("sessions", sa.Column("shared_at", ts, nullable=True))
    op.add_column("sessions", sa.Column("viewable", sa.Boolean(), nullable=False,
                                        server_default=sa.false()))
    op.create_index("ix_sessions_publication_id", "sessions", ["publication_id"])
    op.create_index("ix_sessions_visitor_id", "sessions", ["visitor_id"])

    op.add_column("credit_ledger", sa.Column("publication_id", text(), nullable=True))

    op.add_column("agents", sa.Column("snapshot_of", text(), nullable=True))
    op.create_index("ix_agents_snapshot_of", "agents", ["snapshot_of"])

    op.add_column("governance", sa.Column("published_concurrency_max", sa.Integer(),
                                          nullable=False, server_default="16"))

    op.add_column("publications", sa.Column("requested_visibility", text(length=20),
                                            nullable=False, server_default=""))
    op.add_column("publications", sa.Column("review_state", text(length=20), nullable=False,
                                            server_default=""))
    op.add_column("publications", sa.Column("review_note", text(), nullable=False,
                                            server_default=""))
    op.add_column("publications", sa.Column("reviewed_at", ts, nullable=True))
    op.add_column("publications", sa.Column("reviewed_by", text(), nullable=True))
    op.add_column("publications", sa.Column("pending_version_id", text(), nullable=True))
    op.add_column("publications", sa.Column("attention_at", ts, nullable=True))
    op.add_column("publications", sa.Column("owner_seen_at", ts, nullable=True))
    op.create_index("ix_publications_review_state", "publications", ["review_state"])

    op.add_column("publication_versions", sa.Column("approved_at", ts, nullable=True))
    op.add_column("publication_versions", sa.Column("approved_by", text(), nullable=True))

    op.add_column("publication_visitors", sa.Column("anon_id", text(length=64), nullable=True))
    op.add_column("publication_visitors", sa.Column("blocked_at", ts, nullable=True))
    op.create_index("ux_publication_visitors_anon", "publication_visitors",
                    ["publication_id", "anon_id"], unique=True)

    op.add_column("publications", sa.Column("channels", json, nullable=True))
    op.add_column("publications", sa.Column("requested_channels", json, nullable=True))
    op.create_table(
        "publication_keys",
        sa.Column("id", text(), primary_key=True),
        sa.Column("publication_id", text(),
                  sa.ForeignKey("publications.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", text(length=80), nullable=False, server_default=""),
        sa.Column("key_hash", text(length=64), nullable=False),
        sa.Column("preview", text(length=40), nullable=False, server_default=""),
        sa.Column("created_by", text(), nullable=True),
        sa.Column("created_at", ts, nullable=False),
        sa.Column("last_used_at", ts, nullable=True),
        sa.Column("revoked_at", ts, nullable=True),
    )
    op.create_index("ix_publication_keys_publication_id", "publication_keys",
                    ["publication_id"])
    op.create_index("ix_publication_keys_key_hash", "publication_keys", ["key_hash"],
                    unique=True)

    op.add_column(
        "publications",
        sa.Column("allow_copy", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
