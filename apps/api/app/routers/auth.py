"""Auth routes; rotating refresh cookie, revoked-token reuse outside grace burns the family."""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from collections import deque
from datetime import UTC, datetime, timedelta
from functools import lru_cache

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, Response, status
from sqlalchemy import and_, or_, text
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import settings
from app.core.deps import CurrentIdentity, CurrentUser, DbSession, client_ip, user_count
from app.core.security import (
    create_access_token,
    hash_password,
    hash_refresh_token,
    needs_rehash,
    new_family_id,
    new_refresh_token,
    refresh_expiry,
    verify_password,
)
from app.models.user import (
    AuditEvent,
    EmailVerification,
    RefreshToken,
    RevokeReason,
    User,
    UserRole,
    UserStatus,
    utcnow,
)
from app.models.user import (
    PasswordReset as PasswordResetRow,
)
from app.schemas.auth import (
    PASSWORD_MIN_LENGTH,
    AccessEventOut,
    AccessEventPage,
    ActiveSessionOut,
    ActiveSessionPage,
    AgreementsIn,
    AgreementsOut,
    EmailVerify,
    EmailVerifyResponse,
    LoginRequest,
    PasswordChange,
    PasswordForgot,
    PasswordReset,
    ProfilePatch,
    SessionOut,
    SessionRevokeResult,
    SignupRequest,
    SignupResponse,
    UserOut,
)
from app.services import announcements as announcement_service
from app.services import (
    connector_defaults,
    geoip,
    google_signin,
    mailed_links,
    settings_store,
    starter,
)
from app.services import governance as governance_service
from app.services import legal as legal_service
from app.services import mail as mail_service
from app.services import transcribe as transcribe_service
from app.services.credits import grant_initial_allowance
from app.services.litellm import provision_user

router = APIRouter(prefix="/auth", tags=["auth"])

log = logging.getLogger(__name__)

#: requests one address may make per window; wide enough for an office behind one NAT
_IP_WINDOW_SEC = 600
_IP_LIMITS = {"login_failed": 100, "signup": 100, "forgot": 20}
_ip_hits: dict[tuple[str, str], deque[float]] = {}
#: seconds between reset mails to one account
_RESET_COOLDOWN_SEC = 60


def _check_ip(request: Request, kind: str, *, count: bool = True) -> None:
    """429 past the address's limit; per process, on top of the per-account lockout."""
    now = time.monotonic()
    if len(_ip_hits) > 10_000:
        for key in [k for k, v in _ip_hits.items() if not v or v[-1] < now - _IP_WINDOW_SEC]:
            del _ip_hits[key]
    hits = _ip_hits.setdefault((kind, client_ip(request)), deque())
    while hits and hits[0] < now - _IP_WINDOW_SEC:
        hits.popleft()
    if len(hits) >= _IP_LIMITS[kind]:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="too_many_requests",
            headers={"Retry-After": str(max(1, int(hits[0] + _IP_WINDOW_SEC - now)))},
        )
    if count:
        hits.append(now)


@lru_cache(maxsize=1)
def _no_user_hash() -> str:
    return hash_password("no-such-user-placeholder")


def _set_refresh_cookie(response: Response, raw: str) -> None:
    response.set_cookie(
        settings.refresh_cookie_name,
        raw,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        domain=settings.cookie_domain,
        max_age=settings.refresh_token_ttl_days * 24 * 3600,
        path=f"{settings.api_prefix}/auth",
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        settings.refresh_cookie_name,
        domain=settings.cookie_domain,
        path=f"{settings.api_prefix}/auth",
    )


#: what Google proved, waiting for the password of the account under the same address
GOOGLE_LINK_COOKIE = "kchat_google_link"


def set_google_cookie(response: Response, name: str, value: str) -> None:
    """Empty value: removed. `lax`: the way back from Google is a cross-site page load."""
    response.set_cookie(
        name, value, httponly=True, secure=settings.cookie_secure, samesite="lax",
        domain=settings.cookie_domain, path=f"{settings.api_prefix}/auth",
        max_age=int(google_signin.TICKET_TTL.total_seconds()) if value else 0,
    )


async def _link_google(db: AsyncSession, request: Request, response: Response, user: User) -> None:
    """Joins the Google account just proven, once the password is proven too. Caller commits."""
    held = request.cookies.get(GOOGLE_LINK_COOKIE)
    if not held:
        return
    set_google_cookie(response, GOOGLE_LINK_COOKIE, "")
    proven = google_signin.unseal("google_link", held)
    if proven is None or proven["email"] != user.email or user.google_sub:
        return
    if (await db.exec(select(User.id).where(User.google_sub == proven["sub"]))).first():
        return
    user.google_sub = proven["sub"]
    db.add(user)
    await _audit(db, request, "google.link", user.id, target=user.email)


async def _issue_session(
    db: AsyncSession,
    response: Response,
    user: User,
    family_id: str | None = None,
    request: Request | None = None,
) -> SessionOut:
    raw, digest = new_refresh_token()
    # ip/user_agent on every family token
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=digest,
            family_id=family_id or new_family_id(),
            expires_at=refresh_expiry(),
            ip=client_ip(request) if request else "",
            user_agent=(request.headers.get("User-Agent", "")[:400] if request else ""),
            last_used_at=utcnow(),
        )
    )
    await db.commit()

    _set_refresh_cookie(response, raw)
    token, expires_in = create_access_token(user.id, user.role.value)
    return SessionOut(
        access_token=token, expires_in=expires_in, user=UserOut.of(user),
        agreements_due=await legal_service.due(db, user.agreements, joined=user.created_at),
    )


#: audit actions on the user's own access log
_ACCOUNT_ACTIONS = (
    "login",
    "logout",
    "signup",
    "signup.verified",
    "signup.verification_resent",
    "terms.agree",
    "google.link",
    "password.change",
    "password.reset",
    "password.reset_requested",
    "key.create",
    "key.revoke",
)


async def _audit(db: AsyncSession, request: Request, action: str, actor: str | None, **kw) -> None:
    db.add(
        AuditEvent(
            actor_id=actor,
            action=action,
            target=kw.get("target", ""),
            detail=kw.get("detail", ""),
            ip=client_ip(request),
            user_agent=request.headers.get("User-Agent", "")[:400],
            severity=kw.get("severity", "info"),
        )
    )


@router.post("/signup", response_model=SignupResponse, status_code=status.HTTP_201_CREATED)
async def signup(payload: SignupRequest, request: Request, response: Response, db: DbSession):
    _check_ip(request, "signup")
    email = payload.email.lower().strip()

    existing = (await db.exec(select(User).where(User.email == email))).first()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="email_unavailable")

    if db.bind is not None and db.bind.dialect.name == "postgresql":
        # advisory lock: concurrent first signups can't both become admin
        await db.exec(text("SELECT pg_advisory_xact_lock(7331)"))
    is_first = await user_count(db) == 0
    policy = await settings_store.signup_policy()
    if policy.mode == "closed" and not is_first:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="signup_closed")
    if not is_first and not policy.allows(email):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="signup_domain_not_allowed"
        )

    agreements = await legal_service.agreements(db, payload.agreed)
    if agreements is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="agreement_required")

    # first account: active admin; `open` activates unless verification on; else pending
    verify = policy.verification and not is_first
    if is_first:
        role, user_status = UserRole.admin, UserStatus.active
    elif policy.mode == "open" and not verify:
        role, user_status = UserRole.user, UserStatus.active
    else:
        role, user_status = UserRole.user, UserStatus.pending

    user = User(
        email=email,
        password_hash=await asyncio.to_thread(hash_password, payload.password),
        name=payload.name.strip(),
        role=role,
        status=user_status,
        email_verified_at=None if verify else utcnow(),
        agreements=agreements,
    )
    db.add(user)
    try:
        # unique index (not the SELECT) guards concurrent signup
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="email_unavailable"
        ) from None

    if user_status is UserStatus.active:
        grant_initial_allowance(db, user, await settings_store.default_monthly_credits())
        await provision_user(user)
        # shared catalogue: admin only
        if user.role is UserRole.admin:
            await starter.seed_catalog(db, user.id)
        if is_first:
            # the shipped 기본 제공 servers are the first administrator's shared ones
            await connector_defaults.seed_shipped(db, user)
        await connector_defaults.provide(db, user)
        db.add(user)

    await _audit(db, request, "signup", user.id, target=email, detail=f"status={user_status}")
    if verify:
        token = _issue_verification(db, user)
    await db.commit()
    await db.refresh(user)
    if verify:
        await _mail_verification(user, token)

    session = (
        await _issue_session(db, response, user, request=request)
        if user_status is UserStatus.active
        else None
    )
    return SignupResponse(user=UserOut.of(user), session=session)


VERIFY_TTL_MINUTES = 24 * 60


def _issue_verification(db: AsyncSession, user: User) -> str:
    """Ticket row added; token to mail returned. Caller commits."""
    token = secrets.token_urlsafe(32)
    db.add(
        EmailVerification(
            user_id=user.id,
            token_hash=mailed_links.digest(token),
            expires_at=utcnow() + timedelta(minutes=VERIFY_TTL_MINUTES),
        )
    )
    return token


async def _mail_verification(user: User, token: str) -> None:
    config = await settings_store.smtp_config()
    link = f"{config['baseUrl'].rstrip('/')}/verify?token={token}"
    subject, body = mail_service.verification_message(
        name=user.name or user.email, link=link, minutes=VERIFY_TTL_MINUTES
    )
    try:
        await mail_service.send(to=user.email, subject=subject, body=body)
    except mail_service.MailError as exc:
        log.warning("verification mail failed: %s", exc)


async def _activate(db: AsyncSession, user: User) -> None:
    """Activation: allowance, proxy user, starter designs."""
    user.status = UserStatus.active
    grant_initial_allowance(db, user, await settings_store.default_monthly_credits())
    await provision_user(user)
    await connector_defaults.provide(db, user)
    db.add(user)


@router.post("/verify-email", response_model=EmailVerifyResponse)
async def verify_email(payload: EmailVerify, request: Request, response: Response, db: DbSession):
    """Address confirmation; `open` mode then activates and signs in."""
    row = (
        await db.exec(
            select(EmailVerification).where(
                EmailVerification.token_hash == mailed_links.digest(payload.token)
            )
        )
    ).first()
    if row is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="invalid_verify_token")
    if row.used_at is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="verify_token_used")
    if row.expires_at < utcnow():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="verify_token_expired")
    user = await db.get(User, row.user_id)
    if user is None or user.status is UserStatus.suspended:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="invalid_verify_token")

    row.used_at = utcnow()
    db.add(row)
    user.email_verified_at = user.email_verified_at or utcnow()
    policy = await settings_store.signup_policy()
    if user.status is UserStatus.pending and policy.mode == "open":
        await _activate(db, user)
    db.add(user)
    await _audit(db, request, "signup.verified", user.id, target=user.email)
    await db.commit()
    await db.refresh(user)

    session = (
        await _issue_session(db, response, user, request=request)
        if user.status is UserStatus.active
        else None
    )
    return EmailVerifyResponse(status=user.status, session=session)


@router.post("/verify-email/resend", status_code=status.HTTP_204_NO_CONTENT)
async def resend_verification(user: CurrentIdentity, request: Request, db: DbSession):
    """Verification re-mail, max once a minute."""
    if user.email_verified_at is not None or user.status is not UserStatus.pending:
        return
    if not await settings_store.mail_enabled():
        raise HTTPException(status.HTTP_409_CONFLICT, detail="mail_not_configured")
    latest = (
        await db.exec(
            select(EmailVerification)
            .where(EmailVerification.user_id == user.id)
            .order_by(col(EmailVerification.created_at).desc())
        )
    ).first()
    if latest and (utcnow() - latest.created_at).total_seconds() < 60:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail="verify_resend_too_soon")
    token = _issue_verification(db, user)
    await _audit(db, request, "signup.verification_resent", user.id, target=user.email)
    await db.commit()
    await _mail_verification(user, token)


_RUN_ENDERS = ("password.reset", "user.password_reset", "password.change")


async def _locked_until(db: AsyncSession, email: str) -> datetime | None:
    """Lockout end or None: last N attempts all failed within one window.

    Sign-in, password reset or change ends the run; `locked` attempts never extend it.
    """
    limit = max(1, settings.login_max_failures)
    window = timedelta(minutes=settings.login_lockout_min)
    rows = (
        await db.exec(
            select(AuditEvent)
            .where(
                AuditEvent.target == email,
                or_(
                    and_(AuditEvent.action == "login", col(AuditEvent.detail).in_(("", "failed"))),
                    col(AuditEvent.action).in_(_RUN_ENDERS),
                ),
            )
            .order_by(col(AuditEvent.at).desc())
            .limit(limit)
        )
    ).all()
    if len(rows) < limit or any(row.action != "login" or row.detail != "failed" for row in rows):
        return None

    def _aware(at: datetime) -> datetime:
        return at if at.tzinfo else at.replace(tzinfo=UTC)

    newest, oldest = _aware(rows[0].at), _aware(rows[-1].at)
    if newest - oldest > window:
        return None
    until = newest + window
    return until if until > utcnow() else None


@router.post("/login", response_model=SessionOut)
async def login(payload: LoginRequest, request: Request, response: Response, db: DbSession):
    _check_ip(request, "login_failed", count=False)
    email = payload.email.lower().strip()

    # lockout before any password work
    if (until := await _locked_until(db, email)) is not None:
        await _audit(db, request, "login", None, target=email, detail="locked", severity="warn")
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="account_locked",
            headers={"Retry-After": str(max(1, int((until - utcnow()).total_seconds())))},
        )

    user = (await db.exec(select(User).where(User.email == email))).first()

    # hash even for missing user: no registration timing leak
    # threads: argon2 would hold every stream of this process
    # a Google-only account has no hash either
    stored = (user.password_hash if user else "") or await asyncio.to_thread(_no_user_hash)
    if not await asyncio.to_thread(verify_password, payload.password, stored) or user is None:
        _check_ip(request, "login_failed")
        await _audit(db, request, "login", None, target=email, detail="failed", severity="warn")
        await db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid_credentials")

    if user.status is UserStatus.suspended:
        await _audit(db, request, "login", user.id, target=email, detail="suspended",
                     severity="warn")
        await db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="account_suspended")

    if needs_rehash(user.password_hash):
        user.password_hash = await asyncio.to_thread(hash_password, payload.password)

    if user.status is UserStatus.active:
        await starter.sync_catalog(db, user)

    user.last_active_at = utcnow()
    db.add(user)
    await _audit(db, request, "login", user.id, target=email)
    await _link_google(db, request, response, user)
    await db.commit()

    # pending users get a session (waiting-screen polling)
    return await _issue_session(db, response, user, request=request)


@router.post(
    "/refresh",
    response_model=SessionOut,
    responses={204: {"description": "No refresh cookie: the browser is signed out."}},
)
async def refresh(request: Request, response: Response, db: DbSession):
    raw = request.cookies.get(settings.refresh_cookie_name)
    if not raw:
        # 204, not 401: avoids console errors on first visit
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    digest = hash_refresh_token(raw)
    row = (await db.exec(select(RefreshToken).where(RefreshToken.token_hash == digest))).first()
    if row is None:
        _clear_refresh_cookie(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid_refresh")

    user = await db.get(User, row.user_id)

    # before replay check: suspension not logged as theft
    if user is None or user.status is UserStatus.suspended:
        await _revoke_family(db, row.family_id, RevokeReason.suspended)
        await db.commit()
        _clear_refresh_cookie(response)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="account_suspended")

    if not row.is_usable():
        if (
            row.revoked_reason is RevokeReason.rotated
            and _within_grace(row)
            and await _family_alive(db, row.family_id)
        ):
            # concurrent two-tab refresh: loser gets own successor
            if user.status is UserStatus.active:
                await starter.sync_catalog(db, user)
            return await _issue_session(
                db, response, user, family_id=row.family_id, request=request
            )

        _clear_refresh_cookie(response)
        if row.revoked_reason is RevokeReason.rotated:
            # replay outside grace: burn the family
            await _revoke_family(db, row.family_id, RevokeReason.reuse)
            await _audit(
                db, request, "login", row.user_id, detail="refresh_reuse", severity="alert"
            )
            await db.commit()
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="refresh_reused")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="session_ended")

    if user.status is UserStatus.active:
        # also synced here: long-lived sessions never re-login
        await starter.sync_catalog(db, user)
    row.revoked_at = utcnow()
    row.revoked_reason = RevokeReason.rotated
    db.add(row)
    return await _issue_session(db, response, user, family_id=row.family_id, request=request)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, response: Response, db: DbSession):
    raw = request.cookies.get(settings.refresh_cookie_name)
    if raw:
        digest = hash_refresh_token(raw)
        row = (await db.exec(select(RefreshToken).where(RefreshToken.token_hash == digest))).first()
        if row:
            await _revoke_family(db, row.family_id, RevokeReason.logout)
            user = await db.get(User, row.user_id)
            await _audit(db, request, "logout", row.user_id, target=user.email if user else "")
            await db.commit()
    _clear_refresh_cookie(response)


@router.get("/me", response_model=UserOut)
async def me(user: CurrentIdentity):
    """Reachable while pending (waiting-screen poll)."""
    return UserOut.of(user)


@router.post("/me/agreements", response_model=AgreementsOut)
async def agree(payload: AgreementsIn, request: Request, user: CurrentIdentity, db: DbSession):
    """Agreement to the documents due; one replaced meanwhile stays due."""
    given = dict(user.agreements or {})
    taken = [
        row for row in await legal_service.due(db, given, joined=user.created_at)
        if payload.agreed.get(row["kind"]) == row["version"]
    ]
    if taken:
        at = utcnow().isoformat()
        user.agreements = given | {
            row["kind"]: {"version": row["version"], "at": at} for row in taken
        }
        db.add(user)
        # the account keeps its latest agreement only; the trail keeps each one
        await _audit(db, request, "terms.agree", user.id, target=user.email,
                     detail=", ".join(f"{row['kind']}={row['version']}" for row in taken))
        await db.commit()
        await db.refresh(user)
    return AgreementsOut(
        user=UserOut.of(user),
        agreements_due=await legal_service.due(db, user.agreements, joined=user.created_at),
    )


@router.patch("/me", response_model=UserOut)
async def update_me(payload: ProfilePatch, user: CurrentIdentity, db: DbSession):
    """Profile fields; email not editable."""
    patch = payload.model_dump(exclude_unset=True)
    # preferences merged
    if (prefs := patch.pop("preferences", None)) is not None:
        if prefs.get("privacy_default_action") == "send_raw_external":
            # future egress authority: policy read uncached
            try:
                policy = await governance_service.current_for_egress()
            except governance_service.GovernanceUnavailable:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="governance_unavailable",
                ) from None
            if policy.pii_masking or not policy.allow_user_raw_external:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="raw_external_not_allowed",
                )
        # two switches in quick succession: the second merges into what the first stored
        await db.refresh(user, attribute_names=["preferences"], with_for_update=True)
        stored = user.preferences or {}
        if "push_events" in prefs:
            prefs["push_events"] = {**(stored.get("push_events") or {}), **prefs["push_events"]}
        user.preferences = {**stored, **prefs}
    for field, value in patch.items():
        setattr(user, field, value)
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return UserOut.of(user)


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    payload: PasswordChange,
    request: Request,
    response: Response,
    user: CurrentIdentity,
    db: DbSession,
):
    """Current password required; other sessions ended."""
    if not await asyncio.to_thread(
        verify_password, payload.current_password, user.password_hash
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="wrong_current_password")
    if payload.new_password == payload.current_password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="same_password")

    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False
    user.sessions_ended_at = utcnow()
    db.add(user)

    tokens = (
        await db.exec(
            select(RefreshToken).where(
                RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None)
            )
        )
    ).all()
    now = utcnow()
    for token in tokens:
        token.revoked_at = now
        token.revoked_reason = RevokeReason.logout
        db.add(token)

    await _audit(db, request, "password.change", user.id, target=user.email)
    await db.commit()

    # this session kept with fresh refresh cookie
    await _issue_session(db, response, user, request=request)


@router.get("/me/access", response_model=AccessEventPage)
async def my_access_log(
    user: CurrentUser,
    db: DbSession,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
):
    """Own security events, newest first, failed logins included, paged."""
    conds = (AuditEvent.actor_id == user.id, col(AuditEvent.action).in_(_ACCOUNT_ACTIONS))
    total = (await db.exec(select(func.count()).select_from(AuditEvent).where(*conds))).one()
    rows = (
        await db.exec(
            select(AuditEvent)
            .where(*conds)
            .order_by(col(AuditEvent.at).desc(), col(AuditEvent.id).desc())
            .offset((page - 1) * size)
            .limit(size)
        )
    ).all()
    return AccessEventPage(
        items=[AccessEventOut.of(e) for e in rows], total=int(total), page=page, size=size
    )


def _current_digest(request: Request) -> str | None:
    """Caller's refresh-cookie digest or None."""
    raw = request.cookies.get(settings.refresh_cookie_name)
    return hash_refresh_token(raw) if raw else None


@router.get("/me/sessions", response_model=ActiveSessionPage)
async def my_sessions(
    user: CurrentUser,
    request: Request,
    db: DbSession,
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=100),
):
    """Live sign-ins per refresh family, paged; caller's own first on page 1."""
    now = utcnow()
    rows = (
        await db.exec(
            select(RefreshToken)
            .where(
                RefreshToken.user_id == user.id,
                col(RefreshToken.revoked_at).is_(None),
                col(RefreshToken.expires_at) > now,
            )
            .order_by(col(RefreshToken.created_at).desc())
        )
    ).all()

    # grace window: two live tokens per family possible
    current_digest = _current_digest(request)
    by_family: dict[str, list[RefreshToken]] = {}
    for row in rows:
        by_family.setdefault(row.family_id, []).append(row)

    def last_seen(tokens: list[RefreshToken]) -> datetime:
        newest = max(tokens, key=lambda t: t.created_at)
        return newest.last_used_at or newest.created_at

    def is_current(tokens: list[RefreshToken]) -> bool:
        return any(t.token_hash == current_digest for t in tokens)

    ordered = sorted(
        by_family.items(),
        key=lambda kv: (not is_current(kv[1]), -last_seen(kv[1]).timestamp(), kv[0]),
    )
    window = ordered[(page - 1) * size : page * size]

    out: list[ActiveSessionOut] = []
    for family_id, tokens in window:
        newest = max(tokens, key=lambda t: t.created_at)
        # family start from whole chain incl. revoked
        started = (
            await db.exec(
                select(RefreshToken.created_at)
                .where(RefreshToken.family_id == family_id)
                .order_by(col(RefreshToken.created_at).asc())
                .limit(1)
            )
        ).first() or newest.created_at
        described = next(
            (
                t
                for t in sorted(tokens, key=lambda t: t.created_at, reverse=True)
                if t.user_agent or t.ip
            ),
            newest,
        )
        out.append(
            ActiveSessionOut(
                family_id=family_id,
                started_at=started,
                last_seen_at=last_seen(tokens),
                expires_at=newest.expires_at,
                ip=described.ip,
                region=geoip.lookup(described.ip),
                user_agent=described.user_agent,
                current=is_current(tokens),
            )
        )

    others = sum(1 for _, tokens in ordered if not is_current(tokens))
    return ActiveSessionPage(items=out, total=len(ordered), others=others, page=page, size=size)


@router.delete("/me/sessions/{family_id}", response_model=SessionRevokeResult)
async def end_session(
    family_id: str, user: CurrentUser, request: Request, response: Response, db: DbSession
):
    """Own family revoke; others' → 404."""
    rows = (
        await db.exec(
            select(RefreshToken).where(
                RefreshToken.family_id == family_id, RefreshToken.user_id == user.id
            )
        )
    ).all()
    if not rows:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="no_such_session")

    await _revoke_family(db, family_id, RevokeReason.logout)
    await _audit(db, request, "session.revoke", user.id, target=family_id)
    await db.commit()
    if any(t.token_hash == _current_digest(request) for t in rows):
        _clear_refresh_cookie(response)
    return SessionRevokeResult(revoked=1)


@router.post("/me/sessions/revoke-others", response_model=SessionRevokeResult)
async def end_other_sessions(user: CurrentUser, request: Request, db: DbSession):
    """All families except the current one revoked."""
    now = utcnow()
    current_digest = _current_digest(request)
    keep = None
    if current_digest:
        row = (
            await db.exec(select(RefreshToken).where(RefreshToken.token_hash == current_digest))
        ).first()
        if row and row.user_id == user.id:
            keep = row.family_id

    live = (
        await db.exec(
            select(RefreshToken).where(
                RefreshToken.user_id == user.id,
                col(RefreshToken.revoked_at).is_(None),
                col(RefreshToken.expires_at) > now,
            )
        )
    ).all()
    families = {r.family_id for r in live} - ({keep} if keep else set())
    for family_id in families:
        await _revoke_family(db, family_id, RevokeReason.logout)
    if families:
        await _audit(db, request, "session.revoke", user.id, detail=f"others={len(families)}")
    await db.commit()
    return SessionRevokeResult(revoked=len(families))


@router.get("/config")
async def auth_config(db: DbSession):
    """Public instance capabilities for sign-in/signup screens."""
    # display hint only; authorizing endpoints read uncached
    policy = await governance_service.current()
    signup = await settings_store.signup_policy()
    return {
        "passwordResetEnabled": await settings_store.mail_enabled(),
        "dictationEnabled": await transcribe_service.available(),
        "signup": {
            "mode": signup.mode,
            "domains": signup.domains,
            "emailVerification": signup.verification,
            # closed still lets the first account in
            "available": signup.mode != "closed" or await user_count(db) == 0,
        },
        "googleSignIn": (await google_signin.config()).enabled,
        "brand": await settings_store.brand(),
        "contactEmail": await settings_store.contact_email(db),
        # published documents to link to; `agree` ones are ticked at sign-up
        "legal": await legal_service.summary(db),
        # shown above the sign-in form
        "announcements": await announcement_service.on_login(db),
        "enabledKinds": await settings_store.enabled_kinds(),
        "privacy": {
            "externalDataGuard": policy.external_data_guard,
            # internal material (an uploaded picture to edit, too) stays on strict-local models
            "internalDataStrictLocal": bool(getattr(policy, "internal_data_strict_local", False)),
            "allowUserRawExternal": (policy.allow_user_raw_external and not policy.pii_masking),
            # a project's setting may only be stricter (`search_consent.project_choices`)
            "strictLocalWebSearch": getattr(policy, "strict_local_web_search", None) or "ask",
        },
        "idleTimeoutMinutes": policy.idle_timeout_minutes,
        "password": {"minLength": PASSWORD_MIN_LENGTH},
        # the web refuses a larger file before sending it; nginx's body limit derives from it
        # audio/video goes up in pieces (`routers/media.py`) to its own, larger limit
        "upload": {"maxMb": settings.max_upload_mb,
                   "maxMediaMb": max(settings.max_video_upload_mb, settings.max_upload_mb),
                   "mediaReading": bool(settings.media_url.strip()),
                   "maxMediaMinutes": settings.video_max_minutes},
        "login": {
            "maxFailures": max(1, settings.login_max_failures),
            "lockoutMinutes": settings.login_lockout_min,
        },
        # every date the web prints, and every day it groups by, is in this zone
        "timeZone": settings.timezone,
    }


@router.post("/password/forgot", status_code=status.HTTP_204_NO_CONTENT)
async def forgot_password(
    payload: PasswordForgot, request: Request, db: DbSession, tasks: BackgroundTasks
):
    """Reset link mail; always 204, mailed after the answer (no account existence leak)."""
    _check_ip(request, "forgot")
    email = payload.email.strip().lower()
    user = (await db.exec(select(User).where(User.email == email))).first()

    if user is None or user.status is not UserStatus.active:
        log.info("password reset requested for unusable address")
        return

    if not await settings_store.mail_enabled():
        log.warning("password reset requested but mail is not configured")
        return

    recent = (
        await db.exec(
            select(PasswordResetRow.id).where(
                PasswordResetRow.user_id == user.id,
                col(PasswordResetRow.created_at)
                > utcnow() - timedelta(seconds=_RESET_COOLDOWN_SEC),
            )
        )
    ).first()
    if recent is not None:
        return

    link = await mailed_links.issue(
        db, user, ttl=timedelta(minutes=mailed_links.RESET_TTL_MINUTES), ip=client_ip(request)
    )
    await _audit(db, request, "password.reset_requested", user.id, target=user.email)
    await db.commit()

    subject, body = mail_service.reset_message(
        name=user.name or user.email, link=link, minutes=mailed_links.RESET_TTL_MINUTES
    )
    tasks.add_task(_mail_reset, user.email, subject, body)


async def _mail_reset(to: str, subject: str, body: str) -> None:
    try:
        await mail_service.send(to=to, subject=subject, body=body)
    except mail_service.MailError as exc:
        log.warning("password reset mail failed: %s", exc)


@router.post("/password/reset", status_code=status.HTTP_204_NO_CONTENT)
async def reset_password(
    payload: PasswordReset, request: Request, response: Response, db: DbSession
):
    """Password from mailed ticket; all sessions ended."""
    row = (
        await db.exec(
            select(PasswordResetRow).where(
                PasswordResetRow.token_hash == mailed_links.digest(payload.token)
            )
        )
    ).first()
    if row is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="invalid_reset_token")
    if row.used_at is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="reset_token_used")
    if row.expires_at <= utcnow():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="reset_token_expired")

    user = await db.get(User, row.user_id)
    if user is None or user.status is not UserStatus.active:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="invalid_reset_token")

    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False
    user.sessions_ended_at = utcnow()
    db.add(user)
    row.used_at = utcnow()
    db.add(row)

    # all outstanding tickets spent
    others = (
        await db.exec(
            select(PasswordResetRow).where(
                PasswordResetRow.user_id == user.id, PasswordResetRow.used_at.is_(None)
            )
        )
    ).all()
    for other in others:
        other.used_at = utcnow()
        db.add(other)

    tokens = (
        await db.exec(
            select(RefreshToken).where(
                RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None)
            )
        )
    ).all()
    now = utcnow()
    for token in tokens:
        token.revoked_at = now
        token.revoked_reason = RevokeReason.logout
        db.add(token)

    await _audit(db, request, "password.reset", user.id, target=user.email)
    await db.commit()

    # signed in: address ownership just proved
    await _issue_session(db, response, user, request=request)


def _within_grace(row: RefreshToken) -> bool:
    """Rotated within `refresh_grace_sec` (concurrent refresh)."""
    if row.revoked_at is None:
        return False
    return (utcnow() - row.revoked_at).total_seconds() <= settings.refresh_grace_sec


async def _family_alive(db: AsyncSession, family_id: str) -> bool:
    """A live token left in the family: a logout or password change ends the grace too."""
    return (
        await db.exec(
            select(RefreshToken.id).where(
                RefreshToken.family_id == family_id, col(RefreshToken.revoked_at).is_(None)
            ).limit(1)
        )
    ).first() is not None


async def _revoke_family(db: AsyncSession, family_id: str, reason: RevokeReason) -> None:
    rows = (
        await db.exec(
            select(RefreshToken).where(
                RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None)
            )
        )
    ).all()
    now = utcnow()
    for row in rows:
        row.revoked_at = now
        row.revoked_reason = reason
        db.add(row)
