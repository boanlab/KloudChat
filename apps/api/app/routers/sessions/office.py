"""Office files and forms in a turn: which file is meant and the rules for writing it."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from typing import Any

from sqlmodel import col, delete, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models.chat import ChatSession, SessionKind
from app.models.user import User
from app.models.workspace import Artifact, ArtifactKind, ArtifactVersion, StoredFile
from app.routers.sessions.asks import _ask_of
from app.routers.sessions.common import log
from app.routers.sessions.documents import _report_output
from app.schemas.chat import SendMessage
from app.services import (
    docx_doc,
    docx_edit,
    form_files,
    hwp_doc,
    hwpx_edit,
    office_doc,
    office_edit,
    pptx_doc,
    report_office,
    revise,
    sheet_doc,
)
from app.services.context import requests_web_search

#: what a report or slides conversation's own document may be: the one its panel shows
_SURFACE_KINDS = {
    SessionKind.report: (ArtifactKind.report, ArtifactKind.hwp, ArtifactKind.docx),
    SessionKind.slides: (ArtifactKind.deck, ArtifactKind.pptx),
    SessionKind.sheet: (ArtifactKind.xlsx,),
}


async def _opened_document(
    db: AsyncSession, user: User, session: ChatSession, opened: Any
) -> Artifact | None:
    """The document open beside the chat (`SendMessage.open_artifact`) if it is this person's and
    conversation's, else None; it becomes the conversation's document (`session.artifact_id`)."""
    if opened is None or not getattr(opened, "id", ""):
        return None
    found = await db.get(Artifact, opened.id)
    if found is None or found.user_id != user.id or found.session_id != session.id:
        return None
    if (found.kind in _SURFACE_KINDS.get(session.kind, ())
            and session.artifact_id != found.id and not session.pending):
        session.artifact_id = found.id
        db.add(session)
        await db.commit()
        await db.refresh(session)
    return found


async def _office_report(db: AsyncSession, session: ChatSession) -> Artifact | None:
    """The office file (HWP, Word or PowerPoint) of a report or slides conversation, or None."""
    if session.kind not in (SessionKind.report, SessionKind.slides) or not session.artifact_id:
        return None
    found = await db.get(Artifact, session.artifact_id)
    if found is None or found.session_id != session.id:
        return None
    wanted = (report_office.FORMATS if session.kind is SessionKind.report
              else {ArtifactKind.pptx: "pptx"})
    return found if found.kind in wanted else None


#: 「전체를 다시 써」, 「처음부터 다시」: the whole document written anew, by its writer
_WHOLE_REWRITE = re.compile(
    r"(?:전체|전부|통째로|처음부터|새로)\s{0,4}(?:를|을)?\s{0,4}(?:다시\s{0,4})?(?:써|작성|만들)|"
    r"다시\s{0,4}(?:써|작성해|만들어)\s{0,4}(?:줘|주세요)\s{0,2}$|\b(?:rewrite|redo)\s+(?:the\s+)?"
    r"(?:whole|entire|all)\b", re.I)


async def _web_edit_target(db: AsyncSession, session: ChatSession,
                           payload: SendMessage) -> Artifact | None:
    """The web report or deck an edit turn works on in place (`report_*`/`deck_*` tools).

    None for turns the document writers keep: card answers, a new document or structure, a
    whole rewrite, a file hand-over, an undo."""
    if session.kind not in (SessionKind.report, SessionKind.slides) or not session.artifact_id:
        return None
    if session.pending or payload.approve or payload.answers is not None:
        return None
    text = payload.content or ""
    if (revise.obviously_new(text) or revise.asks_restructure(text)
            or _WHOLE_REWRITE.search(text) or revise.asks_undo(text)[0]
            or (revise.export_request(text) or (None, True))[1] is False):
        return None
    found = await db.get(Artifact, session.artifact_id)
    wanted = ArtifactKind.report if session.kind is SessionKind.report else ArtifactKind.deck
    if (found is None or found.kind is not wanted or found.session_id != session.id
            or not (found.data or {}).get("sections" if wanted is ArtifactKind.report
                                           else "slides")):
        return None
    return found


def _form_kinds_of(kind: SessionKind, output: str | None, request: str) -> tuple[str, ...]:
    """The form kinds a turn's document can follow: a deck's PowerPoint, a Word report's."""
    if kind is SessionKind.slides:
        return ("pptx",)
    if kind is SessionKind.sheet:
        return ("xlsx",)
    if kind is SessionKind.report and _report_output(output or "", request) == "docx":
        return ("docx",)
    return ()


async def _turn_forms(db: AsyncSession, user: User, session: ChatSession,
                      payload: SendMessage) -> form_files.TurnForms:
    """This turn's attached forms: the attachments' roles (the chip's, else the file's profile
    and the request's words), kept on the conversation. The agent's and the project's saved
    forms are found where the document is written (`form_files.for_session`)."""
    ids = list(dict.fromkeys(payload.attachments or []))
    rows = list((await db.exec(select(StoredFile).where(
        col(StoredFile.id).in_(ids), StoredFile.user_id == user.id))).all()) if ids else []
    by_id = {row.id: row for row in rows}
    rows = [by_id[i] for i in ids if i in by_id]
    turn = form_files.choose(rows, payload.attachment_roles, payload.content)
    turn.material += [i for i in ids if i not in by_id]
    if form_files.remember(session, turn, payload.saved_forms_off):
        db.add(session)
    return turn


#: a request that asks for a web search in its own words (「찾아서」, 「검색해」, 「최신」)
_ASKS_SEARCH = re.compile(
    r"검색|찾아\s{0,2}(?:서|보고|봐)|최신|요즘|동향|(?<![A-Za-z])(?:search|latest)(?![A-Za-z])",
    re.I)


async def _hwpx_form_surface(db: AsyncSession, user: User, session: ChatSession) -> None:
    """A report asked as an HWP file in a conversation following a 한글 form: the form becomes
    the conversation's HWP document, filled in place (`hwpx_form`)."""
    if session.kind is not SessionKind.report or session.artifact_id:
        return
    form = await form_files.for_session(db, session, "hwpx")
    if form is None:
        return
    from app.services import hwpx_form

    title = re.sub(r"\.hwpx?$", "", form.choice.name, flags=re.I)[:120] or "한글 문서"
    made = await hwp_doc.create(db, user_id=user.id, title=title, data=hwpx_form.start(form),
                                session_id=session.id, project_id=session.project_id)
    session.artifact_id = made.id
    db.add(session)
    await db.commit()
    await db.refresh(session)


async def _xlsx_form_surface(db: AsyncSession, user: User, session: ChatSession,
                             request: str) -> None:
    """A sheet conversation with an Excel form (its agent's or project's, unless taken off) and
    a table asked for, and no workbook yet: the form becomes the conversation's workbook, its
    sample values taken out (`sheet_form`), and the turn fills it through the sheet tools."""
    if session.kind is not SessionKind.sheet or session.artifact_id:
        return
    if not _WRITES_DOCUMENT.search(_ask_of(request)):
        return
    form = await form_files.for_session(db, session, "xlsx")
    if form is None:
        return
    from app.services import sheet_doc, sheet_form

    try:
        title, data = sheet_form.start(form)
        made = await sheet_doc.create(db, user_id=user.id, title=title, data=data,
                                      session_id=session.id, project_id=session.project_id)
    except Exception:  # noqa: BLE001 — a form that cannot be copied leaves a plain new sheet
        log.warning("excel form %s could not start a sheet", form.choice.file_id, exc_info=True)
        return
    session.artifact_id = made.id
    db.add(session)
    await db.commit()
    await db.refresh(session)


async def _drop_unwritten_blank(db: AsyncSession, session: ChatSession, ctx: Any) -> bool:
    """Removes a slides conversation's blank deck when every `pptx_write` failed, so no empty
    「PowerPoint 문서」 is offered."""
    if session.kind is not SessionKind.slides or not session.artifact_id:
        return False
    if not (getattr(ctx, "tool_calls", None) or {}).get("pptx_write"):
        return False
    if (getattr(ctx, "pptx", None) or {}).get("saved"):
        return False
    artifact = await db.get(Artifact, session.artifact_id)
    if (artifact is None or artifact.kind is not ArtifactKind.pptx or artifact.version != 1
            or _written(artifact)):
        return False
    blobs = await office_doc.kept_files(db, [artifact])
    await db.exec(delete(ArtifactVersion).where(ArtifactVersion.artifact_id == artifact.id))
    await db.delete(artifact)
    session.artifact_id = None
    db.add(session)
    office_doc.drop_files(blobs)
    return True


#: a deck request that wants a paper's figures or tables: 「논문 그림이나 표도 넣어 줘」
_ASKS_FIGURES = re.compile(
    r"(?:논문|paper)[^\n]{0,40}(?:그림|도표|표|figure|table)|(?:그림|도표|figure)[^\n]{0,20}"
    r"(?:넣|포함|보여|insert|include)", re.I)


def _focus_pdf(knowledge: list) -> str | None:
    """The project PDF the turn is about: the one the knowledge budget gave the most to,
    when it got clearly more than any other (`workspace_context._fill_from_lead`)."""
    pdfs = sorted((item for item in knowledge or []
                   if str(getattr(item, "name", "")).lower().endswith(".pdf")
                   and getattr(item, "kept_chars", 0) > 0),
                  key=lambda item: -item.kept_chars)
    if not pdfs:
        return None
    if len(pdfs) > 1 and pdfs[0].kept_chars < 2 * pdfs[1].kept_chars:
        return None
    return pdfs[0].name


_CHAPTER = re.compile(r"^(p(\d+)) \(heading 1\): (.+)$")


def _named_parts(document: Artifact, ask: str) -> str:
    """Where 「3장」, 「2절」 of the ask stand in an HWP or Word file: its `(heading 1)` lines in
    order (`revise.numbered_parts`, as a report's revision counts them), with the paragraphs
    each runs over; `` when the ask names none or the file has no such headings."""
    edit = {ArtifactKind.hwp: hwpx_edit, ArtifactKind.docx: docx_edit}.get(document.kind)
    if edit is None or not re.search(r"\d", ask or ""):
        return ""
    try:
        lines = edit.outline(office_doc.read(document)).splitlines()
    except (OSError, ValueError):
        return ""
    chapters = [(m.group(1), int(m.group(2)), m.group(3)) for line in lines
                if (m := _CHAPTER.match(line))]
    targets = revise.numbered_parts(ask, [name for _, _, name in chapters]) or []
    said = []
    for index in targets:
        pid, at, name = chapters[index]
        end = chapters[index + 1][1] - 1 if index + 1 < len(chapters) else None
        span = f"{pid}~p{end}" if end and end > at else pid
        said.append(f"- {index + 1}장: {span} 「{office_edit.short(name, 60)}」 (제목 {pid})")
    if not said:
        return ""
    return ("# 메시지의 장 번호가 가리키는 곳 (문서의 장 제목을 차례로 센 것)\n"
            + "\n".join(said))


def _document_preset(
    document: Artifact | None, tool_names: set[str]
) -> tuple[str, dict] | None:
    """A written HWP, Word or PowerPoint document beside the chat is read first, by the
    server: the model answers from what the file says now (a hand save included) and edits by
    those numbers."""
    if document is None:
        return None
    tool = f"{document.kind.value}_read"
    if tool not in tool_names:
        return None
    return (tool, {}) if _written(document) else None


def _written(document: Artifact) -> bool:
    """The document holds text: a blank one (an office file's outline empty, its `slides` only
    a count) is written into, not read first."""
    data = document.data or {}
    listed = [data.get("sections"), data.get("slides")]
    return bool(str(data.get("text") or "").strip() or data.get("cells")
                or any(isinstance(rows, list) and rows for rows in listed))


def _blank_write_first(
    document: Artifact | None, tool_names: set[str], content: str, session: ChatSession
) -> str | None:
    """`<kind>_write` when the document beside the chat is still blank and the turn asks for
    content (or the surface opened it for this request), unless the person asked for a search:
    the first write goes into the file, not a round of research into the chat."""
    if document is None or _document_preset(document, tool_names) is not None:
        return None
    tool = f"{document.kind.value}_write"
    if tool not in tool_names or requests_web_search(content):
        return None
    asked = bool(_WRITES_DOCUMENT.search(_ask_of(content))) or (
        session.kind is not SessionKind.chat and document.id == session.artifact_id)
    return tool if asked else None


#: 「한글 문서로」, 「Word로」: a request for an HWP or Word document (`report_office`)
_ASKS_HWP, _ASKS_DOCX = report_office.ASKS_HWP, report_office.ASKS_DOCX
#: 「PowerPoint로」, 「pptx 파일」, 「파워포인트」, 「PPT 파일로」: a request for a PowerPoint file.
#: A bare 「PPT 만들어 줘」 or 「발표 자료」 is any deck: it stays with the slides surface.
_ASKS_PPTX = re.compile(
    r"(?<![A-Za-z])pptx(?![A-Za-z])|(?<![A-Za-z])(?:ms\s?)?power\s?point(?![A-Za-z])|"
    r"파워\s?포인트|(?<![A-Za-z])ppt\s{0,2}(?:파일|files?)",
    re.I,
)
#: 「엑셀 파일로」, 「xlsx」, 「스프레드시트」: a request for an Excel file; any chat may make one
_ASKS_XLSX = re.compile(
    r"(?<![A-Za-z])xlsx(?![A-Za-z])|엑셀\s{0,2}(?:파일|문서|시트|표|로|으로)|스프레드\s?시트|"
    r"(?<![A-Za-z])excel\s{0,2}(?:files?|sheets?|workbooks?)(?![A-Za-z])", re.I)
#: a request to write, fill or change a document (not a question about it)
_WRITES_DOCUMENT = re.compile(
    r"작성|써\s{0,2}(?:줘|주세요|줄래)|쓰고|만들어|채워|넣어|고쳐|바꿔|수정|정리해|추가해|옮겨|"
    r"\b(?:write|draft|fill|edit|change|update)\b", re.I)
#: what a chat with an office document open beside it is told about writing into it
async def _canned(text: str) -> AsyncIterator[dict[str, Any]]:
    """A turn whose whole answer is `text`: no model is called."""
    yield {"type": "delta", "text": text}
    yield {"type": "usage", "inputTokens": 0, "outputTokens": 0}


def _canned_or(text: str, turn: AsyncIterator[dict[str, Any]]) -> AsyncIterator[dict[str, Any]]:
    return _canned(text) if text else turn


#: tool hops a turn that fills a 한글 form may use beyond the usual cap
_FORM_HOPS = 6
#: extra hops for a table question: a retry of the code run after a failed first try
_TABLE_HOPS = 4
#: the file a table pasted into the message is kept as, for code to read
_PASTED_TABLE = "pasted_table.csv"
_OFFICE_RULE = (
    "The document 「{title}」 is open in the editor beside this chat. When the person asks to "
    "write, fill or change a document, do it in that file with {p}_write (a blank or new "
    "document) or {p}_read then {p}_edit: never paste the document into the chat instead, "
    "and do not search the web unless the person asked for facts from it. Say only what the "
    "tools report as saved; if an edit failed or an op is missing, say so plainly. Never "
    "invent names, numbers, dates or attachments (붙임): leave a bracket blank like "
    "「[담당자]」 and say what is still missing. Do not delete text the person typed unless "
    "they asked for exactly that; ask first. To undo, use {p}_restore."
)
#: what a web report or deck conversation's edit turn is told (`tools/web_doc`)
_WEB_RULE = (
    "The document 「{title}」 is open beside this chat. The person's message is about it: "
    "answer a question from {p}_read; for a change, call {p}_read, then {p}_edit with the "
    "smallest ops that do exactly what was asked (a word: replace_text; one section or slide: "
    "only that one). Leave every other part as it is. Keep counts the person gave (slides, "
    "sections, items, sentences) and say the real count after. Say only what the tool reports "
    "as saved; if an op was refused, say so plainly. Never invent names, numbers, dates or "
    "attachments: leave a bracket blank like 「[담당자]」 and say what is missing. Do not delete "
    "text the person typed unless they asked for exactly that; ask first. Shortening "
    "(「절반으로」, 「줄여」) shortens: keep the tables and lists, cut words and rows."
)
#: office documents a chat works on beside it: tool prefix, service, what asks for one
_OFFICE = (
    ("hwp", hwp_doc, _ASKS_HWP), ("docx", docx_doc, _ASKS_DOCX), ("pptx", pptx_doc, _ASKS_PPTX),
    ("xlsx", sheet_doc, _ASKS_XLSX),
)
