"""Stored pipeline runs."""

from __future__ import annotations

import json
from typing import Any

from app.core.db import SessionLocal
from app.models.chat import Message, PipelineRun
from app.models.workspace import Artifact
from app.pipeline import runs as pipeline_runs
from app.pipeline.bundle import Bundle as PipelineBundle
from app.pipeline.bundle import Request as PipelineRequest
from app.pipeline.runner import records_default as pipeline_records_on
from app.routers.sessions.common import log


def _told_bundle(told: dict[str, Any], *, usage: dict, turn: dict, request: str,
                 session_id: str, approved_plan: dict | None, template: Any,
                 design_tokens: dict | None, model: dict) -> PipelineBundle:
    """Bundle of a writer's events, for `report-save` alone."""
    work = PipelineBundle(request=PipelineRequest(
        text=request, model=model["id"], api_key="", approved_plan=approved_plan,
        template_id=template.id if template else None, design_tokens=design_tokens,
        session_id=session_id, turn=turn))
    work.document.sections = list((told.get("report") or {}).get("sections") or [])
    work.wire = {k: v for k, v in told.items() if k != "report"}
    work.usage = {"inputTokens": 0, "outputTokens": 0, **usage}
    return work


# ── pipeline runs ──


#: Above any real run's snapshots; rejects runaway ones.
_MAX_SNAPSHOTS = 24_000_000


def _run_event(run_id: str, pipeline: str, flow: str, *, parent_id: str | None = None,
               from_stage: str | None = None) -> dict | None:
    """`run` event a recorded pass opens with (records on only)."""
    if not pipeline_records_on():
        return None
    return {"type": "run", "runId": run_id, "pipeline": pipeline, "flow": flow,
            "parentId": parent_id, "fromStage": from_stage}


def _run_status(records: list) -> str:
    statuses = [r.status for r in records]
    return next((x for x in ("failed", "cancelled", "waiting", "stopped") if x in statuses),
                "done")


def _run_summary(work: PipelineBundle, pipeline: str, flow: str, *, run_id: str = "",
                 parent_id: str | None = None, from_stage: str | None = None) -> dict | None:
    """Compact run kept on the message (`routing.run`): records without evidence."""
    if not pipeline_records_on() or not work.steps:
        return None
    return {"id": run_id, "pipeline": pipeline, "flow": flow,
            "status": _run_status(work.steps), "parentId": parent_id, "fromStage": from_stage,
            "stages": [r.stage_wire(evidence=False) for r in work.steps]}


async def _persist_run(work: PipelineBundle, recorder: pipeline_runs.Recorder, *,
                       session_id: str, user_id: str, saved: dict | None = None,
                       parent: Any = None, from_stage: str | None = None,
                       pipeline: str = "", flow: str = "") -> str | None:
    """Keeps the run (`PipelineRun`) and its compact copy on the message; best effort."""
    saved = saved or {}
    pipeline, flow = pipeline or recorder.pipeline, flow or recorder.flow
    snapshots = recorder.snapshots()
    if len(json.dumps(snapshots, ensure_ascii=False, default=str)) > _MAX_SNAPSHOTS:
        # kept without snapshots: records stand, not rerunnable
        log.warning("pipeline run %s too large to keep its snapshots", recorder.run_id)
        snapshots = {}
    try:
        async with SessionLocal() as db:
            artifact = (await db.get(Artifact, saved["artifactId"])
                        if saved.get("artifactId") else None)
            row = PipelineRun(
                id=recorder.run_id, session_id=session_id, user_id=user_id,
                message_id=saved.get("messageId"), artifact_id=saved.get("artifactId"),
                artifact_version=getattr(artifact, "version", None),
                parent_id=parent if isinstance(parent, str) else getattr(parent, "id", None),
                from_stage=from_stage,
                pipeline=pipeline, flow=flow, status=_run_status(work.steps),
                params={"request": recorder.request},
                stages=[r.as_dict() for r in work.steps],
                snapshots=snapshots,
            )
            db.add(row)
            if saved.get("messageId") and (
                    summary := _run_summary(work, pipeline, flow, run_id=recorder.run_id,
                                            parent_id=row.parent_id, from_stage=from_stage)):
                message = await db.get(Message, saved["messageId"])
                if message is not None:
                    message.routing = {**(message.routing or {}), "run": summary}
                    db.add(message)
            await db.commit()
        return recorder.run_id
    except Exception:  # noqa: BLE001
        log.exception("pipeline run %s for session %s not kept", recorder.run_id, session_id)
        return None
