"""Project sources of a document and the saved report, deck and notes."""

from __future__ import annotations

from typing import Any

from sqlalchemy import func
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.db import SessionLocal
from app.models.chat import ChatSession, follow_document_title
from app.models.user import utcnow
from app.models.workspace import (
    Artifact,
    ArtifactKind,
    ArtifactVersion,
    Memory,
    MemoryType,
    StoredFile,
)
from app.routers.sessions.common import log
from app.services import (
    artifact_versions,
    deck_export,
    design_templates,
    docx_doc,
    elk_layout,
    form_files,
    hwp_doc,
    office_doc,
    pptx_doc,
    report_office,
)
from app.services.workspace_context import ContextFile


def _project_source(item: ContextFile) -> dict[str, Any]:
    """A project file as a document's source; `listed`, `label` and `title` let the writer
    tell a file it only saw in the 「자료 목록」 and name it in an each-item check."""
    return {
        "id": item.id,
        "name": item.name,
        "state": item.state,
        "sourceUrl": item.source_url,
        "locations": list(item.locations),
        **({"listed": True} if item.listed else {}),
        **({"label": item.label} if item.label else {}),
        **({"title": item.title} if item.title else {}),
    }


async def _with_paper_fields(db: AsyncSession, user_id: str,
                             sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Project and attached PDFs with title, authors, year and arXiv link from the stored
    text's first page (`paper_meta`), so a reference never names a work by its file name."""
    from app.services import paper_meta

    ids = [str(s["id"]) for s in sources if s.get("id") and not s.get("sourceUrl")
           and str(s.get("name") or "").lower().endswith(".pdf")]
    if not ids:
        return sources
    rows = (await db.exec(
        select(StoredFile.id, func.substr(StoredFile.text, 1, 20_000))
        .where(col(StoredFile.id).in_(ids), StoredFile.user_id == user_id))).all()
    heads = {str(row[0]): str(row[1] or "") for row in rows}
    out = []
    for source in sources:
        head = heads.get(str(source.get("id") or ""))
        if head and (paper := paper_meta.source_fields(head, str(source.get("name") or ""))):
            source = {**source, "paper": paper}
        out.append(source)
    return out


def _regeneration_summary(request: str) -> str:
    """Version label from the regeneration request."""
    # first line only; `merge_answers` conditions are noise
    said = " ".join(request.split("덧붙인 조건:")[0].split())[:80]
    return f"재생성 전 · {said}" if said else "재생성 전"


async def _store_document(
    db: AsyncSession,
    session: ChatSession,
    *,
    user_id: str,
    project_id: str | None,
    kind: ArtifactKind,
    title: str,
    data: dict,
    summary: str,
    base: dict | None = None,
    drafted: list[str] | None = None,
) -> str:
    """Same-kind regeneration becomes a version; a new kind a new row.

    `base` (`_document_base`) is the document and version the turn started from: if a manual
    save moved past it, the result is kept as a draft (`artifact_versions.draft`) and `drafted`
    gets the reply's sentence."""
    existing = await db.get(Artifact, session.artifact_id) if session.artifact_id else None
    if (
        existing is not None
        and existing.kind is kind
        and existing.user_id == user_id
        and existing.session_id == session.id
        and base
        and base.get("artifactId") == existing.id
        and isinstance(base.get("version"), int)
    ):
        if await artifact_versions.advance(db, existing, base["version"], summary):
            follow_document_title(session, title)
            existing.title, existing.data, existing.updated_at = title, data, utcnow()
            db.add(existing)
            return existing.id
        await db.refresh(existing)
        kept = await artifact_versions.draft(db, existing, title=title, data=data)
        if drafted is not None:
            drafted.append(
                f"작성하는 동안 문서가 저장되어(「{existing.title}」 v{existing.version}) 그 "
                f"버전을 덮어쓰지 않았습니다. 새로 작성한 문서는 따로 저장했습니다: "
                f"「{kept.title}」")
        return kept.id
    follow_document_title(session, title)
    if (
        existing is not None
        and existing.kind is kind
        and existing.user_id == user_id
        and existing.session_id == session.id
    ):
        db.add(
            ArtifactVersion(
                artifact_id=existing.id,
                version=existing.version,
                data=existing.data,
                storage_key=existing.storage_key,
                summary=summary,
            )
        )
        existing.version += 1
        existing.title = title
        existing.data = data
        existing.updated_at = utcnow()
        db.add(existing)
        return existing.id

    artifact = Artifact(
        user_id=user_id,
        session_id=session.id,
        project_id=project_id,
        kind=kind,
        title=title,
        data=data,
    )
    db.add(artifact)
    await db.flush()
    return artifact.id


async def _document_base(session_id: str) -> dict[str, Any]:
    """The conversation's document and its version as a turn starts (`_store_document`'s
    `base`); `{}` when it has none."""
    async with SessionLocal() as db:
        session = await db.get(ChatSession, session_id)
        current = (await db.get(Artifact, session.artifact_id)
                   if session is not None and session.artifact_id else None)
    if current is None:
        return {}
    return {"artifactId": current.id, "version": current.version, "title": current.title}


def _report_output(picked: str, request: str) -> str:
    """`hwp` or `docx`: a pick wins over the file the request names; a report nobody named a
    file for is a 한글 file."""
    if picked in ("hwp", "docx"):
        return picked
    asked = report_office.asked_file(request)
    return asked.value if asked is not None else "hwp"


async def _office_target(
    db: AsyncSession, session: ChatSession, turn: dict[str, Any]
) -> ArtifactKind | None:
    """The office file a report pass is stored as: the file the conversation already wrote
    (a rerun), else the turn's pick, else a 한글 file; only an HTML report the conversation
    already has stays one (None)."""
    current = await db.get(Artifact, session.artifact_id) if session.artifact_id else None
    if current is not None and current.session_id == session.id:
        return current.kind if current.kind in report_office.FORMATS else None
    asked = str(turn.get("office") or "")
    return ArtifactKind(asked) if asked in {k.value for k in report_office.FORMATS} \
        else ArtifactKind.hwp


async def _deck_office_target(
    db: AsyncSession, session: ChatSession, turn: dict[str, Any]
) -> bool:
    """Whether a deck pass is stored as a PowerPoint file: yes for a new deck; a conversation's
    existing deck keeps its kind (a web deck stays one)."""
    current = await db.get(Artifact, session.artifact_id) if session.artifact_id else None
    if current is not None and current.session_id == session.id:
        return current.kind is ArtifactKind.pptx
    return True


async def _store_office_deck(
    db: AsyncSession,
    session: ChatSession,
    *,
    user_id: str,
    project_id: str | None,
    title: str,
    summary: str,
    slides: list[dict],
    tokens: dict | None,
    template: design_templates.DesignTemplate | None,
    base: dict | None = None,
    drafted: list[str] | None = None,
) -> str:
    """The deck's slides as a PowerPoint file (`deck_export`, or the conversation's PowerPoint
    form): a new pptx artifact, or the next version of the conversation's.

    If a manual save moved the version past `base`, the file is kept as a new document and
    `drafted` says so."""
    await elk_layout.prepare(deck_export.layout.figure_sources(slides))
    form = await form_files.for_session(db, session, "pptx")
    blob = b""
    if form is not None:
        try:
            blob = pptx_doc.on_form(form, title, slides)
        except ValueError as exc:
            log.warning("deck of %s not written on its form: %s", session.id, exc)
    if not blob:
        blob = deck_export.pptx.to_pptx(title, slides, tokens=tokens,
                                   template=template.pptx_template if template else "")
    current = await db.get(Artifact, session.artifact_id) if session.artifact_id else None
    if (current is not None and current.kind is ArtifactKind.pptx
            and current.session_id == session.id):
        expected = (base or {}).get("version") if (base or {}).get("artifactId") == current.id \
            else current.version
        try:
            saved = await pptx_doc.save(db, current, blob, expected=int(expected or 0),
                                        summary=summary, title=title)
        except office_doc.Conflict:
            await db.refresh(current)
            kept = await pptx_doc.create(
                db, user_id=user_id, title=f"{title}{artifact_versions.DRAFT_SUFFIX}"[:200],
                data=blob, session_id=session.id, project_id=project_id)
            if drafted is not None:
                drafted.append(
                    f"작성하는 동안 문서가 저장되어(「{current.title}」 v{current.version}) 그 "
                    f"버전을 덮어쓰지 않았습니다. 새로 작성한 문서는 따로 저장했습니다: "
                    f"「{kept.title}」")
            return kept.id
        follow_document_title(session, title)
        return saved.id
    follow_document_title(session, title)
    made = await pptx_doc.create(db, user_id=user_id, title=title, data=blob,
                                 session_id=session.id, project_id=project_id)
    return made.id


async def _store_office_report(
    db: AsyncSession,
    session: ChatSession,
    kind: ArtifactKind,
    *,
    user_id: str,
    project_id: str | None,
    title: str,
    summary: str,
    data: dict,
    base: dict | None = None,
    drafted: list[str] | None = None,
) -> str:
    """The report's sections as an HWP or Word file: a new office artifact, or the next version of
    the conversation's.

    If a manual save moved the version past `base`, the file is kept as a new document and
    `drafted` says so."""
    service = hwp_doc if kind is ArtifactKind.hwp else docx_doc
    # a Word report follows the conversation's Word form (`docx_form`)
    form = await form_files.for_session(db, session, "docx") \
        if kind is ArtifactKind.docx else None
    blob = await report_office.write(kind, title, data, form=form)
    current = await db.get(Artifact, session.artifact_id) if session.artifact_id else None
    if current is not None and current.kind is kind and current.session_id == session.id:
        expected = (base or {}).get("version") if (base or {}).get("artifactId") == current.id \
            else current.version
        try:
            saved = await service.save(db, current, blob, expected=int(expected or 0),
                                       summary=summary, title=title)
        except office_doc.Conflict:
            await db.refresh(current)
            kept = await service.create(
                db, user_id=user_id, title=f"{title}{artifact_versions.DRAFT_SUFFIX}"[:200],
                data=blob, session_id=session.id, project_id=project_id)
            if drafted is not None:
                drafted.append(
                    f"작성하는 동안 문서가 저장되어(「{current.title}」 v{current.version}) 그 "
                    f"버전을 덮어쓰지 않았습니다. 새로 작성한 문서는 따로 저장했습니다: "
                    f"「{kept.title}」")
            return kept.id
        follow_document_title(session, title)
        return saved.id
    follow_document_title(session, title)
    made = await service.create(db, user_id=user_id, title=title, data=blob,
                                session_id=session.id, project_id=project_id)
    return made.id


async def _store_notes(
    db: AsyncSession,
    user_id: str,
    session_id: str,
    project_id: str,
    notes: list[dict],
) -> None:
    """Writes handoff notes as memories scoped to project else session; `key` dedupes."""
    scope = project_id or session_id
    for note in notes:
        name = note["key"]
        existing = (
            await db.exec(
                select(Memory).where(
                    Memory.user_id == user_id,
                    Memory.scope == scope,
                    Memory.name == name,
                )
            )
        ).first()
        # byline on the description, not the body
        author = note.get("author") or ""
        description = f"{note['title']} — {author}" if author else note["title"]
        if existing is not None:
            existing.description = description[:400]
            existing.body = note["body"]
            existing.updated_at = utcnow()
            db.add(existing)
            continue
        db.add(
            Memory(
                user_id=user_id,
                name=name,
                description=description[:400],
                # a finding, not self-description
                type=MemoryType.reference,
                body=note["body"],
                scope=scope,
            )
        )
