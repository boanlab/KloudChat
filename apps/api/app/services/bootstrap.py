"""First-administrator creation on an empty instance."""

from __future__ import annotations

import logging

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlmodel import select

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.security import hash_password
from app.models.user import User, UserRole, UserStatus
from app.services import settings_store, starter
from app.services.credits import grant_initial_allowance
from app.services.litellm import provision_user

log = logging.getLogger(__name__)

#: same validator as LoginRequest.email
_EMAIL = TypeAdapter(EmailStr)


def usable_email(value: str) -> bool:
    """Whether POST /auth/login accepts this address."""
    try:
        _EMAIL.validate_python((value or "").strip())
    except ValidationError:
        return False
    return True


async def seed_admin() -> None:
    email = (settings.bootstrap_admin_email or "").lower().strip()
    password = settings.bootstrap_admin_password or ""
    if not email or not password:
        return

    async with SessionLocal() as db:
        if (await db.exec(select(User).limit(1))).first() is not None:
            return

        if not usable_email(email):
            # unloginnable admin would also block first-signup-admin path
            log.error(
                "BOOTSTRAP_ADMIN_EMAIL=%r is not an address this instance can sign in "
                "with, so no administrator was created. Correct it, or leave it blank "
                "and let the first account to sign up become the administrator.",
                email,
            )
            return

        user = User(
            email=email,
            password_hash=hash_password(password),
            name=settings.bootstrap_admin_name,
            role=UserRole.admin,
            status=UserStatus.active,
            # `.env` keeps it in plain text
            must_change_password=True,
        )
        db.add(user)
        await db.flush()

        grant_initial_allowance(db, user, await settings_store.default_monthly_credits())
        await provision_user(user)
        await starter.seed_catalog(db, user.id)
        db.add(user)
        await db.commit()

    log.info("bootstrap admin created: %s", email)
