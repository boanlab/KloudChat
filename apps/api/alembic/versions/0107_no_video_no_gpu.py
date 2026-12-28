"""Video generation and GPU / model-server monitoring are gone from the app.

- `jobs` (video generation only) is dropped. Clips made earlier stay: they are artifacts.
- The default video model is removed. A person's audio pick moves into the per-surface picks
  (`model_by_kind.av`), and an audio conversation left on a video model goes back to the default.
- `metric_samples` keeps the host, the containers, the API and the models' request log.

Downgrade recreates the empty table only.

Revision ID: 0107
Revises: 0106
Create Date: 2026-12-27
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0107"
down_revision = "0106"
branch_labels = None
depends_on = None

_VIDEO_MODELS = (
    "google/veo-3.1-lite", "google/veo-3.1-fast", "google/veo-3.1", "openai/sora-2-pro",
)


def upgrade() -> None:
    conn = op.get_bind()
    op.drop_table("jobs")
    conn.execute(sa.text("DELETE FROM system_settings WHERE key = 'models.video'"))
    conn.execute(sa.text("DELETE FROM metric_samples WHERE source IN ('vllm', 'gpu')"))
    models = sa.bindparam("models", expanding=True)
    conn.execute(sa.text(
        "UPDATE sessions SET model = '' WHERE model IN :models").bindparams(models),
        {"models": list(_VIDEO_MODELS)})
    for field in ("model_by_kind", "modelByKind"):
        conn.execute(sa.text(
            f"UPDATE users SET preferences = preferences #- '{{{field},av}}' "
            f"WHERE preferences -> '{field}' ->> 'av' IN :models").bindparams(models),
            {"models": list(_VIDEO_MODELS)})
    conn.execute(sa.text(
        "UPDATE users SET preferences = preferences || jsonb_build_object('model_by_kind',"
        " COALESCE(preferences -> 'model_by_kind', '{}'::jsonb)"
        " || jsonb_build_object('av', preferences -> 'av_model_by_mode' ->> 'audio'))"
        " WHERE COALESCE(preferences -> 'av_model_by_mode' ->> 'audio', '') <> ''"))
    conn.execute(sa.text(
        "UPDATE users SET preferences = preferences - 'av_model_by_mode' - 'avModelByMode'"))


def downgrade() -> None:
    op.create_table(
        "jobs",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("session_id", sa.String(), sa.ForeignKey("sessions.id"), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("prompt", sa.String(), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("params", JSONB(), nullable=True),
        sa.Column("provider_job_id", sa.String(), nullable=True),
        sa.Column("artifact_id", sa.String(), nullable=True),
        sa.Column("credits_estimated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("credits_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("progress", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("stage", sa.String(), nullable=False, server_default=""),
        sa.Column("error", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    for column in ("user_id", "session_id", "provider_job_id"):
        op.create_index(f"ix_jobs_{column}", "jobs", [column])
