from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import EmailStr, Field

from app.models.user import UserRole
from app.schemas.auth import PASSWORD_MAX_LENGTH, PASSWORD_MIN_LENGTH, UserOut, Wire
from app.schemas.workspace import ApiKeyOut


class SystemSettingsIn(Wire):
    """Omitted: unchanged; empty string: clear to env fallback."""

    base_url: str | None = None
    #: KloudChat's KloudLLM application key (`app create --admin`)
    app_key: str | None = None
    #: KloudLLM gateway; LiteLLM (`/litellm`) derived from it
    kloudllm_base_url: str | None = None

    brand_name: str | None = None
    #: CSV of surfaces (report,slides,image,av); chat always on
    enabled_kinds: str | None = None


    #: tools gateway; blank per-feature addresses derived from it
    tools_base_url: str | None = None
    tools_search_url: str | None = None
    tools_fetch_url: str | None = None
    tools_exec_url: str | None = None
    tools_research_url: str | None = None
    tools_index_url: str | None = None
    tools_ocr_url: str | None = None

    #: "1" on, "0" off
    ocr_enabled: str | None = None
    #: "both" | "engine" | "vision"
    ocr_mode: str | None = None
    #: self-hosted (`local/`) vision model; "" = first such
    ocr_vision_model: str | None = None
    ocr_max_pages: str | None = None

    #: required; a served chat model
    model_chat: str | None = None
    #: "" follows chat default
    model_report: str | None = None
    model_slides: str | None = None
    model_sheet: str | None = None
    #: required (audio: when any is served); no price fallback
    model_image: str | None = None
    model_audio: str | None = None
    #: self-hosted chat model, or "" for session's own
    #: `run_code` writer then fallback; self-hosted; "" none
    #: "1" think, "0" don't
    thinking_self_hosted: str | None = None
    thinking_external: str | None = None
    default_monthly_credits: str | None = None

    smtp_host: str | None = None
    smtp_port: str | None = None
    smtp_security: str | None = None
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    app_base_url: str | None = None

    #: 관리자에게 문의 target; empty: first admin
    contact_email: str | None = None

    #: empty: `SIGNUP_MODE`
    signup_mode: str | None = None
    #: allowed domains, CSV; empty: any
    signup_domains: str | None = None
    #: `on`: mailed-link verification (needs SMTP)
    signup_verify_email: str | None = None
    #: "on" or ""; needs the id, the secret, `app_base_url` and `signup_domains`
    google_enabled: str | None = None
    google_client_id: str | None = Field(default=None, max_length=300)
    google_client_secret: str | None = Field(default=None, max_length=300)


class SmtpTestRequest(Wire):
    """Probe recipient; default: admin's own address."""

    to: str | None = None


class SetRoleRequest(Wire):
    role: UserRole


class UpdateUserRequest(Wire):
    """Admin-set name/email; omitted fields unchanged."""

    name: str | None = Field(default=None, min_length=1, max_length=80)
    email: EmailStr | None = None


class ReplaceKeyRequest(Wire):
    """Existing LiteLLM virtual key to bind."""

    key: str = Field(min_length=8, max_length=300)


class KloudChatKeyOut(Wire):
    """KloudChat-issued key metadata; never the key."""

    preview: str | None = None
    issued_at: datetime | None = None


class AdminKeysOut(Wire):
    """KloudChat key plus user-issued keys."""

    kloudchat: KloudChatKeyOut | None = None
    named: list[ApiKeyOut] = Field(default_factory=list)


class ResetPasswordRequest(Wire):
    """Admin-set password; ends all sign-ins."""

    password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)


class CreateUserRequest(Wire):
    """Account made by an administrator, active at once."""

    name: str = Field(min_length=1, max_length=80)
    email: EmailStr
    monthly_credits: int | None = Field(default=None, ge=0, le=100_000_000)
    #: mails a link that sets the password; otherwise a temporary one is made
    invite: bool = False


class CreatedUser(Wire):
    user: UserOut
    mailed: bool
    #: shown once; empty when the link was mailed
    password: str | None = None


class SetCreditsRequest(Wire):
    monthly_credits: int = Field(ge=0, le=100_000_000)


class ApproveRequest(Wire):
    """Approval and credit assignment in one action."""

    monthly_credits: int | None = Field(default=None, ge=0, le=100_000_000)


class AllowedModelsRequest(Wire):
    """Empty list = whole catalogue."""

    models: list[str] = Field(default_factory=list, max_length=200)


class ModelPicksReset(Wire):
    """`unavailable`: choices the catalogue no longer serves; `all`: every account's too."""

    scope: Literal["unavailable", "all"]


class GovernanceIn(Wire):
    """Instance policy; all optional for single-switch updates."""

    pii_masking: bool | None = None
    external_data_guard: bool | None = None
    allow_user_raw_external: bool | None = None
    privacy_safe_model_ids: list[str] | None = Field(default=None, max_length=20)
    internal_data_strict_local: bool | None = None
    #: strict-local turns' web search: `ask` each time, `allow` (queries only) or `off`
    strict_local_web_search: Literal["ask", "allow", "off"] | None = None
    #: class → {model, strictModel, effort, strictEffort}; validated against the live catalogue
    intent_filter: bool | None = None
    blocked_categories: list[str] | None = None
    retention_days: int | None = Field(default=None, ge=0, le=3650)
    #: whole years: access records are kept for at least one by law
    audit_retention_years: int | None = Field(default=None, ge=0, le=10)
    #: 0 off; capped at a day (refresh cookie shorter beyond)
    idle_timeout_minutes: int | None = Field(default=None, ge=0, le=1440)


class UserTabCounts(Wire):
    """Accounts per 사용자 tab, the search applied."""

    all: int = 0
    pending: int = 0
    active: int = 0
    suspended: int = 0


class UserSummary(Wire):
    """Whole-instance figures for the cards above the list; no tab or search applies."""

    users: int = 0
    pending: int = 0
    credits_granted: int = 0
    credits_used: int = 0
    next_reset: datetime | None = None


class UserOverview(Wire):
    """One account in the admin detail view: the row's fields plus what it holds."""

    user: UserOut
    sessions: int = 0
    projects: int = 0
    files: int = 0
    artifacts: int = 0
    #: when this account's credits refill (its own cycle, else the service's next 1st)
    next_reset: datetime | None = None


class UserPage(Wire):
    """One page of the 사용자 list; `total` counts the rows the tab and search select."""

    items: list[UserOut]
    total: int
    page: int
    limit: int
    counts: UserTabCounts
    summary: UserSummary
