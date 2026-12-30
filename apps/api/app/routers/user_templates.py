"""What the agent form's 진행 과정 설정 offers."""

from __future__ import annotations

from fastapi import APIRouter

from app.core.deps import CurrentUser
from app.services import user_templates

router = APIRouter(tags=["user-templates"])


@router.get("/user-templates/catalogue")
async def template_catalogue(user: CurrentUser):
    return user_templates.catalogue()


__all__ = ["router"]
