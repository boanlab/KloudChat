"""Usage, storage, audit and governance routes; one billable event stream for all breakdowns."""

from __future__ import annotations

import asyncio
import shutil
from datetime import UTC, datetime, time, timedelta
from datetime import date as date_cls
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query, Request, status
from sqlalchemy import (
    DateTime,
    String,
    and_,
    case,
    cast,
    false,
    func,
    literal,
    not_,
    or_,
    union_all,
)
from sqlmodel import col, select

from app.core.config import settings
from app.core.deps import AdminUser, CurrentUser, DbSession, client_ip
from app.models.chat import ChatSession, Message, Role
from app.models.governance import Governance
from app.models.user import ApiKey, AuditEvent, CreditLedger, User, UserStatus, utcnow
from app.schemas.admin import GovernanceIn
from app.services import (
    adaptive_routing,
    api_key_usage,
    csv_export,
    geoip,
    governance,
    settings_store,
    super_agent,
)
from app.services import audit as audit_service
from app.services import credits as credits_service
from app.services import files as file_service
from app.services import litellm as litellm_service
from app.services import models as model_service
from app.services import storage as storage_service

router = APIRouter(prefix="/admin", tags=["admin"])

#: ledger lines that are use; a changed allowance is written negative too, and is none
_SPENT = ~col(CreditLedger.reason).startswith("allowance.")
#: caller-scoped; separate so no admin route lands here
me_router = APIRouter(prefix="/me", tags=["usage"])

#: ledger reasons without a turn; one request per row
MEDIA_REASONS = (
    "image.generate", "image.edit", "image.chart", "audio.generate", "video.generate",
)

#: free work in `units` (seconds, chunks, pages); one request per row
UNIT_REASONS = (
    "speech.transcribe",
    # speech by an issued key: seconds heard or read aloud
    "api.transcribe",
    "api.speech",
    "index.embed",
    "index.search",
    "ocr.engine",
    "ocr.vision",
    # member-held API key calls: one request per row, tokens in `units`
    api_key_usage.API_KEY_REASON,
)

#: web searches ride on their turn: in totals/days, not bars
SEARCH_REASON = credits_service.SEARCH_REASON


#: cycle boundary = local midnight
_cycle_start = credits_service.cycle_start


def _zone() -> ZoneInfo:
    """Service time zone (`TIMEZONE`): days and months turn at its midnight, as credits do."""
    return ZoneInfo(settings.timezone)


def _since(days: int) -> datetime:
    """Service-zone midnight `days-1` calendar days ago (whole local days), as UTC."""
    first = datetime.now(_zone()).date() - timedelta(days=days - 1)
    return datetime.combine(first, time(), tzinfo=_zone()).astimezone(UTC)


def _local_day(column):
    """Service-zone calendar day of a stored instant (wall-clock midnight, no zone)."""
    return func.date_trunc("day", func.timezone(settings.timezone, column), type_=DateTime())


def _every_day(since: datetime, days: int, rows) -> list[dict]:
    """One zero-filled entry per window day; `since` from `_since`, rows keyed by local day."""
    first = since.astimezone(_zone()).date()
    by_date = {day.date().isoformat(): (int(c), int(n), int(s)) for day, c, n, s in rows}
    return [
        {
            "date": date,
            "credits": by_date.get(date, (0, 0, 0))[0],
            "requests": by_date.get(date, (0, 0, 0))[1],
            "searches": by_date.get(date, (0, 0, 0))[2],
        }
        for date in ((first + timedelta(days=i)).isoformat() for i in range(days))
    ]


#: ledger row's model; session model fallback for media only (stored model = current only)
_SPEND_MODEL = func.nullif(
    func.coalesce(
        col(CreditLedger.model),
        case(
            (col(CreditLedger.reason).in_(MEDIA_REASONS), col(ChatSession.model)),
            else_=None,
        ),
        "",
    ),
    "",
)

#: bot spend surface: billed to owner, shown apart
BOT_SURFACE = "bot"

#: row surface, session fallback; enum cast to text
_SPEND_SURFACE = case(
    (col(CreditLedger.publication_id).is_not(None), literal(BOT_SURFACE)),
    else_=func.coalesce(col(CreditLedger.surface), cast(col(ChatSession.kind), String)),
)


def _events(since: datetime, user_id: str | None = None, until: datetime | None = None):
    """Turns ∪ ledger spend as (day, model, kind, user_id, credits, requests, units, searches).

    `until` is exclusive; None runs to now."""
    turns = (
        select(
            _local_day(col(Message.created_at)).label("day"),
            col(Message.model).label("model"),
            # enum → text for union; bot turns apart
            case(
                (col(ChatSession.publication_id).is_not(None), literal(BOT_SURFACE)),
                else_=cast(col(ChatSession.kind), String),
            ).label("kind"),
            col(ChatSession.user_id).label("user_id"),
            # credits from ledger only (no double count)
            literal(0).label("credits"),
            literal(1).label("requests"),
            literal(0).label("units"),
            literal(0).label("searches"),
        )
        .select_from(Message)
        .join(ChatSession, col(Message.session_id) == col(ChatSession.id))
        .where(Message.role == Role.assistant, Message.created_at >= since)
    )
    spend = (
        select(
            _local_day(col(CreditLedger.created_at)).label("day"),
            _SPEND_MODEL.label("model"),
            _SPEND_SURFACE.label("kind"),
            col(CreditLedger.user_id).label("user_id"),
            (-col(CreditLedger.delta)).label("credits"),
            case((col(CreditLedger.reason).in_((*MEDIA_REASONS, *UNIT_REASONS)), 1), else_=0).label(
                "requests"
            ),
            func.coalesce(col(CreditLedger.units), 0).label("units"),
            case(
                (
                    col(CreditLedger.reason) == SEARCH_REASON,
                    func.coalesce(col(CreditLedger.units), 0),
                ),
                else_=0,
            ).label("searches"),
        )
        .select_from(CreditLedger)
        # outer join: some charges have no conversation
        .join(ChatSession, col(CreditLedger.session_id) == col(ChatSession.id), isouter=True)
        # spend or measured free work; never refills
        .where(
            or_(CreditLedger.delta < 0, col(CreditLedger.units).is_not(None)),
            _SPENT,
            CreditLedger.created_at >= since,
        )
    )
    if until is not None:
        turns = turns.where(Message.created_at < until)
        spend = spend.where(CreditLedger.created_at < until)
    if user_id is not None:
        turns = turns.where(ChatSession.user_id == user_id)
        spend = spend.where(CreditLedger.user_id == user_id)
    return union_all(turns, spend).subquery()


def _unit_of(model: str | None) -> str:
    """`units` name: seconds heard (STT), seconds read aloud (TTS), chunks (embeddings), pages
    (OCR)."""
    name = (model or "").lower()
    if name.startswith("ocr-"):
        return "pages"
    if "whisper" in name or "stt" in name:
        return "seconds"
    if "tts" in name:
        return "spoken"
    if "bge" in name or "embed" in name:
        return "chunks"
    return ""


def _kind(kind) -> str:
    """Surface name; some drivers return the raw enum from a union."""
    return getattr(kind, "value", kind)


def _window(start: date_cls, end: date_cls) -> tuple[datetime, datetime, int]:
    """Service-zone calendar days `start`..`end` inclusive, as UTC bounds (end exclusive)."""
    if end < start:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="range_reversed"
        )
    days = (end - start).days + 1
    if days > 366:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="range_too_long"
        )
    since = datetime.combine(start, time(), tzinfo=_zone()).astimezone(UTC)
    until = datetime.combine(end + timedelta(days=1), time(), tzinfo=_zone()).astimezone(UTC)
    return since, until, days


@router.get("/usage")
async def usage(
    admin: AdminUser,
    db: DbSession,
    days: int = Query(7, ge=1, le=90),
    start: date_cls | None = None,
    end: date_cls | None = None,
):
    """The last `days` days, or the calendar days `start`..`end` (service zone, inclusive)."""
    until: datetime | None = None
    if start is not None or end is not None:
        today = datetime.now(_zone()).date()
        since, until, days = _window(start or end or today, end or today)
    else:
        since = _since(days)
    events = _events(since, until=until)
    credits = func.coalesce(func.sum(events.c.credits), 0)
    requests = func.coalesce(func.sum(events.c.requests), 0)
    units = func.coalesce(func.sum(events.c.units), 0)
    searches = func.coalesce(func.sum(events.c.searches), 0)
    people = func.count(func.distinct(events.c.user_id))

    spent, request_count, search_count, active_users = (
        await db.exec(select(credits, requests, searches, people))
    ).one()

    daily = (
        await db.exec(
            select(events.c.day, credits, requests, searches)
            .group_by(events.c.day)
            .order_by(events.c.day)
        )
    ).all()

    by_model = (
        await db.exec(
            select(events.c.model, credits, requests, people, units)
            .where(events.c.model.is_not(None))
            .group_by(events.c.model)
            .order_by(credits.desc(), requests.desc())
        )
    ).all()

    by_surface = (
        await db.exec(
            select(events.c.kind, credits, requests)
            .where(events.c.kind.is_not(None))
            .group_by(events.c.kind)
            .order_by(credits.desc())
        )
    ).all()

    # residues: no single model / no conversation
    other_credits, loose_credits, loose_requests = (
        await db.exec(
            select(
                func.coalesce(
                    func.sum(case((events.c.model.is_(None), events.c.credits), else_=0)), 0
                ),
                func.coalesce(
                    func.sum(case((events.c.kind.is_(None), events.c.credits), else_=0)), 0
                ),
                func.coalesce(
                    func.sum(case((events.c.kind.is_(None), events.c.requests), else_=0)), 0
                ),
            )
        )
    ).one()

    top_users = (
        await db.exec(
            select(
                User.id,
                User.name,
                User.email,
                User.monthly_credits,
                credits.label("spent"),
                requests.label("asked"),
                searches.label("searched"),
            )
            .select_from(events)
            .join(User, events.c.user_id == col(User.id))
            .group_by(col(User.id), col(User.name), col(User.email), col(User.monthly_credits))
            .order_by(credits.desc(), requests.desc())
        )
    ).all()

    # active accounts only
    allocated = (
        await db.exec(
            select(func.coalesce(func.sum(User.monthly_credits), 0)).where(
                User.status == UserStatus.active
            )
        )
    ).one()

    surfaces = [{"kind": _kind(k), "credits": int(c), "requests": int(n)} for k, c, n in by_surface]
    if loose_credits or loose_requests:
        surfaces.append(
            {"kind": "other", "credits": int(loose_credits), "requests": int(loose_requests)}
        )

    return {
        "days": days,
        "since": since,
        "until": until,
        "totals": {
            "credits": int(spent),
            "requests": int(request_count),
            "searches": int(search_count),
            "activeUsers": int(active_users),
            "allocatedCredits": int(allocated),
            "otherCredits": int(other_credits),
        },
        "daily": _every_day(since, days, daily),
        "byModel": [
            {
                "model": m,
                "credits": int(c),
                "requests": int(n),
                "users": int(u),
                "units": int(x),
                "unit": _unit_of(m),
            }
            for m, c, n, u, x in by_model
        ],
        "bySurface": surfaces,
        # active accounts in window, top spend first
        "topUsers": [
            {
                "id": uid,
                "name": name,
                "email": email,
                "credits": int(spent_u),
                "requests": int(asked),
                "searches": int(searched),
                "allowance": int(allowance),
            }
            for uid, name, email, allowance, spent_u, asked, searched in top_users
        ],
    }


@router.get("/storage")
async def storage(admin: AdminUser, db: DbSession):
    """Per-user disk use, walked on request."""
    root = file_service.storage_root()
    per_user: dict[str, tuple[int, int]] = {}
    for directory in root.iterdir():
        if not directory.is_dir():
            continue
        size = files = 0
        for path in directory.rglob("*"):
            if path.is_file():
                files += 1
                size += path.stat().st_size
        per_user[directory.name] = (size, files)
    names = {
        row.id: row
        for row in (
            await db.exec(select(User).where(col(User.id).in_(list(per_user) or ["-"])))
        ).all()
    }
    disk = shutil.disk_usage(root)
    orphans = await storage_service.reclaim(db, dry_run=True)
    return {
        "path": str(root),
        "usedBytes": sum(size for size, _ in per_user.values()),
        "files": sum(files for _, files in per_user.values()),
        "diskTotalBytes": disk.total,
        "diskFreeBytes": disk.free,
        "reclaimAt": settings.storage_reclaim_at,
        "orphanBytes": orphans.orphan_bytes,
        "orphanFiles": orphans.orphan_files,
        "byUser": sorted(
            (
                {
                    "id": user_id,
                    "name": names[user_id].name if user_id in names else "(삭제된 계정)",
                    "email": names[user_id].email if user_id in names else "",
                    "bytes": size,
                    "files": files,
                }
                for user_id, (size, files) in per_user.items()
            ),
            key=lambda row: -row["bytes"],
        ),
    }


@router.post("/storage/reclaim")
async def reclaim_storage(admin: AdminUser, db: DbSession, request: Request):
    """Deleted accounts' files removed now, regardless of fill mark."""
    result = await storage_service.reclaim(db, threshold=1e-9)
    db.add(
        AuditEvent(
            actor_id=admin.id,
            action="storage.reclaim.manual",
            target="파일 저장소",
            detail=f"{result.freed_files}개, {result.freed_bytes:,} B",
            ip=client_ip(request),
            user_agent=request.headers.get("User-Agent", "")[:400],
        )
    )
    await db.commit()
    return {
        "freedBytes": result.freed_bytes,
        "freedFiles": result.freed_files,
        "fillBefore": result.fill_before,
        "fillAfter": result.fill_after,
    }


async def _api_key_spend(db: DbSession, user: User) -> list[dict]:
    """Spend per issued key; empty if proxy unreachable."""
    rows = (
        await db.exec(
            select(ApiKey)
            .where(ApiKey.user_id == user.id, col(ApiKey.revoked_at).is_(None))
            .order_by(col(ApiKey.created_at))
        )
    ).all()
    if not rows:
        return []

    spends = await asyncio.gather(
        *(litellm_service.key_spend(settings_store.decrypt_secret(r.secret)) for r in rows),
        return_exceptions=True,
    )
    out = []
    for row, spend in zip(rows, spends, strict=True):
        if not isinstance(spend, dict):
            continue
        out.append(
            {
                "id": row.id,
                "name": row.name,
                "preview": row.preview,
                "spendUsd": round(spend["spend"], 4),
                "credits": int(spend["spend"] * settings.credits_per_usd),
                "budgetUsd": spend["maxBudget"],
            }
        )
    return out


@me_router.get("/usage")
async def my_usage(user: CurrentUser, db: DbSession, days: int = Query(30, ge=1, le=90)):
    """Caller's own spend from the shared event stream."""
    since = _since(days)
    events = _events(since, user_id=user.id)
    credits = func.coalesce(func.sum(events.c.credits), 0)
    requests = func.coalesce(func.sum(events.c.requests), 0)
    units = func.coalesce(func.sum(events.c.units), 0)
    searches = func.coalesce(func.sum(events.c.searches), 0)

    spent, request_count, search_count = (await db.exec(select(credits, requests, searches))).one()

    daily = (
        await db.exec(
            select(events.c.day, credits, requests, searches)
            .group_by(events.c.day)
            .order_by(events.c.day)
        )
    ).all()

    by_model = (
        await db.exec(
            select(events.c.model, credits, requests, units)
            .where(events.c.model.is_not(None))
            .group_by(events.c.model)
            .order_by(credits.desc(), requests.desc())
        )
    ).all()

    by_surface = (
        await db.exec(
            select(events.c.kind, credits, requests)
            .where(events.c.kind.is_not(None))
            .group_by(events.c.kind)
            .order_by(credits.desc())
        )
    ).all()

    other_credits, loose_credits, loose_requests = (
        await db.exec(
            select(
                func.coalesce(
                    func.sum(case((events.c.model.is_(None), events.c.credits), else_=0)), 0
                ),
                func.coalesce(
                    func.sum(case((events.c.kind.is_(None), events.c.credits), else_=0)), 0
                ),
                func.coalesce(
                    func.sum(case((events.c.kind.is_(None), events.c.requests), else_=0)), 0
                ),
            )
        )
    ).one()

    # cycle figure independent of window
    cycle_used = (
        await db.exec(
            select(-func.coalesce(func.sum(CreditLedger.delta), 0))
            .where(CreditLedger.user_id == user.id)
            .where(CreditLedger.delta < 0, _SPENT)
            .where(CreditLedger.created_at >= _cycle_start())
        )
    ).one()
    # scalar or one-element row, by driver
    cycle_used = int(cycle_used if not hasattr(cycle_used, "__len__") else cycle_used[0])

    surfaces = [{"kind": _kind(k), "credits": int(c), "requests": int(n)} for k, c, n in by_surface]
    if loose_credits or loose_requests:
        surfaces.append(
            {"kind": "other", "credits": int(loose_credits), "requests": int(loose_requests)}
        )

    return {
        "days": days,
        "since": since,
        # proxy-side key spend: shown beside, never added to ledger
        "apiKeys": await _api_key_spend(db, user),
        "totals": {
            "credits": int(spent),
            "requests": int(request_count),
            "searches": int(search_count),
            "otherCredits": int(other_credits),
        },
        "cycle": {
            "allowance": int(user.monthly_credits or 0),
            "used": int(cycle_used),
            "remaining": max(0, int(user.monthly_credits or 0) - int(cycle_used)),
        },
        "daily": _every_day(since, days, daily),
        "byModel": [
            {
                "model": m,
                "credits": int(c),
                "requests": int(n),
                "units": int(x),
                "unit": _unit_of(m),
            }
            for m, c, n, x in by_model
        ],
        "bySurface": surfaces,
    }


AuditSort = Literal["at", "action", "target", "ip"]


async def _audit_conditions(
    db: DbSession,
    *,
    severity: str | None,
    action: str | None,
    account: str | None,
    q: str | None,
    q_actions: str | None,
    since: datetime | None,
    until: datetime | None,
    category: str | None = None,
) -> list:
    """The filters the audit screen sends, as SQL conditions (list and export share them)."""
    conds = []
    if category in ("system", "user"):
        is_system = or_(
            *(col(AuditEvent.action).startswith(p) for p in audit_service.SYSTEM_PREFIXES),
            and_(
                AuditEvent.action == "login",
                func.coalesce(AuditEvent.detail, "").in_(audit_service.SYSTEM_LOGIN_DETAILS),
            ),
        )
        conds.append(is_system if category == "system" else not_(is_system))
    if severity:
        conds.append(AuditEvent.severity == severity)
    if action:
        picks = []
        for code in (c.strip() for c in action.split(",")):
            if code.endswith(".*"):
                picks.append(col(AuditEvent.action).startswith(code[:-1]))
            elif code:
                picks.append(AuditEvent.action == code)
        if picks:
            conds.append(or_(*picks))
    if account and account.strip():
        needle = account.strip()
        ids = await _actor_ids(db, needle)
        conds.append(
            or_(
                col(AuditEvent.target).ilike(f"%{_like(needle)}%", escape="\\"),
                col(AuditEvent.actor_id).in_(ids) if ids else false(),
            )
        )
    if q and q.strip():
        needle = q.strip()
        pattern = f"%{_like(needle)}%"
        ids = await _actor_ids(db, needle)
        coded = [c.strip() for c in (q_actions or "").split(",") if c.strip()]
        conds.append(
            or_(
                col(AuditEvent.action).ilike(pattern, escape="\\"),
                col(AuditEvent.target).ilike(pattern, escape="\\"),
                col(AuditEvent.detail).ilike(pattern, escape="\\"),
                col(AuditEvent.ip).ilike(pattern, escape="\\"),
                col(AuditEvent.actor_id).in_(ids) if ids else false(),
                col(AuditEvent.action).in_(coded) if coded else false(),
            )
        )
    if since:
        conds.append(col(AuditEvent.at) >= since)
    if until:
        conds.append(col(AuditEvent.at) < until)
    return conds


def _audit_order(sort: AuditSort, order: Literal["asc", "desc"]) -> list:
    """The column, then time and id, so a page never shifts; empty values last."""
    desc = order == "desc"
    column = {
        "at": col(AuditEvent.at),
        "action": col(AuditEvent.action),
        "target": col(AuditEvent.target),
        "ip": col(AuditEvent.ip),
    }[sort]
    if sort == "at":
        if desc:
            return [column.desc(), col(AuditEvent.id).desc()]
        return [column.asc(), col(AuditEvent.id).asc()]
    empty = case((column.is_(None), 1), (column == "", 1), else_=0)
    return [
        empty,
        column.desc() if desc else column.asc(),
        col(AuditEvent.at).desc(),
        col(AuditEvent.id).desc(),
    ]


@router.get("/audit")
async def audit_log(
    admin: AdminUser,
    db: DbSession,
    page: int = Query(1, ge=1),
    size: int = Query(50, ge=1, le=200),
    severity: str | None = None,
    action: str | None = Query(None, max_length=2000),
    account: str | None = Query(None, max_length=200),
    q: str | None = Query(None, max_length=200),
    q_actions: str | None = Query(None, alias="qActions", max_length=2000),
    since: datetime | None = None,
    until: datetime | None = None,
    category: Literal["system", "user"] | None = None,
    sort: AuditSort = "at",
    order: Literal["asc", "desc"] = "desc",
):
    """Audit events, newest first unless sorted, paged.

    `action` is a comma list (`x.*` takes a prefix); `until` is exclusive."""
    conds = await _audit_conditions(
        db,
        severity=severity,
        action=action,
        account=account,
        q=q,
        q_actions=q_actions,
        since=since,
        until=until,
        category=category,
    )
    total = (await db.exec(select(func.count()).select_from(AuditEvent).where(*conds))).one()
    rows = (
        await db.exec(
            select(AuditEvent)
            .where(*conds)
            .order_by(*_audit_order(sort, order))
            .offset((page - 1) * size)
            .limit(size)
        )
    ).all()

    actor_ids = {r.actor_id for r in rows if r.actor_id}
    actors: dict[str, str] = {}
    if actor_ids:
        actors = {
            u.id: u.email
            for u in (await db.exec(select(User).where(col(User.id).in_(actor_ids)))).all()
        }

    return {
        "items": [
            {
                "id": r.id,
                "at": r.at,
                "actor": actors.get(r.actor_id or "", r.actor_id or "시스템"),
                "action": r.action,
                "target": r.target,
                "detail": r.detail,
                "metadata": r.event_metadata,
                "ip": r.ip,
                # empty unless GeoLite2 configured
                "region": geoip.lookup(r.ip),
                "userAgent": r.user_agent,
                "severity": r.severity,
                "category": audit_service.category_of(r.action, r.detail or ""),
                "routine": audit_service.is_routine(r.action),
            }
            for r in rows
        ],
        "total": int(total),
        "page": page,
        "size": size,
    }


@router.get("/audit/export.csv")
async def export_audit_log(
    admin: AdminUser,
    db: DbSession,
    request: Request,
    severity: str | None = None,
    action: str | None = Query(None, max_length=2000),
    account: str | None = Query(None, max_length=200),
    q: str | None = Query(None, max_length=200),
    q_actions: str | None = Query(None, alias="qActions", max_length=2000),
    since: datetime | None = None,
    until: datetime | None = None,
    category: Literal["system", "user"] | None = None,
    sort: AuditSort = "at",
    order: Literal["asc", "desc"] = "desc",
):
    """The filtered trail as CSV, in the screen's order (at most `csv_export.MAX_ROWS` rows).

    The export itself is recorded, with the filters it used."""
    conds = await _audit_conditions(
        db,
        severity=severity,
        action=action,
        account=account,
        q=q,
        q_actions=q_actions,
        since=since,
        until=until,
        category=category,
    )
    rows = (
        await db.exec(
            select(AuditEvent)
            .where(*conds)
            .order_by(*_audit_order(sort, order))
            .limit(csv_export.MAX_ROWS)
        )
    ).all()
    actor_ids = {r.actor_id for r in rows if r.actor_id}
    actors: dict[str, str] = {}
    if actor_ids:
        actors = {
            u.id: u.email
            for u in (await db.exec(select(User).where(col(User.id).in_(actor_ids)))).all()
        }
    filters = {
        key: value
        for key, value in {
            "severity": severity,
            "action": action,
            "account": account,
            "category": category,
            "q": q,
            "since": since.isoformat() if since else None,
            "until": until.isoformat() if until else None,
            "sort": sort,
            "order": order,
        }.items()
        if value
    }
    db.add(
        AuditEvent(
            actor_id=admin.id,
            action="audit.export",
            target="감사 로그",
            detail=f"{len(rows)} rows",
            event_metadata={"rows": len(rows), "filters": filters},
            ip=client_ip(request),
            user_agent=request.headers.get("User-Agent", "")[:400],
        )
    )
    await db.commit()
    return csv_export.response(
        f"kloudchat-audit-{csv_export.stamp()}.csv",
        ["at", "actor", "action", "target", "detail", "severity", "ip", "region", "user_agent"],
        (
            [
                r.at,
                actors.get(r.actor_id or "", r.actor_id or "system"),
                r.action,
                r.target,
                r.detail,
                r.severity,
                r.ip,
                geoip.lookup(r.ip),
                r.user_agent,
            ]
            for r in rows
        ),
    )


def _like(text: str) -> str:
    """LIKE wildcards escaped."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def _actor_ids(db: DbSession, needle: str) -> list[str]:
    """Account ids whose address or name contains `needle`."""
    pattern = f"%{_like(needle)}%"
    found = await db.exec(
        select(User.id).where(
            or_(
                col(User.email).ilike(pattern, escape="\\"),
                col(User.name).ilike(pattern, escape="\\"),
            )
        )
    )
    return list(found.all())


@router.get("/governance")
async def get_governance(admin: AdminUser, db: DbSession):
    policy = await db.get(Governance, "default")
    policy = policy or Governance()
    catalogue = await model_service.list_models()
    # admin's priority order; models not self-hosted dropped
    strict_ids = {
        model["id"]
        for model in model_service.strict_choices(catalogue["models"])
        if "chat" in model.get("kinds", [])
    }
    ordered_safe_ids = [
        model_id
        for model_id in dict.fromkeys(policy.privacy_safe_model_ids or [])
        if model_id in strict_ids
    ]
    return {
        "piiMasking": policy.pii_masking,
        "externalDataGuard": policy.external_data_guard,
        "allowUserRawExternal": policy.allow_user_raw_external,
        "privacySafeModelIds": ordered_safe_ids,
        "adaptiveRoutingEnabled": policy.adaptive_routing_enabled,
        "adaptiveClassifierModelId": policy.adaptive_classifier_model_id,
        "adaptiveEconomyModelIds": list(policy.adaptive_economy_model_ids or []),
        "adaptiveQualityEnabled": policy.adaptive_quality_enabled,
        "internalDataStrictLocal": policy.internal_data_strict_local,
        "strictLocalWebSearch": policy.strict_local_web_search or "ask",
        "superAgentRules": super_agent.normalise_rules(policy.super_agent_rules),
        "superAgentDefaultRules": super_agent.DEFAULT_RULES,
        "adaptiveQualityModelIds": list(policy.adaptive_quality_model_ids or []),
        "intentFilter": policy.intent_filter,
        "blockedCategories": list(policy.blocked_categories or []),
        "retentionDays": policy.retention_days,
        "idleTimeoutMinutes": policy.idle_timeout_minutes,
        "publishedConcurrencyMax": policy.published_concurrency_max,
    }


async def _validated_super_rules(raw: dict | None) -> dict:
    """Super Agent table as stored (changes from the built-in one only); a model the
    catalogue does not serve for chat, or a non-strict-local strict pick, is refused."""
    raw = raw or {}
    unknown = [name for name in raw if name not in super_agent.CLASSES]
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="super_agent_class_unknown",
        )
    for rule in raw.values():
        if any(rule.get(key) not in (None, *super_agent.EFFORTS)
               for key in ("effort", "strictEffort")):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="super_agent_effort_invalid",
            )
    merged = super_agent.normalise_rules(raw)
    catalogue = {m["id"]: m for m in (await model_service.list_models())["models"]}
    changed = super_agent.stored_rules(raw)
    for name, rule in changed.items():
        kind = ("report" if name in ("document", super_agent.COMPLEX_CLASS,
                                     *super_agent.STAGE_ROWS.values()) else "chat")
        # an override row's empty column keeps the class's own row: nothing to check
        rule = {key: value for key, value in rule.items()
                if value or key in ("effort", "strictEffort")
                or name not in super_agent.OVERRIDE_ROWS}
        model = catalogue.get(merged[name]["model"]) if "model" in rule else None
        if "model" in rule and (model is None or kind not in model.get("kinds", [])):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="super_agent_model_invalid",
            )
        # a twinned `local/` model is strict-local on a strict turn (`local_only_view`)
        strict = catalogue.get(merged[name]["strictModel"]) if "strictModel" in rule else None
        strict = model_service.local_only_view(strict) if strict else None
        if "strictModel" in rule and (
            not super_agent.strict_model(strict) or kind not in (strict or {}).get("kinds", [])
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="super_agent_strict_model_must_be_strict_local",
            )
    return changed


@router.put("/governance")
async def put_governance(payload: GovernanceIn, request: Request, admin: AdminUser, db: DbSession):
    """Policy write; retention applied retroactively."""
    policy = await db.get(Governance, "default") or Governance(id="default")
    patch = payload.model_dump(exclude_unset=True)
    if "privacy_safe_model_ids" in patch:
        catalogue = await model_service.list_models()
        strict_ids = {
            model["id"]
            for model in model_service.strict_choices(catalogue["models"])
            if "chat" in model.get("kinds", [])
        }
        # the list is a priority order: kept as sent, duplicates dropped
        requested = list(dict.fromkeys(patch["privacy_safe_model_ids"] or []))
        invalid = [model_id for model_id in requested if model_id not in strict_ids]
        if invalid:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="privacy_safe_models_must_be_strict_local",
            )
        patch["privacy_safe_model_ids"] = requested
    if {
        "adaptive_routing_enabled",
        "adaptive_classifier_model_id",
        "adaptive_economy_model_ids",
        "adaptive_quality_enabled",
        "adaptive_quality_model_ids",
    } & patch.keys():
        catalogue = await model_service.list_models_for_egress()
        models = catalogue["models"]
        by_id = {model["id"]: model for model in models}

        if patch.get("adaptive_classifier_model_id") == "":
            patch["adaptive_classifier_model_id"] = None
        if "adaptive_economy_model_ids" in patch:
            economy_ids = list(patch["adaptive_economy_model_ids"] or [])
            patch["adaptive_economy_model_ids"] = economy_ids
        if "adaptive_quality_model_ids" in patch:
            patch["adaptive_quality_model_ids"] = list(patch["adaptive_quality_model_ids"] or [])

        enabled = patch.get("adaptive_routing_enabled", policy.adaptive_routing_enabled)
        classifier_id = patch.get(
            "adaptive_classifier_model_id", policy.adaptive_classifier_model_id
        )
        economy_ids = list(
            patch.get("adaptive_economy_model_ids", policy.adaptive_economy_model_ids) or []
        )
        quality_ids = list(
            patch.get("adaptive_quality_model_ids", policy.adaptive_quality_model_ids) or []
        )
        quality_on = bool(patch.get("adaptive_quality_enabled", policy.adaptive_quality_enabled))
        if enabled and not classifier_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="adaptive_classifier_required",
            )
        if enabled and not economy_ids:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="adaptive_economy_models_required",
            )
        if enabled and len(economy_ids) > 3:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="adaptive_economy_models_max_three",
            )
        if enabled and len(economy_ids) != len(set(economy_ids)):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="adaptive_economy_models_must_be_distinct",
            )
        if enabled and not adaptive_routing.classifier_is_usable(
            by_id.get(classifier_id or ""), allowed_model_ids=set()
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="adaptive_classifier_must_be_zero_cost_strict_local",
            )
        if enabled and any(
            not adaptive_routing.economy_is_baseline_usable(
                by_id.get(model_id), allowed_model_ids=set()
            )
            for model_id in economy_ids
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="adaptive_economy_models_invalid",
            )
        if quality_on and not classifier_id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="adaptive_classifier_required",
            )
        if quality_on and not quality_ids:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="adaptive_quality_models_required",
            )
        if quality_on and not adaptive_routing.classifier_is_usable(
            by_id.get(classifier_id or ""), allowed_model_ids=set()
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="adaptive_classifier_must_be_zero_cost_strict_local",
            )
        if len(quality_ids) > 3:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="adaptive_quality_models_max_three",
            )
        if len(quality_ids) != len(set(quality_ids)):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="adaptive_quality_models_must_be_distinct",
            )
        if any(model_id not in by_id for model_id in quality_ids):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="adaptive_quality_models_invalid",
            )
    if "published_concurrency_max" in patch and patch["published_concurrency_max"] is None:
        del patch["published_concurrency_max"]
    if "strict_local_web_search" in patch and patch["strict_local_web_search"] is None:
        # null is no setting: unchanged
        del patch["strict_local_web_search"]
    if "super_agent_rules" in patch:
        patch["super_agent_rules"] = await _validated_super_rules(patch["super_agent_rules"])
    if patch.get("pii_masking", policy.pii_masking):
        # masking: no raw-delivery exception, persisted so unmasking can't revive it
        patch["allow_user_raw_external"] = False
    before = {field: getattr(policy, field, None) for field in patch}
    for field, value in patch.items():
        setattr(policy, field, value)
    changes = audit_service.diff(before, patch)

    invalidated_raw_preferences = 0
    if ("pii_masking" in patch or "allow_user_raw_external" in patch) and (
        policy.pii_masking or not policy.allow_user_raw_external
    ):
        preference_users = (
            await db.exec(
                select(User).where(
                    User.preferences["privacy_default_action"].astext == "send_raw_external"
                )
            )
        ).all()
        for preference_user in preference_users:
            preference_user.preferences = {
                **(preference_user.preferences or {}),
                "privacy_default_action": "ask",
            }
            db.add(preference_user)
        invalidated_raw_preferences = len(preference_users)
    policy.updated_at = utcnow()
    policy.updated_by = admin.id
    db.add(policy)
    # no-op save is not an event
    if changes or invalidated_raw_preferences:
        db.add(
            AuditEvent(
                actor_id=admin.id,
                action="governance.update",
                target="정책",
                detail=", ".join(changes),
                event_metadata={
                    "changes": changes,
                    "rawPreferencesInvalidated": invalidated_raw_preferences,
                    "policyVersion": governance.POLICY_VERSION,
                },
                ip=client_ip(request),
                user_agent=request.headers.get("User-Agent", "")[:400],
            )
        )
    await db.commit()
    governance.invalidate()

    cleared = await governance.sweep_expired(db)
    await db.commit()
    return {
        "ok": True,
        "clearedMessages": cleared,
        "invalidatedPrivacyPreferences": invalidated_raw_preferences,
    }
