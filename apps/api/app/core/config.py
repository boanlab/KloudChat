"""Runtime configuration; `litellm_app_key` stays in-process (services/litellm.py only)."""

from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

SignupMode = Literal["open", "approval", "closed"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    env: Literal["dev", "prod"] = "dev"
    api_prefix: str = "/api"
    brand_name: str = "KloudChat"
    #: Process count (= KCHAT_API_REPLICAS); 1 keeps stop signal in-process.
    api_replicas: int = 1

    # Seeds; admin screen (`system_settings`) wins. Empty smtp_host: no mail, no password reset.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_security: Literal["starttls", "ssl", "none"] = "starttls"
    smtp_username: str = ""
    smtp_password: str = ""
    #: Envelope sender; relays reject unowned From.
    smtp_from: str = ""
    #: Reset-link origin; never the attacker-controlled Host.
    app_base_url: str = ""

    # Explicit even in dev: no credentialed requests to a wildcard.
    cors_origins: list[str] = ["http://localhost:5173"]

    database_url: str = "postgresql+asyncpg://kchat:kchat@localhost:5432/kchat"
    #: Per-process pool; all processes together under Postgres max_connections.
    db_pool_size: int = 10
    db_max_overflow: int = 20

    jwt_secret: str = Field(default="change-me", min_length=8)
    #: Seals secrets at rest. Empty: derived from jwt_secret (rotation breaks stored secrets).
    secret_key: str = ""
    #: Web push VAPID pair (base64url raw P-256). Empty: generated on first start and stored.
    vapid_private_key: str = ""
    vapid_public_key: str = ""
    #: VAPID `sub` contact; empty: mailto: the contact address, then app_base_url
    vapid_subject: str = ""
    #: notices per user per minute, all devices together
    push_per_minute: int = 6
    #: first retry wait; doubles per attempt
    push_backoff_sec: float = 1.0
    #: push-service hosts allowed besides the browsers' own (own service, local mock)
    push_extra_hosts: list[str] = []
    jwt_algorithm: str = "HS256"
    access_token_ttl_min: int = 15
    refresh_token_ttl_days: int = 30
    login_max_failures: int = 5
    login_lockout_min: int = 15
    # Replay grace for a just-rotated refresh token (two tabs, same cookie).
    refresh_grace_sec: int = 15
    signup_mode: SignupMode = "approval"
    # Startup admin only on an empty database; blank: first sign-up becomes admin.
    bootstrap_admin_email: str = ""
    bootstrap_admin_password: str = ""
    bootstrap_admin_name: str = "관리자"
    # Default grant at approval; first-install seed of 「새 계정의 월 크레딧」.
    default_monthly_credits: int = 500_000
    # Provider USD → credits; fine-grained so cheap models don't round to one floor.
    credits_per_usd: int = 100_000
    # LiteLLM budget headroom above the allowance (meters reset at different instants).
    litellm_budget_headroom: float = 0.2

    # argon2id; memory_cost in KiB.
    argon2_time_cost: int = 3
    argon2_memory_cost: int = 65_536
    argon2_parallelism: int = 4

    refresh_cookie_name: str = "kchat_refresh"
    # Off only for plain-HTTP localhost dev.
    cookie_secure: bool = False
    cookie_domain: str | None = None

    #: KloudLLM gateway: LiteLLM at `/litellm`, GPU metrics at `/metrics`. Admin screen
    #: overrides. `BACKEND_BASE_URL` accepted as an alias.
    kloudllm_base_url: str = Field(
        default="", validation_alias=AliasChoices("KLOUDLLM_BASE_URL", "BACKEND_BASE_URL")
    )
    #: Tools gateway (`docker-compose.tools.yml`): `/tools/<feature>` per tool. Admin overrides.
    tools_base_url: str = ""
    #: HTML→PDF printer sidecar; empty: structural exporters.
    print_base_url: str = ""
    #: `X-Tools-Key` for the tools gateway's `/tools/*` only; empty sends nothing.
    tools_gateway_key: str = ""
    litellm_base_url: str = ""
    #: KloudLLM application key (`manage.sh app create --name kloudchat --admin`) for per-person
    #: LiteLLM users, keys and budgets. Never the master key.
    litellm_app_key: str = Field(default="", validation_alias=AliasChoices("KLOUDLLM_APP_KEY"))
    litellm_timeout_sec: float = 20.0
    # Admin connection probe; short (user waiting).
    litellm_probe_timeout_sec: float = 4.0
    # Tool-using turns on large local models run for minutes.
    chat_timeout_sec: float = 900.0
    title_timeout_sec: float = 20.0
    #: Spoken-rewrite wait per voice block; timeout → read as written.
    speak_rewrite_timeout_sec: float = 3.0
    #: 「에이전트로 저장」 distillation ceiling, separate from title's.
    agent_draft_timeout_sec: float = 45.0
    guide_base_url: str = "https://boanlab.github.io/KloudChat"
    #: Strict-local complexity classifier ceiling; timeout → quality.
    auto_routing_classifier_timeout_sec: float = 8.0
    # Per-tool ceiling; max_tool_hops bounds the turn.
    tool_timeout_sec: float = 300.0
    #: Deep research modes that take 5-30 minutes (`detailed_research`, `generate_report`).
    research_timeout_sec: float = 1800.0
    max_tool_hops: int = 8
    chat_stall_sec: int = 180
    #: Concurrent complex document turns on a self-hosted complex-row model, across replicas;
    #: the rest wait. 0: no cap.
    complex_document_slots: int = 0
    #: Upper-model share of a report's sections (`doc_stages`); the writer keeps the rest.
    document_hard_share: float = 0.5
    #: Same share for a deck's content slides; lower since code charts carry the numbers.
    document_deck_hard_share: float = 0.3
    #: Upper-model calls (batched slides each) per deck's hard and repair stages; the writer
    #: does the rest.
    document_upper_calls: int = 3
    #: Concurrent section writes of a long report (`report_stages`).
    document_section_concurrency: int = Field(default=4, ge=1)
    #: Slot wait before the `document` row's model takes the turn.
    complex_document_wait_sec: float = 120.0
    #: Per-call ceiling (a section, a slide batch) on the complex row's model before fallback to
    #: the `document` row's model.
    complex_document_call_sec: float = 480.0
    #: Shutdown drain for running turns, then stored as interrupted. Keep ~20 s under
    #: docker-compose.yml `stop_grace_period`.
    turn_drain_sec: int = 120
    #: Cache-ordered system prompt for self-hosted writers too (`model_tier.cache_ordered`);
    #: useful only with vLLM prefix caching on.
    self_hosted_prompt_cache_order: bool = False
    #: Above this many enabled tools, a connector's tools go by name until the model asks for
    #: their schemas (`tools/deferred`).
    connector_tools_eager_max: int = 6
    #: Also defer large connectors for self-hosted writers.
    self_hosted_defer_connector_tools: bool = False

    file_storage_dir: str = "/srv/data/files"
    max_upload_mb: int = 200
    #: Audio/video file ceiling; uploaded in `upload_piece_mb` pieces so nginx's body limit
    #: stays at MAX_UPLOAD_MB.
    max_video_upload_mb: int = 500
    upload_piece_mb: int = 8
    #: Media worker (`apps/media`, ffmpeg); empty: audio/video transcribed whole in the upload
    #: request (Whisper's 25 MB limit), no frames.
    media_url: str = ""
    #: Longest audio/video read, minutes; longer ones are refused before any work.
    video_max_minutes: int = 240
    #: Keyframes per minute of video, and per video at most.
    video_frames_per_minute: float = 4.0
    video_max_frames: int = 120
    #: Concurrent vision-model frame reads.
    video_vision_parallel: int = 4
    # Disk fill ratio triggering removal of deleted accounts' files, oldest first; 0 disables.
    storage_reclaim_at: float = 0.8
    #: hours after which an untouched blank office document is dropped (0 never)
    blank_doc_sweep_hours: float = 6
    file_context_chars: int = 24_000
    #: 지식 서가 model overrides per output kind over `services/shelf_models.DEFAULTS` (JSON).
    knowledge_models: str = ""
    #: 지식 서가 concurrent model calls per replica.
    knowledge_concurrency: int = 2
    #: Context window (tokens) assumed when the model's is unknown; longer chats are summarised.
    default_context_window: int = 131_072

    # Bootstrap values; admin screen overrides. Empty address drops the tool.
    searxng_url: str = ""
    scraper_url: str = ""
    #: Replaced by gateway key when routed; needed only for a bare shim.
    scraper_api_key: str = "internal-shim-noauth"
    code_interpreter_url: str = ""
    #: Deep-research MCP root; calls append `/mcp`.
    deep_research_url: str = ""
    #: Vector index for agent knowledge; empty: lexical scorer only.
    index_url: str = ""
    #: ocr-shim root; empty: vision model only, if any.
    ocr_url: str = ""
    #: Fallback vision model for unsure pages; only a self-hosted (`local/`) one with vision.
    ocr_vision_model: str = "local/qwen3.8-flash"
    #: Per-file digest model (`file_digest`); `local/` only so file text stays inside. Empty:
    #: code digests only.
    knowledge_digest_model: str = "local/qwen3.8-flash"
    #: KloudLLM Whisper (`/v1/audio/transcriptions`); `local/` only, no outside fallback.
    stt_model: str = "local/whisper-large-v3"
    code_interpreter_api_key: str = ""

    # First-install seeds, copied to `system_settings`; stored value wins.
    #: Sandbox is networkless in the self-hosted stack, so offered to strict-local turns.
    sandbox_in_boundary: bool = True
    #: Seed `status: draft` skills, admin-private and runnable; off: neither.
    skill_drafts: bool = False
    # Hits scraped in full (one page fetch each).
    web_search_results: int = 5
    web_search_scrape: int = 3
    #: Fallback chat model.
    default_chat_model: str = "local/qwen3.8-flash"
    #: Off: Qwen3 templates get `enable_thinking: false`.
    self_hosted_chat_thinking: bool = False
    #: Name fragments that get `enable_thinking: false`; others untouched.
    self_hosted_thinking_models: str = "qwen3.8-flash"
    #: `thinking_token_budget` with `enable_thinking: true`, by effort (low / high+); 0: no cap.
    self_hosted_thinking_budget_low: int = 500
    self_hosted_thinking_budget_high: int = 2000
    #: Self-hosted name fragments sent `presence_penalty` (Qwen's advice against repetition
    #: loops).
    self_hosted_presence_penalty_models: str = "qwen3.8-27b"
    self_hosted_presence_penalty: float = 1.0
    #: Internal-material strict-local default; tests turn it off for fake catalogues.
    internal_data_strict_local_default: bool = True
    #: Fresh governance-row defaults; lists comma-separated.
    adaptive_routing_default: bool = True
    adaptive_classifier_model_default: str = "local/qwen3.8-flash"
    adaptive_economy_models_default: str = "local/qwen3.8-flash"
    adaptive_quality_default: bool = True
    adaptive_quality_models_default: str = "deepseek/deepseek-v4.1-flash,z-ai/glm-5.3-flash"
    #: External equivalent via OpenRouter `reasoning`; refusing providers remembered.
    external_chat_thinking: bool = False

    #: Per-surface defaults; empty: default_chat_model. Documents keep the larger model.
    default_report_model: str = "local/qwen3.8-27b"
    default_slides_model: str = "local/qwen3.8-27b"
    default_sheet_model: str = ""

    #: Must honour aspect ratio. Unserved → pictures unavailable until the admin picks one.
    default_image_model: str = "bytedance-seed/seedream-5-0-flash"

    #: Per-modality av defaults. Unserved → that mode unavailable until the admin picks one.
    default_audio_model: str = "local/qwen3-tts"

    #: Zone for the model's date only; DB timestamps UTC.
    timezone: str = "Asia/Seoul"

    #: GeoLite2 City path; empty disables. Local file only (addresses stay here).
    geoip_database: str = ""

    perf_monitoring: bool = True
    #: Host /proc and cgroup v2 (read-only mounts); absent: host figures omitted.
    perf_host_proc: str = "/host/proc"
    perf_host_cgroup: str = "/host/cgroup"
    perf_disks: str = "data=/srv/data/files,docker=/"
    #: Resolvable names mapping exactly to containers.
    perf_dns_names: str = "web,db,print,kloudchat-web,kloudchat-db,kloudchat-print"
    perf_model_logs: bool = True
    #: Minute rows kept, then folded to 10-minute rows.
    perf_raw_hours: int = 48
    perf_retention_days: int = 30
    #: Verdict thresholds (`services/perf/rules.py`); percentages 0-100.
    #: Percent of one core per replica (single-core process).
    perf_api_cpu_max: float = 80
    perf_mem_max: float = 90
    perf_disk_warn: float = 85
    perf_disk_critical: float = 95
    perf_error_rate_max: float = 5
    perf_sustain_min: int = 10
    perf_api_cpu_sustain_min: int = 15

    @property
    def cookie_samesite(self) -> Literal["lax", "none"]:
        # SameSite=None requires Secure.
        return "none" if self.cookie_secure else "lax"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
