"""Admin routes: signup approval, allowances, suspension, settings; LiteLLM user at approval."""

from __future__ import annotations

import logging
import secrets
from datetime import UTC, timedelta
from typing import Literal

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, status
from sqlalchemy import case, func, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import SQLModel, col, delete, select, update

from app.core.config import settings
from app.core.deps import AdminUser, DbSession, client_ip
from app.core.security import hash_password
from app.models.chat import ChatSession, Message
from app.models.user import (
    ApiKey,
    AuditEvent,
    RefreshToken,
    RevokeReason,
    User,
    UserRole,
    UserStatus,
    utcnow,
)
from app.models.workspace import (
    Artifact,
    ArtifactVersion,
    Connector,
    ConnectorCredential,
    ConnectorTool,
    DesignSystem,
    Project,
    Share,
    ShareView,
    StoredFile,
    Visibility,
)
from app.schemas.admin import (
    AdminKeysOut,
    AllowedModelsRequest,
    ApproveRequest,
    CreatedUser,
    CreateUserRequest,
    KloudChatKeyOut,
    ModelPicksReset,
    ReplaceKeyRequest,
    ResetPasswordRequest,
    SetCreditsRequest,
    SetRoleRequest,
    SmtpTestRequest,
    SystemSettingsIn,
    UpdateUserRequest,
    UserOverview,
    UserPage,
    UserSummary,
    UserTabCounts,
)
from app.schemas.auth import UserOut
from app.schemas.workspace import ApiKeyOut
from app.services import audit as audit_service
from app.services import (
    connector_defaults,
    csv_export,
    digest_jobs,
    google_signin,
    mailed_links,
    model_picks,
    ocr,
    settings_store,
    tools_gateway,
)
from app.services import files as file_service
from app.services import litellm as litellm_service
from app.services import mail as mail_service
from app.services import models as model_service
from app.services.credits import grant_initial_allowance, next_cycle_reset, set_allowance
from app.services.litellm import provision_user
from app.services.tools import catalog

log = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin"])

_TOOL_FEATURES: list[tuple[str, str, str]] = [
    ("search", "웹 검색", settings_store.TOOLS_SEARCH_URL),
    ("fetch", "문서 가져오기", settings_store.TOOLS_FETCH_URL),
    ("exec", "코드 실행", settings_store.TOOLS_EXEC_URL),
    ("research", "심층 조사", settings_store.TOOLS_RESEARCH_URL),
    ("index", "자료 검색", settings_store.TOOLS_INDEX_URL),
    ("ocr", "텍스트 인식(OCR)", settings_store.TOOLS_OCR_URL),
]

#: per-feature health probe path
_TOOL_PROBES: dict[str, str] = {
    "search": "/healthz",
    "fetch": "/health",
    "exec": "/health",
    "research": "/mcp",
    "index": "/health",
    "ocr": "/health",
}


async def _load(db: DbSession, user_id: str) -> User:
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="user_not_found")
    return user


def _audit(
    db,
    request: Request,
    admin: User,
    action: str,
    target: str,
    detail: str = "",
    *,
    changes: dict[str, list] | None = None,
    metadata: dict | None = None,
) -> None:
    """One admin audit event; `changes` = `{field: [old, new]}`."""
    extra = dict(metadata or {})
    if changes:
        extra["changes"] = changes
    db.add(
        AuditEvent(
            actor_id=admin.id,
            action=action,
            target=target,
            detail=detail,
            event_metadata=extra or None,
            ip=client_ip(request),
            user_agent=request.headers.get("User-Agent", "")[:400],
        )
    )


#: settings section per audited field (audit target)
_SETTING_SECTION: dict[str, str] = {
    "baseUrl": "proxy",
    "appKey": "proxy",
    "kloudllm_base_url": "proxy",
    "brand_name": "branding",
    "contact_email": "branding",
    "enabled_kinds": "features",
    "tools_base_url": "tools",
    "tools_search_url": "tools",
    "tools_fetch_url": "tools",
    "tools_exec_url": "tools",
    "tools_research_url": "tools",
    "tools_index_url": "tools",
    "tools_ocr_url": "tools",
    "ocr_enabled": "ocr",
    "ocr_mode": "ocr",
    "ocr_vision_model": "ocr",
    "ocr_max_pages": "ocr",
    "model_chat": "models",
    "model_report": "models",
    "model_slides": "models",
    "model_sheet": "models",
    "model_image": "models",
    "model_audio": "models",
    "thinking_self_hosted": "models",
    "thinking_external": "models",
    "default_monthly_credits": "signup",
    "smtp_host": "mail",
    "smtp_port": "mail",
    "smtp_security": "mail",
    "smtp_username": "mail",
    "smtp_password": "mail",
    "smtp_from": "mail",
    "app_base_url": "mail",
    "signup_mode": "signup",
    "signup_domains": "signup",
    "signup_verify_email": "signup",
    "google_enabled": "signup",
    "google_client_id": "signup",
    "google_client_secret": "signup",
}


async def _ocr_settings(values: dict[str, str]) -> dict:
    """OCR section: stored, in force, allowed page models."""
    in_force = await ocr.config()
    catalogue = await model_service.list_models()
    return {
        "enabled": (values.get(settings_store.OCR_ENABLED) or "1") != "0",
        "mode": values.get(settings_store.OCR_MODE) or "both",
        "visionModel": values.get(settings_store.OCR_VISION_MODEL) or "",
        "maxPages": in_force.max_pages,
        # narrowed to reachable readers; null if none
        "modeInForce": in_force.mode,
        "visionModelInForce": in_force.vision_model,
        "engineConfigured": bool(in_force.engine_url),
        "visionChoices": [
            {"id": model["id"], "label": model.get("label") or model["id"]}
            for model in ocr.vision_choices(catalogue)
        ],
    }


async def _check_ocr(payload: SystemSettingsIn) -> None:
    """OCR guard: pages only to strict-local vision models."""
    if payload.ocr_enabled is not None and payload.ocr_enabled.strip() not in ("", "0", "1"):
        raise HTTPException(status_code=422, detail="ocr_enabled_invalid")
    if payload.ocr_mode is not None and payload.ocr_mode.strip() not in ("", *ocr.MODES):
        raise HTTPException(status_code=422, detail="ocr_mode_invalid")
    if payload.ocr_max_pages is not None and payload.ocr_max_pages.strip():
        raw = payload.ocr_max_pages.strip()
        if not raw.isdigit() or not 1 <= int(raw) <= ocr.MAX_PAGES_CEILING:
            raise HTTPException(status_code=422, detail="ocr_max_pages_invalid")
    if payload.ocr_vision_model is not None and payload.ocr_vision_model.strip():
        allowed = {
            model["id"]
            for model in ocr.vision_choices(await model_service.list_models_for_egress())
        }
        if payload.ocr_vision_model.strip() not in allowed:
            raise HTTPException(status_code=422, detail="ocr_vision_model_not_strict_local")


#: (stored key, choice list, "" allowed) per model-role field
_MODEL_ROLE_FIELDS: tuple[tuple[str, str, str, bool], ...] = (
    ("model_chat", settings_store.MODEL_CHAT, "chat", False),
    ("model_report", settings_store.MODEL_REPORT, "report", True),
    ("model_slides", settings_store.MODEL_SLIDES, "slides", True),
    ("model_sheet", settings_store.MODEL_SHEET, "sheet", True),
    ("model_image", settings_store.MODEL_IMAGE, "image", False),
    ("model_audio", settings_store.MODEL_AUDIO, "audio", False),
)

#: required only while the catalogue offers one: an instance without them has nothing to pick
_REQUIRED_WHEN_OFFERED = frozenset({"model_audio"})

#: default monthly credit cap (≈ $10,000)
_MAX_DEFAULT_CREDITS = 1_000_000_000


def _model_choices(catalogue: dict) -> dict[str, list[dict]]:
    """Allowed models per role."""
    models = catalogue.get("models") or []
    def row(model: dict) -> dict:
        return {
            "id": model["id"],
            "label": model.get("label") or model["id"],
            "strictLocal": bool(model.get("strictLocal")),
        }

    def of_kind(kind: str, modality: str | None = None) -> list[dict]:
        return [
            row(m)
            for m in models
            if kind in (m.get("kinds") or [])
            and (modality is None or m.get("modality") == modality)
        ]

    return {
        "chat": of_kind("chat"),
        "report": of_kind("report"),
        "slides": of_kind("slides"),
        "sheet": of_kind("sheet"),
        "image": of_kind("image"),
        "audio": of_kind("av", "audio"),
    }


async def _model_role_settings() -> dict:
    """모델 section: in-force choice and options per job."""
    roles = await settings_store.model_roles()
    return {
        # report, slides and sheet: "" follows chat
        "chat": roles.chat,
        "report": roles.report,
        "slides": roles.slides,
        "sheet": roles.sheet,
        "image": roles.image,
        "audio": roles.audio,
        "selfHostedThinking": roles.self_hosted_thinking,
        "externalThinking": roles.external_thinking,
        "defaultMonthlyCredits": await settings_store.default_monthly_credits(),
        "choices": _model_choices(await model_service.list_models()),
    }


async def _check_model_roles(payload: SystemSettingsIn) -> None:
    """Model-role guard; in-force value always accepted (no fail on retired models)."""
    wanted = [
        (field, key, role, optional, getattr(payload, field).strip())
        for field, key, role, optional in _MODEL_ROLE_FIELDS
        if getattr(payload, field) is not None
    ]
    if wanted:
        stored = await settings_store.all_values(force=True)
        in_force = settings_store.model_roles_from(stored)
        choices = _model_choices(await model_service.list_models())
        current = {
            settings_store.MODEL_CHAT: in_force.chat,
            settings_store.MODEL_REPORT: in_force.report,
            settings_store.MODEL_SLIDES: in_force.slides,
            settings_store.MODEL_SHEET: in_force.sheet,
            settings_store.MODEL_IMAGE: in_force.image,
            settings_store.MODEL_AUDIO: in_force.audio,
        }
        for field, key, role, optional, value in wanted:
            if not value:
                if not optional and (field not in _REQUIRED_WHEN_OFFERED or choices[role]):
                    raise HTTPException(status_code=422, detail=f"{field}_required")
                continue
            if value == current[key]:
                continue
            if value not in {model["id"] for model in choices[role]}:
                raise HTTPException(status_code=422, detail=f"{field}_invalid")
    for field in ("thinking_self_hosted", "thinking_external"):
        value = getattr(payload, field)
        if value is not None and value.strip() not in ("", "0", "1"):
            raise HTTPException(status_code=422, detail=f"{field}_invalid")
    if payload.default_monthly_credits is not None and payload.default_monthly_credits.strip():
        raw = payload.default_monthly_credits.strip()
        if not raw.isdigit() or int(raw) > _MAX_DEFAULT_CREDITS:
            raise HTTPException(status_code=422, detail="default_monthly_credits_invalid")


async def _base_url_source(stored_base: str) -> str:
    """Where the LiteLLM address in force comes from, in `settings_store.litellm_config`'s
    order: the admin's saved one, the environment, then derived from the KloudLLM gateway."""
    if stored_base:
        return "database"
    if settings.litellm_base_url:
        return "environment"
    return "backend" if await settings_store.kloudllm_base() else "environment"


@router.get("/settings")
async def get_settings(admin: AdminUser, db: DbSession):
    """Settings with value sources; the application key is never returned."""
    values = await settings_store.all_values(force=True)
    smtp = await settings_store.smtp_config()
    signup = await settings_store.signup_policy()
    google = await google_signin.config()
    backends = await settings_store.tools_config()
    stored_base = values.get(settings_store.LITELLM_BASE_URL, "")
    stored_key = values.get(settings_store.LITELLM_APP_KEY, "")
    base, key = await settings_store.litellm_config()
    return {
        "litellm": {
            "baseUrl": base,
            "baseUrlSource": await _base_url_source(stored_base),
            # the admin's own saved address ("" = none): `baseUrl` is the one in force
            "baseUrlOverride": stored_base,
            # the KloudLLM gateway: LiteLLM at /litellm
            "kloudllmBaseUrl": values.get(settings_store.KLOUDLLM_BASE_URL, ""),
            "kloudllmBaseUrlEffective": await settings_store.kloudllm_base(),
            "appKeySet": bool(key),
            "appKeyPreview": settings_store.preview(key),
            "appKeySource": "database" if stored_key else "environment",
        },
        "smtp": {
            "host": smtp.get("host", ""),
            "port": smtp.get("port", ""),
            "security": smtp.get("security", "") or "starttls",
            "username": smtp.get("username", ""),
            "from": smtp.get("sender", ""),
            "appBaseUrl": smtp.get("baseUrl", ""),
            "passwordSet": bool(smtp.get("password")),
            "passwordPreview": settings_store.preview(smtp.get("password", "")),
            "hostSource": "database" if values.get(settings_store.SMTP_HOST) else "environment",
            "passwordResetEnabled": await settings_store.mail_enabled(),
        },
        "status": "ok" if await litellm_service.health(quick=True) else "unavailable",
        "brand": await settings_store.brand(),
        "contact": {
            "email": await settings_store.contact_email(db),
            "source": "database" if values.get(settings_store.CONTACT_EMAIL) else "admin",
        },
        "signup": {
            "mode": signup.mode,
            "modeSource": signup.mode_source,
            "domains": signup.domains,
            "verifyEmail": signup.verify_email,
            # False if verification requested but no mail server
            "verificationActive": signup.verification,
        },
        "google": {
            "enabled": values.get(settings_store.GOOGLE_ENABLED, "") == "on",
            "clientId": google.client_id,
            "secretSet": bool(google.client_secret),
            # empty until the service address is set
            "redirectUri": google.redirect_uri,
        },
        "enabledKinds": await settings_store.enabled_kinds(),
        "tools": {
            "toolsBaseUrl": values.get(settings_store.TOOLS_BASE_URL, ""),
            "features": [
                {
                    "key": feature,
                    "label": label,
                    "url": backends.get(feature),
                    "source": (
                        "database"
                        if values.get(setting_key)
                        else "backend"
                        if values.get(settings_store.TOOLS_BASE_URL) or settings.tools_base_url
                        else "environment"
                    ),
                }
                for feature, label, setting_key in _TOOL_FEATURES
            ],
        },
        "ocr": await _ocr_settings(values),
        "modelRoles": await _model_role_settings(),
        "credits": {
            "perUsd": settings.credits_per_usd,
            "budgetHeadroom": settings.litellm_budget_headroom,
        },
        # served but unpriced: withheld from users
        "unpricedModels": [
            {"id": model_id, "provider": provider}
            for model_id, provider in sorted(model_service.unpriced().items())
        ],
    }


def _check_google(payload: SystemSettingsIn, stored: dict[str, str]) -> None:
    """Google sign-in stays on only with all it needs; a save that takes one away is refused."""
    def after(field: str, key: str) -> str:
        value = getattr(payload, field)
        return (stored.get(key, "") if value is None else value).strip()

    if after("google_enabled", settings_store.GOOGLE_ENABLED) != "on":
        return
    missing = None
    if not settings_store.parse_domains(after("signup_domains", settings_store.SIGNUP_DOMAINS)):
        missing = "Google 로그인을 사용하려면 가입 가능한 이메일 도메인을 입력하세요."
    elif not after("google_client_id", settings_store.GOOGLE_CLIENT_ID) \
            or not after("google_client_secret", settings_store.GOOGLE_CLIENT_SECRET):
        missing = "Google 클라이언트 ID와 비밀 키를 입력하세요."
    elif not (after("app_base_url", settings_store.APP_BASE_URL) or settings.app_base_url):
        missing = "Google 로그인을 사용하려면 메일 탭에서 서비스 주소를 입력하세요."
    if missing:
        raise HTTPException(422, detail=missing)


@router.put("/settings")
async def put_settings(
    payload: SystemSettingsIn, request: Request, admin: AdminUser, db: DbSession
):
    """Supplied fields written; omitted kept, "" clears."""
    await _check_ocr(payload)
    await _check_model_roles(payload)
    before_stored = await settings_store.stored(db)
    _check_google(payload, before_stored)
    before: dict[str, str] = {}
    after: dict[str, str] = {}
    if payload.base_url is not None:
        await settings_store.put(
            db, settings_store.LITELLM_BASE_URL, payload.base_url.strip(), admin.id
        )
        before["baseUrl"] = before_stored.get(settings_store.LITELLM_BASE_URL, "")
        after["baseUrl"] = payload.base_url.strip()
    if payload.app_key is not None:
        await settings_store.put(
            db, settings_store.LITELLM_APP_KEY, payload.app_key.strip(), admin.id
        )
        before["appKey"] = before_stored.get(settings_store.LITELLM_APP_KEY, "")
        after["appKey"] = payload.app_key.strip()

    for field, key in (
        ("brand_name", settings_store.BRAND_NAME),
        ("enabled_kinds", settings_store.ENABLED_KINDS),
        ("kloudllm_base_url", settings_store.KLOUDLLM_BASE_URL),
        ("tools_base_url", settings_store.TOOLS_BASE_URL),
        ("tools_search_url", settings_store.TOOLS_SEARCH_URL),
        ("tools_fetch_url", settings_store.TOOLS_FETCH_URL),
        ("tools_exec_url", settings_store.TOOLS_EXEC_URL),
        ("tools_research_url", settings_store.TOOLS_RESEARCH_URL),
        ("tools_index_url", settings_store.TOOLS_INDEX_URL),
        ("tools_ocr_url", settings_store.TOOLS_OCR_URL),
        ("ocr_enabled", settings_store.OCR_ENABLED),
        ("ocr_mode", settings_store.OCR_MODE),
        ("ocr_vision_model", settings_store.OCR_VISION_MODEL),
        ("ocr_max_pages", settings_store.OCR_MAX_PAGES),
        *((field, key) for field, key, _role, _optional in _MODEL_ROLE_FIELDS),
        ("thinking_self_hosted", settings_store.THINKING_SELF_HOSTED),
        ("thinking_external", settings_store.THINKING_EXTERNAL),
        ("default_monthly_credits", settings_store.CREDITS_DEFAULT_MONTHLY),
        ("smtp_host", settings_store.SMTP_HOST),
        ("smtp_port", settings_store.SMTP_PORT),
        ("smtp_security", settings_store.SMTP_SECURITY),
        ("smtp_username", settings_store.SMTP_USERNAME),
        ("smtp_password", settings_store.SMTP_PASSWORD),
        ("smtp_from", settings_store.SMTP_FROM),
        ("app_base_url", settings_store.APP_BASE_URL),
        ("contact_email", settings_store.CONTACT_EMAIL),
        ("signup_mode", settings_store.SIGNUP_MODE),
        ("signup_domains", settings_store.SIGNUP_DOMAINS),
        ("signup_verify_email", settings_store.SIGNUP_VERIFY_EMAIL),
        ("google_enabled", settings_store.GOOGLE_ENABLED),
        ("google_client_id", settings_store.GOOGLE_CLIENT_ID),
        ("google_client_secret", settings_store.GOOGLE_CLIENT_SECRET),
    ):
        value = getattr(payload, field)
        if value is not None:
            await settings_store.put(db, key, value.strip(), admin.id)
            before[field] = before_stored.get(key, "")
            after[field] = value.strip()

    # moved fields only; screens save whole sections
    changes = audit_service.diff(before, after)
    if changes:
        sections = sorted({_SETTING_SECTION.get(f, "other") for f in changes})
        _audit(
            db,
            request,
            admin,
            "settings.update",
            "시스템 설정",
            ",".join(changes),
            changes=changes,
            metadata={"sections": sections},
        )
    await db.commit()

    settings_store.invalidate()
    model_service.invalidate_cache()
    return await get_settings(admin, db)


@router.post("/settings/test")
async def test_settings(admin: AdminUser):
    """Proxy probe with settings in effect."""
    if not await litellm_service.health(quick=True):
        return {"ok": False, "detail": "연결하지 못했습니다. 주소와 KloudLLM 앱 키를 확인하세요."}
    try:
        entries = await litellm_service.model_info()
    except litellm_service.LiteLLMError as exc:
        # logged, not returned: message carries upstream URL
        log.warning("model listing failed during settings test: %s", exc)
        return {
            "ok": False,
            "detail": "연결은 되지만 모델 목록을 읽지 못했습니다. 서버 로그를 확인하세요.",
        }
    if await litellm_service.manages_users() is False:
        return {
            "ok": False,
            "models": len(entries),
            "detail": "연결은 되지만 이 앱 키로는 사용자별 계정과 키를 만들 수 없습니다. "
                      "KloudLLM에서 `manage.sh app create --name kloudchat --admin`으로 만든 "
                      "관리자 앱 키를 입력하세요.",
        }
    return {"ok": True, "models": len(entries)}


@router.post("/settings/test-tool/{feature}")
async def test_tool(feature: str, admin: AdminUser):
    """Single tool backend probe."""
    # <500 = reachable (MCP GET → 405), except gateway 401 (tools key)
    if feature not in _TOOL_PROBES:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="unknown_feature")

    backends = await settings_store.tools_config()
    base = backends.get(feature)
    if not base:
        return {"ok": False, "detail": "주소를 먼저 입력하세요."}

    url = base.rstrip("/") + _TOOL_PROBES[feature]
    try:
        async with tools_gateway.client(timeout=settings.litellm_probe_timeout_sec) as client:
            response = await client.get(url)
    except httpx.HTTPError:
        return {"ok": False, "detail": "연결하지 못했습니다. 주소를 확인하세요."}

    if response.status_code == 401 and await tools_gateway.is_tools_url(url):
        detail = (
            "도구 게이트웨이가 키를 거부했습니다. API와 도구 게이트웨이의 TOOLS_GATEWAY_KEY가 "
            "같은지 확인하세요."
            if settings.tools_gateway_key
            else "도구 게이트웨이가 키를 요구합니다. API의 TOOLS_GATEWAY_KEY를 설정하세요."
        )
        return {"ok": False, "detail": detail}
    if response.status_code < 500:
        return {"ok": True, "detail": f"연결됨 (http {response.status_code})"}
    if response.status_code in (502, 503):
        return {"ok": False, "detail": "서버에는 연결되지만 이 기능이 아직 실행되지 않았습니다."}
    return {"ok": False, "detail": f"http {response.status_code}"}


@router.post("/settings/smtp-test")
async def test_smtp(payload: SmtpTestRequest, admin: AdminUser):
    """Real test mail via stored SMTP; default recipient = requesting admin."""
    # missing service address reported after send, not a refusal
    config = await settings_store.smtp_config()
    missing = [
        label
        for key, label in (("host", "SMTP 서버"), ("sender", "보내는 주소"))
        if not config.get(key)
    ]
    if missing:
        return {"ok": False, "detail": f"먼저 입력하고 저장할 항목: {', '.join(missing)}"}
    recipient = (payload.to or "").strip() or admin.email
    try:
        await mail_service.send(
            to=recipient,
            subject="KloudChat 메일 설정 테스트",
            body=(
                "이 메일이 도착했다면 KloudChat의 메일 설정이 올바릅니다.\n"
                "비밀번호 재설정 링크도 같은 경로로 발송됩니다.\n"
            ),
        )
    except mail_service.MailError as exc:
        return {"ok": False, "detail": exc.detail}
    if not config.get("baseUrl"):
        return {
            "ok": True,
            "detail": (
                f"테스트 메일을 보냈습니다: {recipient}. 서비스 주소가 비어 있어 "
                "비밀번호 재설정·가입 확인 링크는 아직 만들 수 없습니다."
            ),
        }
    return {"ok": True, "detail": f"테스트 메일을 보냈습니다: {recipient}"}


@router.get("/users", response_model=list[UserOut])
async def list_users(admin: AdminUser, db: DbSession):
    users = (await db.exec(select(User).order_by(User.created_at.desc()))).all()
    rank = {UserStatus.pending: 0, UserStatus.active: 1, UserStatus.suspended: 2}
    users.sort(key=lambda u: rank.get(u.status, 3))
    return [UserOut.of(u) for u in users]


UserSort = Literal["name", "status", "credits", "last_active"]


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _user_search(q: str):
    """Name or address containing `q`, case-insensitively; None when there is nothing to find."""
    needle = q.strip()[:200]
    if not needle:
        return None
    pattern = f"%{_escape_like(needle)}%"
    return or_(
        col(User.name).ilike(pattern, escape="\\"),
        col(User.email).ilike(pattern, escape="\\"),
    )


def _user_order(sort: UserSort, order: Literal["asc", "desc"]) -> list:
    """The sort column, then fixed tie-breakers ending at the id, so a page never shifts."""
    desc = order == "desc"
    name = func.lower(col(User.name))
    if sort == "name":
        key = [name.desc() if desc else name.asc(), func.lower(col(User.email))]
    elif sort == "status":
        rank = case(
            (col(User.status) == UserStatus.pending, 0),
            (col(User.status) == UserStatus.active, 1),
            else_=2,
        )
        # within a status: newest sign-up first
        key = [rank.desc() if desc else rank.asc(), col(User.created_at).desc(), name]
    elif sort == "credits":
        used = col(User.credits_used)
        key = [used.desc() if desc else used.asc(), name]
    else:
        seen = col(User.last_active_at)
        # never-active accounts last either way
        key = [
            case((seen.is_(None), 1), else_=0),
            seen.desc() if desc else seen.asc(),
            name,
        ]
    return [*key, col(User.id)]


@router.get("/users/page", response_model=UserPage)
async def list_users_page(
    admin: AdminUser,
    db: DbSession,
    tab: Literal["all", "pending", "active", "suspended"] = Query("all", alias="status"),
    q: str = Query("", max_length=200),
    sort: UserSort = "status",
    order: Literal["asc", "desc"] = "asc",
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=200),
):
    """The 사용자 list a page at a time: search, then tab, then order, then the page."""
    search = _user_search(q)
    searched = [search] if search is not None else []

    per_status = (
        await db.exec(
            select(User.status, func.count()).where(*searched).group_by(col(User.status))
        )
    ).all()
    counts = UserTabCounts()
    for state, n in per_status:
        key = state.value if isinstance(state, UserStatus) else str(state)
        if key in ("pending", "active", "suspended"):
            setattr(counts, key, n)
        counts.all += n

    where = [*searched]
    if tab != "all":
        where.append(col(User.status) == UserStatus(tab))
    total = counts.all if tab == "all" else getattr(counts, tab)
    rows = (
        await db.exec(
            select(User)
            .where(*where)
            .order_by(*_user_order(sort, order))
            .offset((page - 1) * limit)
            .limit(limit)
        )
    ).all()

    whole = (
        await db.exec(
            select(
                func.count(),
                func.coalesce(func.sum(col(User.monthly_credits)), 0),
                func.coalesce(func.sum(col(User.credits_used)), 0),
            )
        )
    ).one()
    pending = (
        await db.exec(
            select(func.count()).select_from(User).where(col(User.status) == UserStatus.pending)
        )
    ).one()
    summary = UserSummary(
        users=whole[0],
        pending=pending,
        credits_granted=int(whole[1]),
        credits_used=int(whole[2]),
        # Every cycle turns on the 1st in the service zone; the earliest stored date may be a
        # cycle not yet rolled over (an idle or suspended account), already in the past.
        next_reset=next_cycle_reset(),
    )
    return UserPage(
        items=[UserOut.of(u) for u in rows],
        total=total,
        page=page,
        limit=limit,
        counts=counts,
        summary=summary,
    )


@router.get("/users/{user_id}/overview", response_model=UserOverview)
async def user_overview(user_id: str, admin: AdminUser, db: DbSession) -> UserOverview:
    """One account for the detail view: its row, and how much it holds."""
    user = await _load(db, user_id)

    async def count(model) -> int:
        return int(
            (
                await db.exec(
                    select(func.count()).select_from(model).where(col(model.user_id) == user.id)
                )
            ).one()
        )

    now = utcnow()
    stored = user.cycle_resets_at
    if stored is not None and stored.tzinfo is None:
        stored = stored.replace(tzinfo=UTC)
    return UserOverview(
        user=UserOut.of(user),
        sessions=await count(ChatSession),
        projects=await count(Project),
        files=await count(StoredFile),
        artifacts=await count(Artifact),
        # a cycle not yet rolled over (no use since the 1st) refills at the next turn
        next_reset=stored if stored is not None and stored > now else next_cycle_reset(now),
    )


@router.get("/users/export.csv")
async def export_users(
    admin: AdminUser,
    db: DbSession,
    request: Request,
    tab: Literal["all", "pending", "active", "suspended"] = Query("all", alias="status"),
    q: str = Query("", max_length=200),
    sort: UserSort = "status",
    order: Literal["asc", "desc"] = "asc",
):
    """The 사용자 list as CSV with this month's credits, under the screen's tab, search, order."""
    where = []
    search = _user_search(q)
    if search is not None:
        where.append(search)
    if tab != "all":
        where.append(col(User.status) == UserStatus(tab))
    rows = (
        await db.exec(
            select(User)
            .where(*where)
            .order_by(*_user_order(sort, order))
            .limit(csv_export.MAX_ROWS)
        )
    ).all()
    _audit(
        db,
        request,
        admin,
        "user.export",
        "사용자 목록",
        f"{len(rows)} rows",
        metadata={
            "rows": len(rows),
            "filters": {"status": tab, "q": q.strip(), "sort": sort, "order": order},
        },
    )
    await db.commit()
    return csv_export.response(
        f"kloudchat-users-{csv_export.stamp()}.csv",
        [
            "name",
            "email",
            "role",
            "status",
            "monthly_credits",
            "credits_used",
            "credits_remaining",
            "cycle_resets_at",
            "created_at",
            "last_active_at",
            "email_verified_at",
        ],
        (
            [
                u.name,
                u.email,
                u.role,
                u.status,
                u.monthly_credits,
                u.credits_used,
                max(0, (u.monthly_credits or 0) - (u.credits_used or 0)),
                u.cycle_resets_at,
                u.created_at,
                u.last_active_at,
                u.email_verified_at,
            ]
            for u in rows
        ),
    )


#: no look-alikes (0/O, 1/l/I): read aloud or copied by hand
_PASSWORD_LETTERS = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"


@router.post("/users", response_model=CreatedUser, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: CreateUserRequest, request: Request, admin: AdminUser, db: DbSession
):
    """Active account; its password comes from a mailed link or is changed at first sign-in."""
    email = payload.email.strip().lower()
    name = payload.name.strip()
    if not name:
        raise HTTPException(422, detail="이름을 입력하세요.")
    if (await db.exec(select(User).where(User.email == email))).first():
        raise HTTPException(status.HTTP_409_CONFLICT, detail="이미 사용 중인 이메일입니다.")
    password = "".join(secrets.choice(_PASSWORD_LETTERS) for _ in range(14))
    user = User(
        email=email, name=name, password_hash=hash_password(password), must_change_password=True,
        status=UserStatus.active, email_verified_at=utcnow(),
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="이미 사용 중인 이메일입니다."
        ) from None
    allowance = (payload.monthly_credits if payload.monthly_credits is not None
                 else await settings_store.default_monthly_credits())
    grant_initial_allowance(db, user, allowance)
    await provision_user(user)
    await connector_defaults.provide(db, user)
    db.add(user)
    link = None
    if payload.invite and await settings_store.mail_enabled():
        link = await mailed_links.issue(
            db, user, ttl=timedelta(days=mailed_links.INVITE_TTL_DAYS), ip=client_ip(request)
        )
    _audit(db, request, admin, "user.create", email, f"credits={allowance}")
    await db.commit()
    await db.refresh(user)

    mailed = False
    if link:
        subject, body = mail_service.invite_message(
            name=name, link=link, days=mailed_links.INVITE_TTL_DAYS
        )
        try:
            await mail_service.send(to=email, subject=subject, body=body)
            mailed = True
        except mail_service.MailError as exc:
            # the temporary password still gets the person in
            log.warning("invitation mail failed: %s", exc)
    return CreatedUser(user=UserOut.of(user), mailed=mailed, password=None if mailed else password)


@router.post("/users/{user_id}/approve", response_model=UserOut)
async def approve(
    user_id: str, payload: ApproveRequest, request: Request, admin: AdminUser, db: DbSession,
    tasks: BackgroundTasks,
):
    user = await _load(db, user_id)
    if user.status is UserStatus.active:
        return UserOut.of(user)
    old_status, old_credits = user.status.value, user.monthly_credits

    allowance = (
        payload.monthly_credits
        if payload.monthly_credits is not None
        else (user.monthly_credits or await settings_store.default_monthly_credits())
    )
    user.status = UserStatus.active
    # approval counts as verification
    user.email_verified_at = user.email_verified_at or utcnow()
    grant_initial_allowance(db, user, allowance)
    await provision_user(user)
    await connector_defaults.provide(db, user)
    db.add(user)

    _audit(
        db,
        request,
        admin,
        "user.approve",
        user.email,
        f"credits={allowance}",
        changes=audit_service.diff(
            {"status": old_status, "monthly_credits": old_credits},
            {"status": user.status.value, "monthly_credits": allowance},
        ),
    )
    await db.commit()
    await db.refresh(user)
    if old_status == UserStatus.pending.value:
        tasks.add_task(_mail_approval, user.email, user.name or user.email)
    return UserOut.of(user)


async def _mail_approval(to: str, name: str) -> None:
    """Tells a waiting account it may sign in; nothing where no mail server is set."""
    if not await settings_store.mail_enabled():
        return
    config = await settings_store.smtp_config()
    subject, body = mail_service.approval_message(name=name, link=config["baseUrl"].rstrip("/"))
    try:
        await mail_service.send(to=to, subject=subject, body=body)
    except mail_service.MailError as exc:
        log.warning("approval mail failed: %s", exc)


async def _named_secrets(db: DbSession, user: User) -> list[str]:
    """Live API keys the account issued itself."""
    rows = (
        await db.exec(
            select(ApiKey).where(ApiKey.user_id == user.id, col(ApiKey.revoked_at).is_(None))
        )
    ).all()
    return [settings_store.decrypt_secret(row.secret) for row in rows]


@router.post("/users/{user_id}/suspend", response_model=UserOut)
async def suspend(user_id: str, request: Request, admin: AdminUser, db: DbSession):
    user = await _load(db, user_id)
    if user.id == admin.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="cannot_suspend_self")

    old_status = user.status.value
    user.status = UserStatus.suspended
    await litellm_service.set_key_blocked(user, True, await _named_secrets(db, user))
    db.add(user)

    # access tokens live until expiry; refresh stops at once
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
        token.revoked_reason = RevokeReason.suspended
        db.add(token)

    _audit(
        db,
        request,
        admin,
        "user.suspend",
        user.email,
        f"sessions_revoked={len(tokens)}",
        changes=audit_service.diff({"status": old_status}, {"status": user.status.value}),
    )
    await db.commit()
    await db.refresh(user)
    return UserOut.of(user)


@router.post("/users/{user_id}/reject", response_model=UserOut)
async def reject(user_id: str, request: Request, admin: AdminUser, db: DbSession):
    """Pending signup rejection → `suspended` (email stays taken)."""
    user = await _load(db, user_id)
    if user.status is not UserStatus.pending:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="not_pending")

    user.status = UserStatus.suspended
    # key exists only after `open`-mode signup
    await litellm_service.revoke_key(user)
    db.add(user)
    _audit(
        db, request, admin, "user.reject", user.email, changes={"status": ["pending", "suspended"]}
    )
    await db.commit()
    await db.refresh(user)
    return UserOut.of(user)


@router.post("/users/{user_id}/reinstate", response_model=UserOut)
async def reinstate(user_id: str, request: Request, admin: AdminUser, db: DbSession):
    """Suspend undo → `active`."""
    user = await _load(db, user_id)
    if user.status is not UserStatus.suspended:
        return UserOut.of(user)

    user.status = UserStatus.active
    await litellm_service.set_key_blocked(user, False, await _named_secrets(db, user))
    if user.cycle_resets_at is None:
        allowance = user.monthly_credits or await settings_store.default_monthly_credits()
        grant_initial_allowance(db, user, allowance)
    await litellm_service.sync_budget(user)
    db.add(user)
    _audit(
        db,
        request,
        admin,
        "user.reinstate",
        user.email,
        changes={"status": ["suspended", "active"]},
    )
    await db.commit()
    await db.refresh(user)
    return UserOut.of(user)


@router.post("/users/{user_id}/role", response_model=UserOut)
async def set_role(
    user_id: str, payload: SetRoleRequest, request: Request, admin: AdminUser, db: DbSession
):
    """Grants or revokes admin."""
    user = await _load(db, user_id)
    if user.id == admin.id and payload.role is not UserRole.admin:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="cannot_demote_self")
    if user.role is UserRole.admin and payload.role is not UserRole.admin:
        # Two admins demoting each other at once must still leave one who can sign in.
        others = (
            await db.exec(
                select(func.count())
                .select_from(User)
                .where(
                    col(User.role) == UserRole.admin,
                    col(User.status) == UserStatus.active,
                    col(User.id) != user.id,
                )
            )
        ).one()
        if not others:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="last_admin")

    old_role = user.role.value
    user.role = payload.role
    db.add(user)
    _audit(
        db,
        request,
        admin,
        "user.role",
        user.email,
        f"role={payload.role.value}",
        changes=audit_service.diff({"role": old_role}, {"role": payload.role.value}),
    )
    await db.commit()
    await db.refresh(user)
    return UserOut.of(user)


@router.patch("/users/{user_id}", response_model=UserOut)
async def update_user(
    user_id: str, payload: UpdateUserRequest, request: Request, admin: AdminUser, db: DbSession
):
    """Name/address fix; in-use address refused."""
    user = await _load(db, user_id)
    changes: list[str] = []
    before = {"name": user.name, "email": user.email}
    if payload.name is not None and payload.name.strip() != user.name:
        user.name = payload.name.strip()
        changes.append("name")
    if payload.email is not None:
        email = payload.email.strip().lower()
        if email != user.email:
            taken = (await db.exec(select(User).where(User.email == email))).first()
            if taken is not None:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="email_taken")
            user.email = email
            changes.append("email")
    if changes:
        db.add(user)
        _audit(
            db,
            request,
            admin,
            "user.update",
            user.email,
            ",".join(changes),
            changes=audit_service.diff(before, {"name": user.name, "email": user.email}),
        )
        await db.commit()
        await db.refresh(user)
    return UserOut.of(user)


@router.post("/users/{user_id}/password", response_model=UserOut)
async def reset_password(
    user_id: str, payload: ResetPasswordRequest, request: Request, admin: AdminUser, db: DbSession
):
    """New password, to be changed at the next sign-in; all sign-ins ended."""
    user = await _load(db, user_id)
    user.password_hash = hash_password(payload.password)
    user.must_change_password = user.id != admin.id
    user.sessions_ended_at = utcnow()
    db.add(user)
    await db.exec(delete(RefreshToken).where(RefreshToken.user_id == user.id))
    _audit(db, request, admin, "user.password_reset", user.email)
    await db.commit()
    await db.refresh(user)
    return UserOut.of(user)


@router.delete("/users/{user_id}/google", response_model=UserOut)
async def unlink_google(user_id: str, request: Request, admin: AdminUser, db: DbSession):
    """Frees the account for another Google account; all sign-ins ended."""
    user = await _load(db, user_id)
    if user.google_sub is None:
        return UserOut.of(user)
    user.google_sub = None
    if not user.password_hash:
        # no password to prove: the next Google sign-in with this address joins it at once
        user.must_change_password = True
    user.sessions_ended_at = utcnow()
    db.add(user)
    await db.exec(delete(RefreshToken).where(RefreshToken.user_id == user.id))
    _audit(db, request, admin, "user.google_unlink", user.email)
    await db.commit()
    await db.refresh(user)
    return UserOut.of(user)


@router.get("/users/{user_id}/keys", response_model=AdminKeysOut)
async def list_user_keys(user_id: str, admin: AdminUser, db: DbSession):
    """All account keys: KloudChat's (preview only) and live named keys."""
    user = await _load(db, user_id)
    rows = (
        await db.exec(
            select(ApiKey)
            .where(ApiKey.user_id == user.id, col(ApiKey.revoked_at).is_(None))
            .order_by(col(ApiKey.created_at).desc())
        )
    ).all()
    return AdminKeysOut(
        kloudchat=KloudChatKeyOut(
            preview=user.litellm_key_preview, issued_at=user.litellm_key_issued_at
        )
        if user.litellm_key
        else None,
        named=[ApiKeyOut.of(row) for row in rows],
    )


@router.delete("/users/{user_id}/keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_user_key(
    user_id: str, key_id: str, request: Request, admin: AdminUser, db: DbSession
):
    """User-issued key revoke: proxy delete, revoked row kept."""
    user = await _load(db, user_id)
    row = await db.get(ApiKey, key_id)
    if row is None or row.user_id != user.id or row.revoked_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="key_not_found")
    if not await litellm_service.retire_key(settings_store.decrypt_secret(row.secret)):
        # the row stays live: the key still works at the gateway
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="litellm_unavailable"
        )
    row.revoked_at = utcnow()
    db.add(row)
    _audit(db, request, admin, "key.revoke", user.email, row.name)
    await db.commit()


@router.put("/users/{user_id}/litellm-key", response_model=UserOut)
async def replace_litellm_key(
    user_id: str, payload: ReplaceKeyRequest, request: Request, admin: AdminUser, db: DbSession
):
    """Bind a proxy-known key as the account's key; old one revoked."""
    user = await _load(db, user_id)
    if not await litellm_service.health():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="litellm_unavailable"
        )
    key = payload.key.strip()
    if await litellm_service.key_spend(key) is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="key_unknown")

    await litellm_service.revoke_key(user)
    user.litellm_key = settings_store.encrypt_secret(key)
    user.litellm_key_preview = settings_store.preview(key)
    user.litellm_key_issued_at = utcnow()
    await litellm_service.sync_budget(user)
    if user.status is UserStatus.suspended:
        await litellm_service.set_key_blocked(user, True)
    db.add(user)
    _audit(db, request, admin, "user.litellm_key", user.email, "replaced")
    await db.commit()
    await db.refresh(user)
    return UserOut.of(user)


@router.get("/models")
async def catalogue(admin: AdminUser):
    """Full catalogue, not caller-narrowed."""
    rows = (await model_service.list_models())["models"]
    return [
        {"id": m["id"], "label": m.get("label") or m["id"], "kinds": list(m.get("kinds") or [])}
        for m in rows
    ]


@router.post("/knowledge/digests")
async def backfill_digests(
    admin: AdminUser, db: DbSession, project_id: str | None = None, force: bool = False
) -> dict[str, int]:
    """Digest jobs for files lacking a current digest (`force`: all); strict-local model."""
    return await digest_jobs.backfill(db, project_id=project_id, force=force)


@router.post("/users/{user_id}/litellm-key", response_model=UserOut)
async def rotate_litellm_key(user_id: str, request: Request, admin: AdminUser, db: DbSession):
    """New virtual key; old revoked first."""
    user = await _load(db, user_id)
    # full timeout, not the quick probe
    if not await litellm_service.health():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="litellm_unavailable"
        )

    # revoke first: old key never left live
    await litellm_service.revoke_key(user)
    await litellm_service.ensure_user(user)
    await litellm_service.issue_key(user)

    if not user.litellm_key:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="key_issuance_failed")
    if user.status is UserStatus.suspended:
        # rotation must not unblock a suspended account
        await litellm_service.set_key_blocked(user, True)

    db.add(user)
    _audit(db, request, admin, "user.litellm_key", user.email, "rotated")
    await db.commit()
    await db.refresh(user)
    return UserOut.of(user)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: str,
    request: Request,
    admin: AdminUser,
    db: DbSession,
    purge_files: bool = Query(True, alias="purgeFiles"),
):
    """Account and owned data removal; `purgeFiles=false` leaves files to the sweep."""
    user = await _load(db, user_id)
    if user.id == admin.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="cannot_delete_self")
    if user.role is UserRole.admin:
        remaining = (
            await db.exec(
                select(func.count())
                .select_from(User)
                .where(User.role == UserRole.admin, User.id != user.id)
            )
        ).one()
        if not remaining:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="last_admin")

    named = await _named_secrets(db, user)
    email = user.email

    # shares reference conversations and artifacts: delete first
    share_ids = select(Share.id).where(Share.owner_id == user.id)
    await db.exec(delete(ShareView).where(col(ShareView.share_id).in_(share_ids)))
    await db.exec(delete(Share).where(col(Share.owner_id) == user.id))
    await db.exec(update(ShareView).where(col(ShareView.viewer_id) == user.id)
                  .values(viewer_id=None))
    # messages reference sessions: delete first
    owned_sessions = (
        await db.exec(select(ChatSession).where(ChatSession.user_id == user.id))
    ).all()
    session_ids = [s.id for s in owned_sessions]
    if session_ids:
        await db.exec(delete(Message).where(col(Message.session_id).in_(session_ids)))
        await db.exec(delete(ChatSession).where(col(ChatSession.id).in_(session_ids)))

    connector_ids = []
    for owned in (await db.exec(select(Connector).where(Connector.owner_id == user.id))).all():
        used = not owned.origin_id and owned.visibility is Visibility.org and (await db.exec(
            select(func.count()).select_from(Connector).where(
                Connector.origin_id == owned.id))).one()
        if used and user.role is UserRole.admin:
            # the shared server others use passes to the administrator who removes the account
            owned.owner_id = admin.id
            db.add(owned)
        else:
            connector_ids.append(owned.id)
    if connector_ids:
        await db.exec(
            delete(ConnectorTool).where(col(ConnectorTool.connector_id).in_(connector_ids))
        )
        await db.exec(
            delete(ConnectorCredential).where(
                col(ConnectorCredential.connector_id).in_(connector_ids)
            )
        )
        await db.exec(delete(Connector).where(col(Connector.id).in_(connector_ids)))
    # the shared-server cache here must not keep a server just removed
    await db.flush()
    await catalog.refresh(db)

    artifact_ids = [
        a.id for a in (await db.exec(select(Artifact).where(Artifact.user_id == user.id))).all()
    ]
    if artifact_ids:
        await db.exec(
            delete(ArtifactVersion).where(col(ArtifactVersion.artifact_id).in_(artifact_ids))
        )
        await db.exec(delete(Artifact).where(col(Artifact.id).in_(artifact_ids)))

    own_designs = select(DesignSystem.id).where(DesignSystem.owner_id == user.id)
    await db.exec(update(Project).where(col(Project.design_system_id).in_(own_designs))
                  .values(design_system_id=None))
    # every other table that names the account, children before the rows they reference
    for table in reversed(SQLModel.metadata.sorted_tables):
        for key in table.foreign_keys:
            if key.column.table.name == "users" and not key.parent.nullable:
                await db.exec(delete(table).where(key.parent == user.id))

    await db.delete(user)
    _audit(db, request, admin, "user.delete", email if not purge_files else f"{email} (파일 포함)")
    await db.commit()
    # after commit only: a failed delete leaves the account working
    await litellm_service.revoke_key(user)
    for secret in named:
        await litellm_service.delete_key(secret)
    # after commit only: rows never outlive bytes
    if purge_files:
        removed = file_service.remove_user_files(user.id)
        if removed:
            log.info("user.delete: removed %d bytes of files for %s", removed, email)


async def _live_catalogue() -> dict:
    """The catalogue as the gateway answers now. An outage or an empty list would make every
    saved choice look gone, so neither is judged by."""
    catalogue = await model_service.list_models(force=True)
    if catalogue.get("litellmAvailable") is not True or not catalogue.get("models"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="model_catalogue_unavailable"
        )
    return catalogue


@router.get("/model-picks")
async def model_picks_report(admin: AdminUser, db: DbSession):
    """Saved model choices the gateway no longer serves."""
    return (await model_picks.report(db, (await _live_catalogue())["models"])).wire()


@router.post("/model-picks/reset")
async def reset_model_picks(
    payload: ModelPicksReset, request: Request, admin: AdminUser, db: DbSession
):
    """Clears saved choices, which then follow the admin's defaults."""
    catalogue = await _live_catalogue()
    if not catalogue.get("defaultChatModel"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="default_model_unavailable"
        )
    before = await model_picks.report(db, catalogue["models"])
    done = await model_picks.reset(
        db, catalogue["models"], everything=payload.scope == "all"
    )
    scope = "모든 사용자" if payload.scope == "all" else "없어진 모델만"
    _audit(
        db, request, admin, "user.model_picks_reset", "",
        f"{scope} · 사용자 {done['users']}명 · 대화 {done['conversations']}개"
        f" · 에이전트 {done['agents']}개",
        metadata={"scope": payload.scope, **done, "models": sorted(before.models)[:50]},
    )
    await db.commit()
    return {"changed": done, **(await model_picks.report(db, catalogue["models"])).wire()}


@router.post("/users/{user_id}/models", response_model=UserOut)
async def set_allowed_models(
    user_id: str, payload: AllowedModelsRequest, request: Request, admin: AdminUser, db: DbSession
):
    """Model allowlist; empty = whole catalogue."""
    # pushed to every key for proxy enforcement
    user = await _load(db, user_id)
    old_models = list(user.allowed_models or [])
    user.allowed_models = list(payload.models)
    db.add(user)

    if not await litellm_service.sync_allowed_models(user, await _named_secrets(db, user)):
        # gateway down: the next start pushes every allowlist again
        await settings_store.put(db, settings_store.LITELLM_ALLOWLISTS_RESYNCED, "0", admin.id)

    detail = f"{len(payload.models)}개" if payload.models else "전체"
    _audit(
        db,
        request,
        admin,
        "user.models",
        user.email,
        detail,
        changes=audit_service.diff(
            {"allowed_models": old_models}, {"allowed_models": list(payload.models)}
        ),
    )
    await db.commit()
    await db.refresh(user)
    return UserOut.of(user)


@router.post("/users/{user_id}/credits", response_model=UserOut)
async def set_credits(
    user_id: str, payload: SetCreditsRequest, request: Request, admin: AdminUser, db: DbSession
):
    user = await _load(db, user_id)
    old_allowance = user.monthly_credits
    set_allowance(db, user, payload.monthly_credits)
    # proxy budget mirrors allowance
    await litellm_service.sync_budget(user)
    _audit(
        db,
        request,
        admin,
        "credits.set",
        user.email,
        f"monthly={payload.monthly_credits}",
        changes=audit_service.diff(
            {"monthly_credits": old_allowance}, {"monthly_credits": payload.monthly_credits}
        ),
    )
    await db.commit()
    await db.refresh(user)
    return UserOut.of(user)
