"""KloudLLM: one `local/<id>` per self-hosted model; "local only" is the conversation's own.

KloudLLM drops the `strict-local/<id>` names (a `local/` model never leaves; the fallback to its
OpenRouter twin is KloudChat's, per conversation):

- `sessions.local_only` (new): on for a conversation whose model was `strict-local/*`.
- `messages.routing.localOnly`: set on a turn a `strict-local/*` model answered, so the
  conversation still reads as internal (`issue_snapshot`, `push`).
- Every stored `strict-local/<id>` becomes `local/<id>`: text columns named `*model*`,
  `system_settings` values, and JSON values anywhere (account allowlists, governance lists and
  the Super Agent table, preferences, stored pipeline turns). An allowlist that held both names
  keeps one.
- The saved LiteLLM master key (`litellm.master_key`) is deleted: KloudChat now holds its own
  KloudLLM application key (`litellm.app_key`, `KLOUDLLM_APP_KEY`).

Downgrade removes the column only; the renames stay (KloudLLM serves no `strict-local/` name).

Revision ID: 0106
Revises: 0105
Create Date: 2026-12-22
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0106"
down_revision = "0105"
branch_labels = None
depends_on = None

OLD = "strict-local/"
NEW = "local/"


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def upgrade() -> None:
    conn = op.get_bind()
    if "local_only" not in {c["name"] for c in sa.inspect(conn).get_columns("sessions")}:
        op.add_column(
            "sessions",
            sa.Column("local_only", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    conn.execute(sa.text("UPDATE sessions SET local_only = true WHERE model LIKE :old"),
                 {"old": OLD + "%"})
    conn.execute(sa.text(
        # an unset routing is stored as JSON null, which `||` would turn into an array
        "UPDATE messages SET routing = CASE WHEN jsonb_typeof(routing) = 'object' "
        "THEN routing ELSE '{}'::jsonb END || '{\"localOnly\": true}'::jsonb WHERE model LIKE :old"), {"old": OLD + "%"})

    columns = conn.execute(sa.text(
        "SELECT table_name, column_name, data_type FROM information_schema.columns "
        "WHERE table_schema = current_schema() "
        "AND data_type IN ('text', 'character varying', 'json', 'jsonb')")).all()
    for table, column, data_type in columns:
        t, c = _quoted(table), _quoted(column)
        if data_type in ("json", "jsonb"):
            conn.execute(sa.text(
                f"UPDATE {t} SET {c} = replace({c}::text, :old, :new)::{data_type} "
                f"WHERE {c}::text LIKE :like"),
                {"old": '"' + OLD, "new": '"' + NEW, "like": '%"' + OLD + "%"})
        elif "model" in column.lower() or (table, column) == ("system_settings", "value"):
            conn.execute(sa.text(
                f"UPDATE {t} SET {c} = :new || substr({c}, :cut) WHERE {c} LIKE :like"),
                {"new": NEW, "cut": len(OLD) + 1, "like": OLD + "%"})

    # one entry per model, first position kept
    conn.execute(sa.text(
        "UPDATE users SET allowed_models = ("
        "  SELECT COALESCE(jsonb_agg(value ORDER BY first), '[]'::jsonb) FROM ("
        "    SELECT value, min(ordinality) AS first"
        "    FROM jsonb_array_elements(users.allowed_models) WITH ORDINALITY"
        "    GROUP BY value) AS kept)"
        " WHERE jsonb_typeof(allowed_models) = 'array'"
        " AND jsonb_array_length(allowed_models) > ("
        "  SELECT count(DISTINCT value) FROM jsonb_array_elements(users.allowed_models))"))

    conn.execute(sa.text("DELETE FROM system_settings WHERE key = 'litellm.master_key'"))


def downgrade() -> None:
    op.drop_column("sessions", "local_only")
