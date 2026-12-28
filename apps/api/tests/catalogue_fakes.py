"""A gateway serving the given catalogue rows, already shaped."""

from __future__ import annotations

from app.services import litellm
from app.services import models as model_service


def serve(monkeypatch, rows: list[dict]) -> None:
    async def model_info():
        return [{"model_name": row["id"], "row": row} for row in rows]

    monkeypatch.setattr(litellm, "model_info", model_info)
    monkeypatch.setattr(model_service, "_shape", lambda entry: dict(entry["row"]))
