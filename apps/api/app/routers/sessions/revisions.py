"""Revising, undoing and handing over a document."""

from __future__ import annotations

import asyncio
import copy
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.db import SessionLocal
from app.models.chat import ChatSession, Message, Role, TurnFailure
from app.models.user import utcnow
from app.models.workspace import Artifact, ArtifactKind
from app.pipeline import export_stages, revise_stages
from app.pipeline import registry as pipeline_registry
from app.pipeline import runs as pipeline_runs
from app.pipeline.bundle import Bundle as PipelineBundle
from app.pipeline.bundle import Request as PipelineRequest
from app.pipeline.runner import Runner as PipelineRunner
from app.pipeline.runner import records_default as pipeline_records_on
from app.pipeline.stage import Context as PipelineContext
from app.pipeline.stage import StepRecord
from app.routers.sessions.common import _part_texts, log
from app.routers.sessions.runs import _persist_run, _run_event
from app.routers.sessions.stream import _settle_stopped_document, _until_stopped
from app.services import artifact_versions, revise
from app.services import chat as chat_service

#: Citation style per format; APA otherwise.
_CITATION_STYLES = {"paper": "IEEE", "lab": "IEEE", "review": "IEEE"}


def _skeleton(artifact: Artifact) -> list[str]:
    """Document part names in order: slide titles or section headings."""
    data = artifact.data or {}
    if artifact.kind is ArtifactKind.deck:
        return [str(p.get("title") or "") for p in data.get("slides") or []]
    return [str(p.get("heading") or "") for p in data.get("sections") or []]


async def _revision_plan(
    db: AsyncSession,
    session: ChatSession,
    *,
    instruction: str,
    model: dict,
    api_key: str,
) -> tuple[revise.Plan | None, list[str]]:
    """Where an instruction lands, plus the skeleton; `(None, [])` without a document."""
    artifact = await db.get(Artifact, session.artifact_id) if session.artifact_id else None
    if artifact is None or not artifact.data:
        return None, []
    skeleton = _skeleton(artifact)
    if not skeleton:
        return None, []
    if revise.asks_question(instruction):
        # a question is no edit: not planned (nor re-planned as a new outline)
        return revise.Plan(scope="parts", targets=[], note=instruction), skeleton
    rename = (revise.title_rename(instruction, skeleton)
              if getattr(artifact, "kind", None) != ArtifactKind.deck else None)
    if rename is not None and rename[1] is None:
        # the title is renamed by hand; plan the rest without it
        instruction = revise.without_title_clause(instruction)
        if not instruction:
            return revise.Plan(scope="parts", targets=[], note=f"제목 → {rename[0]}"), skeleton
    if (swap := revise.order_swap(instruction, skeleton)) is not None:
        # swap done in place: planner would read 「순서」 as restructure and redraw
        first, second = swap
        return revise.Plan(
            scope="parts", targets=[], note=f"{skeleton[first]} ↔ {skeleton[second]}"
        ), skeleton
    if revise.theme_accent(instruction):
        # a theme colour, set in the design by hand in the revise route
        return revise.Plan(scope="parts", targets=[], note=instruction), skeleton
    if revise.title_block_fields(
            instruction, ((artifact.data or {}).get("titleBlock") or {}).get("fields") or []):
        # the head's fields (작성일, 작성자 …), filled by hand in the revise route
        return revise.Plan(scope="parts", targets=[], note=instruction), skeleton
    if (move := revise.part_move(instruction, skeleton)) is not None:
        # move the part in place instead of replanning the document
        where = "맨 앞" if move[1] < 0 else f"{skeleton[move[1]]} 뒤"
        return revise.Plan(scope="parts", targets=[],
                           note=f"{skeleton[move[0]]} → {where}"), skeleton
    if (added := revise.explicit_insert(instruction, skeleton)) is not None:
        # 「위험 장을 하나 추가해 줘」 is an insert; a new-document reading would refuse it
        return added, skeleton
    deck = getattr(artifact, "kind", None) == ArtifactKind.deck
    by_code = (revise.only_removes_picture(instruction) or revise.only_removes_chart(instruction)
               if deck else revise.settled_by_code(instruction, skeleton, _part_texts(artifact)))
    if by_code:
        # taken away by hand in the revise route, the rest asked of the parts it names: nothing
        # for the planner to read (nor to read as a new outline)
        return revise.Plan(scope="parts", targets=[], note=instruction), skeleton
    if (named := revise.numbered_parts(instruction, skeleton)) is not None:
        # 「4장을 번호 목록으로」: the part named by number, as asked; no outline reading
        return revise.Plan(scope="parts", targets=named, note=instruction), skeleton
    plan = await revise.plan(
        message=instruction,
        title=artifact.title or "",
        parts=skeleton,
        model=model["id"],
        api_key=api_key,
    )
    if plan.restructures and not revise.asks_restructure(instruction):
        # an outline reading of words asking no new structure: never the document written
        # anew; every part edited in place only for a concrete edit, else asked what to change
        plan = (revise.Plan(scope="whole", targets=list(range(len(skeleton))), note=plan.note,
                            usage=plan.usage) if revise.asks_edit(instruction)
                else revise.Plan(scope="ask", note=plan.note, usage=plan.usage))
    return plan, skeleton


async def _original_request(db: AsyncSession, session: ChatSession) -> str:
    """Conversation's first user message: the document's original ask."""
    first = (
        await db.exec(
            select(Message)
            .where(Message.session_id == session.id, Message.role == Role.user)
            .order_by(col(Message.created_at))
            .limit(1)
        )
    ).first()
    return str(first.content or "").strip() if first else ""


async def _revise_document(
    *,
    user_id: str,
    api_key: str,
    session_id: str,
    model: dict,
    instruction: str,
    routing: dict[str, Any] | None = None,
    plan: revise.Plan | None = None,
    planner: dict | None = None,
    #: formats asked in the same turn (「견적 고치고 PDF로」), handed over after the edit
    export_after: list[str] | None = None,
    #: set by the stop button (`_stoppable`)
    stopping: asyncio.Event | None = None,
) -> AsyncIterator[str]:
    """Applies one instruction to the document via its `revise` pipeline; no regeneration."""
    usage = {"inputTokens": 0, "outputTokens": 0}
    if routing:
        yield chat_service.sse({"type": "privacy_route", **routing})

    turn = {"user_id": user_id, "model": model, "routing": routing,
            "export_after": export_after}
    # `revise-load` first: the revise pipeline depends on what's on screen
    loading = PipelineBundle(request=PipelineRequest(
        text="", model=model["id"], api_key=api_key, instruction=instruction,
        session_id=session_id, turn=turn))
    load = PipelineRunner([pipeline_registry.stage("revise-load")], name="revise.load",
                          emit_records=False)
    async for event in load.run(loading):
        yield chat_service.sse(event)
    loaded = loading.document.loaded or {}
    if loaded.get("missing") or not loaded:
        yield chat_service.sse({"type": "error", "message": "수정할 문서를 찾지 못했습니다."})
        yield chat_service.sse({"type": "done"})
        return
    is_deck = loaded["kind"] == ArtifactKind.deck.value
    # the version read: the revision is saved onto it only (`revise-save`); the person's
    # standing rules reach every part rewritten (`revise-rewrite`)
    turn["base"] = {"artifactId": loaded.get("artifactId"), "version": loaded.get("version"),
                    "title": loaded.get("title")}
    turn["standing"] = list(loaded.get("standing") or [])
    turn["history"] = list(loaded.get("history") or [])
    # every part as read: an untouched part is saved as it was if a rewrite dropped its figures
    # (`revise-save`)
    turn["before_parts"] = copy.deepcopy(
        list(loaded["data"].get("slides") if is_deck else loaded["data"].get("sections") or []))
    data = dict(loaded["data"])
    parts = list(data.get("slides") if is_deck else data.get("sections") or [])
    if not parts:
        yield chat_service.sse({"type": "error", "message": "수정할 내용이 없습니다."})
        yield chat_service.sse({"type": "done"})
        return

    # revise flow (`*.toml` `revise`); early-ending stages send their own close
    doc_format = str((data.get("titleBlock") or {}).get("format") or "")
    work = revise_stages.bundle_for(
        request=str(loaded.get("request") or ""), instruction=instruction, model=model,
        planner=planner, api_key=api_key, is_deck=is_deck, title=str(loaded.get("title") or ""),
        data=data, parts=parts, material=list(loaded.get("material") or []), plan=plan,
        format_id=doc_format, usage=usage, session_id=session_id, turn=turn,
    )
    work.steps.extend(loading.steps)
    pipe = (pipeline_registry.pipeline("deck") if is_deck
            else pipeline_registry.for_report(doc_format))
    recorder = pipeline_runs.Recorder(run_id=uuid4().hex)
    recorder.pipeline, recorder.flow = pipe.name, "revise"
    turn["run_id"] = recorder.run_id
    if run_event := _run_event(recorder.run_id, pipe.name, "revise"):
        yield chat_service.sse(run_event)
    if pipeline_records_on():
        for record in loading.steps:
            record.run_id = recorder.run_id
            yield chat_service.sse(record.wire())
    async for chunk in _revise_pass(work, pipe, recorder, session_id=session_id,
                                    user_id=user_id, stopping=stopping):
        yield chunk


def _revise_stages(pipe: Any) -> list:
    """Pipeline's revise flow minus `revise-load` (run beforehand)."""
    return [stage for stage in pipe.stages("revise") if stage.name != "revise-load"]


async def _revise_pass(work: PipelineBundle, pipe: Any, recorder: pipeline_runs.Recorder, *,
                       session_id: str, user_id: str, start: str | None = None,
                       carried: dict | None = None, attempts: dict | None = None,
                       parent: Any = None,
                       stopping: asyncio.Event | None = None) -> AsyncIterator[str]:
    """Revise flow over `work` (from `start` on rerun), then the stored revision's events."""
    runner = PipelineRunner(_revise_stages(pipe), name=f"{pipe.name}.revise", recorder=recorder)
    runner.attempts = dict(attempts or {})
    recorder.begin(work, carried=carried)
    said, errors = [], []
    events = runner.run(work, PipelineContext(options=dict(pipe.options),
                                              run_id=recorder.run_id), start=start)
    if stopping is not None:
        events = _until_stopped(events, stopping)
    try:
        async for event in events:
            if event.get("type") == "delta":
                said.append(str(event.get("text") or ""))
            elif event.get("type") == "error":
                errors.append(str(event.get("message") or ""))
            yield chat_service.sse(event)
    finally:
        if parent is not None:
            _carry_records(work, parent, start)
    saved = work.document.saved or {}
    if stopping is not None and stopping.is_set() and not saved.get("messageId"):
        # stopped before the save: the document stays as it was
        async for chunk in _settle_stopped_document(
                session_id=session_id, user_id=user_id, model=work.request.turn["model"],
                outline_model=None, usage=work.usage, reason="document.revise"):
            yield chunk
        return
    if not saved.get("messageId"):
        # a turn that ended before the save (nothing to change, a failed rewrite) still
        # leaves its reply, so a reload shows it and the composer is free
        message_id = await _store_unsaved_revision(
            work, session_id=session_id, text="".join(said).strip(),
            error=" ".join(e for e in errors if e).strip())
        if message_id:
            saved = {**saved, "messageId": message_id}
    await _persist_run(work, recorder, session_id=session_id, user_id=user_id, saved=saved,
                       parent=parent, from_stage=start)
    if any(r.status == "stopped" for r in work.steps):
        return
    export_after = work.request.turn.get("export_after")
    if saved.get("artifactId"):
        yield chat_service.sse({"type": "artifact", "artifactId": saved["artifactId"]})
    if export_after is not None and saved.get("artifactId"):
        if saved.get("handed"):
            yield chat_service.sse({"type": "step", **saved["handed"]})
        yield chat_service.sse({"type": "delta", "text": saved.get("reply") or ""})
    elif saved.get("artifactId") and start is not None:
        # rerun reply = stored changed count
        yield chat_service.sse({"type": "delta", "text": saved.get("reply") or ""})
    yield chat_service.sse({"type": "usage", **work.usage,
                            "credits": int(saved.get("credits") or 0)})
    yield chat_service.sse({"type": "done"})


async def _store_unsaved_revision(work: PipelineBundle, *, session_id: str, text: str,
                                  error: str) -> str | None:
    """The reply of a revise turn that stopped before `revise-save`: what it said, marked as
    no answer when it failed or said nothing; best effort."""
    turn = work.request.turn
    model = turn.get("model") or {}
    try:
        async with SessionLocal() as db:
            session = await db.get(ChatSession, session_id)
            if session is None:
                return None
            message = Message(
                session_id=session_id, role=Role.assistant, content=text or error,
                failure=TurnFailure.no_answer if error or not text else None,
                usage={**work.usage, "credits": 0}, model=model.get("id"),
                routing=turn.get("routing"),
            )
            db.add(message)
            session.updated_at = utcnow()
            db.add(session)
            await db.commit()
            return message.id
    except Exception:  # noqa: BLE001 — the live reply already reached the person
        log.exception("could not keep the reply of a stopped revision")
        return None


def _carry_records(work: PipelineBundle, parent: Any, start: str | None) -> None:
    """Rerun's records for skipped stages: the parent run's own."""
    if not start:
        return
    earlier = {str(r.get("stage")): r for r in (parent.stages or [])}
    for index, record in enumerate(work.steps):
        if record.status == "skipped" and record.reason == f"resumed from {start}":
            if (row := earlier.get(record.stage)) is not None:
                work.steps[index] = StepRecord.from_dict(row)


async def _export_files(
    artifact: Artifact, formats: list[str], *, user_id: str, session_id: str
) -> tuple[dict | None, str]:
    """Exports the document to asked formats as chat files; `(step or None, reply)`."""
    work = export_stages.bundle_for(artifact=artifact, formats=formats, user_id=user_id,
                                    session_id=session_id)
    async for _event in PipelineRunner([pipeline_registry.stage("export")],
                                       name="export").run(work):
        pass
    return work.document.handed, work.document.reply


async def _hand_over_document(
    *,
    user_id: str,
    session_id: str,
    formats: list[str],
    routing: dict[str, Any] | None = None,
) -> AsyncIterator[str]:
    """Answers a file-only turn; never revises."""
    if routing:
        yield chat_service.sse({"type": "privacy_route", **routing})
    yield chat_service.sse(
        {"type": "step", "id": "export", "label": "파일 만드는 중", "status": "running"}
    )
    async with SessionLocal() as db:
        session = await db.get(ChatSession, session_id)
        artifact = (
            await db.get(Artifact, session.artifact_id) if session and session.artifact_id else None
        )
        if session is None or artifact is None or not artifact.data:
            yield chat_service.sse(
                {"type": "step", "id": "export", "label": "파일 만들기", "status": "error"}
            )
            yield chat_service.sse({"type": "error", "message": "내보낼 문서를 찾지 못했습니다."})
            yield chat_service.sse({"type": "done"})
            return
        step, said = await _export_files(
            artifact, formats, user_id=user_id, session_id=session_id
        )
        if step is None:
            said = said or "파일을 만들지 못했습니다. 파일 탭 → 내보내기에서 내려받으세요."
        db.add(
            Message(
                session_id=session_id,
                role=Role.assistant,
                content=said,
                usage={"inputTokens": 0, "outputTokens": 0, "credits": 0},
                routing=routing,
                steps=[step] if step else None,
            )
        )
        session.updated_at = utcnow()
        db.add(session)
        await db.commit()
    yield chat_service.sse(
        {"type": "step", **step}
        if step
        else {"type": "step", "id": "export", "label": "파일 만들기", "status": "error"}
    )
    yield chat_service.sse({"type": "delta", "text": said})
    yield chat_service.sse({"type": "usage", "inputTokens": 0, "outputTokens": 0, "credits": 0})
    yield chat_service.sse({"type": "done"})


async def _undo_document(
    *,
    user_id: str,
    session_id: str,
    version: int | None,
    routing: dict[str, Any] | None = None,
) -> AsyncIterator[str]:
    """The conversation's document back at an earlier version (the one before the current
    unless named), saved as its newest version from the one it read: a save made meanwhile
    is not overwritten; nothing is rewritten by a model."""
    if routing:
        yield chat_service.sse({"type": "privacy_route", **routing})
    said, artifact_id = "", None
    async with SessionLocal() as db:
        session = await db.get(ChatSession, session_id)
        artifact = (await db.get(Artifact, session.artifact_id)
                    if session is not None and session.artifact_id else None)
        if session is None or artifact is None or artifact.user_id != user_id:
            said = "되돌릴 문서를 찾지 못했습니다."
        else:
            current = artifact.version
            want = version or current - 1
            body = (await artifact_versions.body_at(db, artifact, want)
                    if 1 <= want < current else None)
            if body is None:
                said = (f"되돌릴 버전이 없습니다. 현재 버전은 v{current}이며, v1~v{current - 1} "
                        "중에서 선택할 수 있습니다." if current > 1 else
                        "되돌릴 이전 버전이 없습니다.")
            elif not await artifact_versions.advance(db, artifact, current, f"v{want}로 되돌림"):
                await db.rollback()
                said = "그사이 문서가 저장되어 되돌리지 않았습니다. 다시 요청하세요."
            else:
                artifact.data, artifact.updated_at = body, utcnow()
                db.add(artifact)
                artifact_id = artifact.id
                said = (f"v{want}의 내용으로 되돌려 v{current + 1}로 저장했습니다. 그사이의 버전은 "
                        "버전 기록에 남아 있습니다.")
        if session is not None:
            db.add(Message(session_id=session_id, role=Role.assistant, content=said,
                           usage={"inputTokens": 0, "outputTokens": 0, "credits": 0},
                           routing=routing))
            session.updated_at = utcnow()
            db.add(session)
            await db.commit()
    if artifact_id:
        yield chat_service.sse({"type": "artifact", "artifactId": artifact_id})
    yield chat_service.sse({"type": "delta", "text": said})
    yield chat_service.sse({"type": "usage", "inputTokens": 0, "outputTokens": 0, "credits": 0})
    yield chat_service.sse({"type": "done"})


def _reshaped_plan(plan: dict | None, carry_from: str | None) -> bool:
    """A restructure of the open document with parts planned: written with no outline card."""
    return bool(carry_from) and bool((plan or {}).get("slides") or (plan or {}).get("sections"))
