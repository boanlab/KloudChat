"""A conversation remembers that it handled internal material; connector tool names fit every model.

- `sessions.internal_data` (new): on once a turn handled internal material (a project, an
  attachment, a memory), so the conversation stays inside after it leaves the project.
- Stored connector tool names (`agents.tools`, `skills.required_tools`) follow
  `registry.wire_name`: ASCII, at most 64 characters.

Downgrade removes the column only.

Revision ID: 0108
Revises: 0107
Create Date: 2026-12-28
"""

from __future__ import annotations

import hashlib
import json
import re

import sqlalchemy as sa

from alembic import op

revision = "0108"
down_revision = "0107"
branch_labels = None
depends_on = None


def _part(text: str, most: int) -> str:
    if re.fullmatch(r"[A-Za-z0-9_-]+", text) and len(text) <= most:
        return text
    kept = re.sub(r"[^A-Za-z0-9-]+", "-", text).strip("-")[:most - 9].strip("-")
    digest = hashlib.sha256(text.encode()).hexdigest()[:8]
    return f"{kept}-{digest}" if kept else f"c{digest}"


def _wire_name(name: str) -> str:
    if not name.startswith("mcp__") or re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
        return name
    slug, _, tool = name[len("mcp__"):].partition("__")
    return f"mcp__{_part(slug, 24)}__{_part(tool, 33)}"


def upgrade() -> None:
    conn = op.get_bind()
    op.add_column("sessions", sa.Column("internal_data", sa.Boolean(), nullable=False,
                                        server_default=sa.false()))
    conn.execute(sa.text(
        "UPDATE sessions SET internal_data = true WHERE publication_id IS NULL AND EXISTS ("
        " SELECT 1 FROM messages m WHERE m.session_id = sessions.id AND ("
        "  sessions.project_id IS NOT NULL"
        "  OR (jsonb_typeof(m.attachments) = 'array' AND jsonb_array_length(m.attachments) > 0)"
        "  OR m.routing ->> 'action' = 'internal_strict_local'))"))
    for table, column in (("agents", "tools"), ("skills", "required_tools")):
        rows = conn.execute(sa.text(
            f"SELECT id, {column} FROM {table} WHERE {column}::text LIKE '%mcp\\_\\_%'")).all()
        for row_id, names in rows:
            if not isinstance(names, list):
                continue
            renamed = [_wire_name(n) if isinstance(n, str) else n for n in names]
            if renamed != names:
                conn.execute(sa.text(
                    f"UPDATE {table} SET {column} = CAST(:names AS jsonb) WHERE id = :id"),
                    {"names": json.dumps(renamed), "id": row_id})


def downgrade() -> None:
    op.drop_column("sessions", "internal_data")
