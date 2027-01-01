"""「Google로 계속하기」: there and back, signed in or at the sign-in screen with a reason."""

from __future__ import annotations

import secrets
from urllib.parse import quote

from fastapi import APIRouter, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.core.deps import DbSession
from app.models.user import User, UserRole, UserStatus, utcnow
from app.routers.auth import (
    GOOGLE_LINK_COOKIE,
    _activate,
    _audit,
    _check_ip,
    _issue_session,
    set_google_cookie,
)
from app.services import google_signin, settings_store, starter
from app.services.google_signin import GoogleError, GoogleIdentity

router = APIRouter(prefix="/auth/google", tags=["auth"])

_STATE_COOKIE = "kchat_google"


def _local_path(value: str) -> str:
    """A path of this site, or home."""
    if not value.startswith("/") or value.startswith("//") or "\\" in value or "#" in value:
        return "/"
    return value[:500]


def _back(base_url: str, path: str, outcome: str) -> RedirectResponse:
    joint = "&" if "?" in path else "?"
    return RedirectResponse(
        f"{base_url}{path}{joint}google={quote(outcome)}", status.HTTP_303_SEE_OTHER
    )


@router.get("/start")
async def start(request: Request, next: str = "/"):
    cfg = await google_signin.config()
    if not cfg.enabled:
        return _back(cfg.base_url, "/", "off")
    url, kept = google_signin.begin(cfg, (await settings_store.signup_policy()).domains)
    response = RedirectResponse(url, status.HTTP_303_SEE_OTHER)
    set_google_cookie(
        response, _STATE_COOKIE, google_signin.seal("google_state", {**kept,
                                                                     "next": _local_path(next)})
    )
    return response


@router.get("/callback")
async def callback(
    request: Request, db: DbSession, state: str = "", code: str = "", error: str = ""
):
    cfg = await google_signin.config()
    kept = google_signin.unseal("google_state", request.cookies.get(_STATE_COOKIE))
    path = kept["next"] if kept else "/"
    try:
        _check_ip(request, "login_failed", count=False)
        if not cfg.enabled:
            raise GoogleError("off")
        if kept is None or not secrets.compare_digest(kept["state"], state):
            raise GoogleError("expired")
        if error or not code:
            raise GoogleError("cancelled" if error == "access_denied" else "failed")
        who = await google_signin.finish(cfg, code, kept)
        user = await _account(db, request, who)
        response = _back(cfg.base_url, path, "ok")
        user.last_active_at = utcnow()
        db.add(user)
        await _audit(db, request, "login", user.id, target=user.email, detail="google")
        await _issue_session(db, response, user, request=request)
    except GoogleError as exc:
        await db.rollback()
        if exc.code == "suspended":
            await _audit(db, request, "login", None, target=who.email, detail="suspended",
                         severity="warn")
            await db.commit()
        response = _back(cfg.base_url, path, exc.code)
        if exc.code == "link":
            # proven at Google; the account's own password proves the other half (`auth.login`)
            set_google_cookie(response, GOOGLE_LINK_COOKIE, google_signin.seal(
                "google_link", {"sub": who.sub, "email": who.email}))
    set_google_cookie(response, _STATE_COOKIE, "")
    return response


async def _account(db: DbSession, request: Request, who: GoogleIdentity) -> User:
    """The linked account, or a new one where sign-up allows it."""
    user = (await db.exec(select(User).where(User.google_sub == who.sub))).first()
    if user is None:
        user = (await db.exec(select(User).where(User.email == who.email))).first()
        if user is not None:
            if user.google_sub:
                raise GoogleError("other_account")
            if user.status is UserStatus.suspended:
                raise GoogleError("suspended")
            if not user.must_change_password:
                # whoever signed up under this address may not be its owner
                raise GoogleError("link")
            user.google_sub = who.sub
            await _audit(db, request, "google.link", user.id, target=user.email)
    if user is not None:
        if user.status is UserStatus.suspended:
            raise GoogleError("suspended")
        if user.must_change_password:
            # only an administrator knows that password: it goes, and Google stands in
            user.password_hash, user.must_change_password = "", False
        if user.status is UserStatus.active:
            await starter.sync_catalog(db, user)
        return user

    policy = await settings_store.signup_policy()
    if policy.mode == "closed":
        raise GoogleError("closed")
    if not policy.domains or not policy.allows(who.email):
        raise GoogleError("domain")
    user = User(
        email=who.email, name=who.name, password_hash="", google_sub=who.sub,
        role=UserRole.user, status=UserStatus.pending, email_verified_at=utcnow(),
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError as exc:
        raise GoogleError("failed") from exc
    if policy.mode == "open":
        await _activate(db, user)
    await _audit(db, request, "signup", user.id, target=who.email,
                 detail=f"status={user.status} google")
    return user


__all__ = ["router"]
