"""Single-use links sent by mail: a new password, or an address confirmed."""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from sqlmodel.ext.asyncio.session import AsyncSession

from app.models.user import PasswordReset, User, utcnow
from app.services import settings_store

RESET_TTL_MINUTES = 30
INVITE_TTL_DAYS = 7


def digest(token: str) -> str:
    """The link carries 256 random bits, so a fast hash is enough."""
    return hashlib.sha256(token.encode()).hexdigest()


async def issue(db: AsyncSession, user: User, *, ttl: timedelta, ip: str) -> str:
    """The link to mail; the row holds only its hash. Caller commits."""
    token = secrets.token_urlsafe(32)
    db.add(PasswordReset(
        user_id=user.id, token_hash=digest(token), expires_at=utcnow() + ttl, requested_ip=ip,
    ))
    config = await settings_store.smtp_config()
    return f"{config['baseUrl'].rstrip('/')}/reset?token={token}"


__all__ = ["INVITE_TTL_DAYS", "RESET_TTL_MINUTES", "digest", "issue"]
