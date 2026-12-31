"""Terms, privacy policy and notices: public to read, administrators write and publish them."""

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import Field
from sqlalchemy.exc import IntegrityError

from app.core.deps import AdminUser, DbSession, client_ip
from app.models.legal import DRAFT, LegalDocument
from app.models.user import AuditEvent, User, utcnow
from app.schemas.auth import Wire
from app.services import announcements, legal

router = APIRouter(tags=["legal"])

Kind = Literal["privacy", "terms", "collection", "ai"]


class LegalIn(Wire):
    body_ko: str = Field(default="", max_length=100_000)
    body_en: str = Field(default="", max_length=100_000)
    effective_on: date | None = None


class PublishIn(LegalIn):
    ask_again: bool = True
    #: posts a notice until a later effective date
    announce: bool = True


def _state(row: LegalDocument, standing: LegalDocument | None) -> str:
    if row.withdrawn_at is not None:
        return "withdrawn"
    if row.effective_on is not None and row.effective_on > legal.today():
        return "scheduled"
    return "current" if standing is not None and row.version == standing.version else "past"


def _line(row: LegalDocument, standing: LegalDocument | None) -> dict:
    return {
        "version": row.version,
        "effectiveOn": row.effective_on,
        "publishedAt": row.saved_at,
        "state": _state(row, standing),
    }


def _audit(db, request: Request, admin: User, action: str, kind: str, detail: str) -> None:
    db.add(AuditEvent(
        actor_id=admin.id, action=action, target=kind, detail=detail,
        ip=client_ip(request), user_agent=request.headers.get("User-Agent", "")[:400],
    ))


@router.get("/legal/{kind}")
async def read_document(kind: Kind, db: DbSession, version: int | None = None):
    """The version in force, or an earlier or scheduled one by number."""
    rows = [row for row in await legal.versions(db, kind) if row.withdrawn_at is None]
    standing = legal.standing(rows, legal.today())
    row = standing if version is None else next((r for r in rows if r.version == version), None)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="not_found")
    return {
        "kind": kind,
        **_line(row, standing),
        "bodyKo": row.body_ko,
        "bodyEn": row.body_en,
        "versions": [_line(r, standing) for r in rows],
    }


async def _editor(db, kind: str) -> dict:
    rows = await legal.versions(db, kind)
    standing = legal.standing(rows, legal.today())
    draft = await db.get(LegalDocument, (kind, DRAFT))
    newest = next((row for row in rows if row.withdrawn_at is None), None)
    source = draft or newest
    return {
        "kind": kind,
        "agree": kind in legal.AGREED,
        "bodyKo": source.body_ko if source else await legal.starter(kind, "ko"),
        "bodyEn": source.body_en if source else await legal.starter(kind, "en"),
        "effectiveOn": draft.effective_on if draft else None,
        "source": "draft" if draft else "published" if newest else "starter",
        "draftSavedAt": draft.saved_at if draft else None,
        "versions": [
            {**_line(row, standing), "askAgain": row.ask_again,
             "bodyKo": row.body_ko, "bodyEn": row.body_en}
            for row in rows
        ],
    }


@router.get("/admin/legal")
async def list_documents(admin: AdminUser, db: DbSession):
    return {"today": legal.today(), "documents": [await _editor(db, kind) for kind in legal.KINDS]}


@router.get("/admin/legal/{kind}/starter")
async def starter_text(kind: Kind, admin: AdminUser):
    """The shipped text again, for an editor that starts over."""
    return {"bodyKo": await legal.starter(kind, "ko"), "bodyEn": await legal.starter(kind, "en")}


@router.put("/admin/legal/{kind}/draft")
async def save_draft(kind: Kind, payload: LegalIn, admin: AdminUser, db: DbSession):
    """The working copy; nobody but administrators sees it."""
    draft = await db.get(LegalDocument, (kind, DRAFT)) or LegalDocument(kind=kind, version=DRAFT)
    draft.body_ko, draft.body_en = payload.body_ko, payload.body_en
    draft.effective_on = payload.effective_on
    draft.saved_at, draft.saved_by = utcnow(), admin.id
    db.add(draft)
    await db.commit()
    return await _editor(db, kind)


@router.post("/admin/legal/{kind}/publish")
async def publish(
    kind: Kind, payload: PublishIn, request: Request, admin: AdminUser, db: DbSession
):
    """A new public version of the text sent; the working copy goes."""
    if not payload.body_ko.strip():
        raise HTTPException(422, detail="한국어 본문을 입력하세요.")
    if legal.blanks(payload.body_ko + "\n" + payload.body_en):
        raise HTTPException(422, detail="【 】로 표시된 항목을 모두 채운 뒤 게시하세요.")
    if payload.effective_on is None:
        raise HTTPException(422, detail="시행일을 입력하세요.")
    rows = await legal.versions(db, kind)
    live = [r.effective_on for r in rows if r.withdrawn_at is None and r.effective_on]
    if live and payload.effective_on < max(live):
        raise HTTPException(422, detail="시행일은 이전 버전의 시행일보다 빠를 수 없습니다.")

    version = max((row.version for row in rows), default=DRAFT) + 1
    db.add(LegalDocument(
        kind=kind, version=version, body_ko=payload.body_ko.strip() + "\n",
        body_en=payload.body_en.strip(), effective_on=payload.effective_on, saved_by=admin.id,
        ask_again=payload.ask_again,
    ))
    if payload.announce and payload.effective_on > legal.today():
        db.add(announcements.of_document(
            kind, version, payload.effective_on, revised=bool(live),
            asks=payload.ask_again and kind in legal.AGREED, admin_id=admin.id,
        ))
    draft = await db.get(LegalDocument, (kind, DRAFT))
    if draft is not None:
        await db.delete(draft)
    _audit(db, request, admin, "legal.publish", kind,
           f"version={version} effective={payload.effective_on}")
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="다른 관리자가 먼저 게시했습니다. 화면을 새로고침한 뒤 다시 시도하세요.",
        ) from None
    return await _editor(db, kind)


@router.post("/admin/legal/{kind}/versions/{version}/withdraw")
async def withdraw(kind: Kind, version: int, request: Request, admin: AdminUser, db: DbSession):
    """Off the public screens; the version before it stands again."""
    row = await db.get(LegalDocument, (kind, version)) if version > DRAFT else None
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="not_found")
    if row.withdrawn_at is None:
        row.withdrawn_at = utcnow()
        db.add(row)
        await announcements.drop_document(db, kind, version)
        _audit(db, request, admin, "legal.withdraw", kind, f"version={version}")
        await db.commit()
    return await _editor(db, kind)
