"""KloudChat API entry point."""

from __future__ import annotations

import asyncio
import logging
import os
import signal
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core import log_output, logs
from app.core.config import settings
from app.core.db import SessionLocal
from app.core.request_id import RequestIdMiddleware, tag_log_lines
from app.routers import (
    admin,
    announcements,
    auth,
    branding,
    client_errors,
    connectors,
    context_usage,
    docx,
    forms,
    google_auth,
    hwp,
    issues,
    keys,
    legal,
    llm,
    llm_audio,
    media,
    models,
    perf,
    pipelines,
    pptx,
    push,
    runs,
    search,
    security,
    sessions,
    shares,
    sheet,
    shelf,
    skill_files,
    speak,
    transcriptions,
    usage,
    user_pipelines,
    user_templates,
    workspace,
)
from app.services import (
    api_key_usage,
    blank_docs,
    bootstrap,
    connector_defaults,
    digest_jobs,
    governance,
    index_cleanup,
    litellm,
    ocr_jobs,
    security_alerts,
    settings_store,
    starter,
    stop_signal,
    storage,
    video_jobs,
)
from app.services import push as push_service
from app.services import user_templates as user_template_service
from app.services.perf import collector as perf_collector
from app.services.perf import live as perf_live

logs.configure()
log_output.attach(settings.log_dir, settings.log_keep_days, settings.log_syslog_url)
# warnings and errors raised while serving a request carry its X-Request-ID
tag_log_lines()
log = logging.getLogger("kchat")


async def _provide_defaults() -> None:
    try:
        await connector_defaults.provide_at_startup(SessionLocal)
    except Exception as exc:  # noqa: BLE001 — the next start or admin save retries
        log.warning("default connectors not installed at startup: %s", exc)


async def _resync_allowlists() -> None:
    try:
        if not await litellm.resync_allowlists_once(SessionLocal):
            log.warning("key allowlists not re-synced (gateway unreachable): retried next start")
    except Exception as exc:  # noqa: BLE001 — retried at the next start
        log.warning("key allowlists not re-synced at startup: %s", exc)


def _note_stop_signal() -> None:
    """Chains uvicorn's SIGTERM/SIGINT handler: turn drain counted from the signal itself."""
    for signum in (signal.SIGTERM, signal.SIGINT):
        try:
            previous = signal.getsignal(signum)
            if not callable(previous):
                continue

            def noted(sig, frame, previous=previous):
                sessions.claims.shutdown_started()
                previous(sig, frame)

            signal.signal(signum, noted)
        except (ValueError, OSError):  # not the main thread (tests): counted from the drain
            return


def _refuse_placeholder_secrets() -> None:
    """No start on a secret anyone can read in the docs: `$(…)` pasted into `.env` unexpanded,
    or the example value outside development."""
    for name, value in (("KCHAT_JWT_SECRET", settings.jwt_secret),
                        ("KCHAT_SECRET_KEY", settings.secret_key)):
        if "$(" in value or (settings.env != "dev" and value.startswith("change-me")):
            raise RuntimeError(f"{name} is a placeholder, not a secret: set it to the output of "
                               "`openssl rand -hex 32`")
        if value and len(value) < 32:
            log.warning("%s is short (%d characters): use `openssl rand -hex 32`", name, len(value))


async def _warn_without_litellm_key() -> None:
    """Boot warning only when neither the environment nor an admin's saved setting has a key."""
    if os.environ.get("LITELLM_MASTER_KEY"):
        log.warning("LITELLM_MASTER_KEY is set but not read: give KloudChat its KloudLLM "
                    "application key (`manage.sh app create --name kloudchat --admin`) as "
                    "KLOUDLLM_APP_KEY, and keep the master key with the operator")
    if settings.litellm_app_key:
        return
    _, key = await settings_store.litellm_config()
    if key:
        log.info("KLOUDLLM_APP_KEY is unset; using the key saved in admin settings")
    else:
        log.warning("no KloudLLM application key (KLOUDLLM_APP_KEY unset, none saved in admin "
                    "settings) — model routes will report unavailable")


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("KloudChat api starting (env=%s, signup_mode=%s)", settings.env, settings.signup_mode)
    _refuse_placeholder_secrets()
    try:
        await bootstrap.seed_admin()
    except Exception as exc:  # noqa: BLE001 — a failed seed must not block startup
        log.warning("bootstrap admin not created: %s", exc)
    await _warn_without_litellm_key()
    if not settings_store.has_own_key():
        log.warning(
            "SECRET_KEY is unset — stored secrets are sealed with a key derived from "
            "JWT_SECRET; set KCHAT_SECRET_KEY"
        )
    else:
        try:
            async with SessionLocal() as db:
                moved = await settings_store.rotate_secrets(db)
            if moved:
                # count not logged: CodeQL treats it as secret material
                log.info("stored secrets re-sealed under SECRET_KEY")
        except Exception as exc:  # noqa: BLE001 — old rows still open with the old key
            log.warning("stored secrets were not re-sealed: %s", exc)
    # web push key pair: made once, before the first device subscribes
    try:
        await push_service.vapid_keys()
    except Exception as exc:  # noqa: BLE001 — made again on first use
        log.warning("web push keys not ready: %s", exc)
    # catalogue renames/hidden flags applied at deploy
    try:
        await starter.sync_catalog_at_startup(SessionLocal)
    except Exception as exc:  # noqa: BLE001 — the owner's next sign-in syncs it
        log.warning("catalogue not synced at startup: %s", exc)
    # templates are agents now: any left over are moved
    try:
        if moved := await user_template_service.move_to_agents(SessionLocal):
            log.info("%d templates moved to agents", moved)
    except Exception as exc:  # noqa: BLE001 — tried again at the next start
        log.warning("templates not moved to agents: %s", exc)
    # keys minted before the `local/` rename: allowlists pushed again, once
    resync = asyncio.create_task(_resync_allowlists())
    # 기본 제공 copies anyone lacks; background: servers may be slow to list tools
    defaults = asyncio.create_task(_provide_defaults())
    sweeper = asyncio.create_task(storage.watch())
    reader = asyncio.create_task(ocr_jobs.watch())
    # per-file digests of project material, by a strict-local model
    digester = asyncio.create_task(digest_jobs.watch())
    # audio/video understanding through the media worker
    watcher = asyncio.create_task(video_jobs.watch())
    # index deletes that failed, until they land
    unindexer = asyncio.create_task(index_cleanup.watch())
    key_usage = asyncio.create_task(api_key_usage.watch())
    # untouched blank documents the browser never got to drop
    blank_docs_task = asyncio.create_task(blank_docs.watch())
    # conversation retention, hourly
    retention = asyncio.create_task(governance.watch_retention())
    # audit trail seals and security alerts
    security_task = asyncio.create_task(security_alerts.watch())
    # cross-replica stop delivery; no extra connection for a single replica
    stop_listener = (
        asyncio.create_task(stop_signal.listen(sessions.claims.fire_stop_locally))
        if stop_signal.needed()
        else None
    )
    # one replica also samples the host and containers
    perf_task = asyncio.create_task(perf_collector.run()) if settings.perf_monitoring else None
    # a crash of this container left its turns claimed; free them now, not after the TTL
    await sessions.claims.free_claims_of_earlier_boots()
    _note_stop_signal()
    yield
    # running answers finish (or are stored as interrupted) before anything else stops
    await sessions.claims.drain_turns(settings.turn_drain_sec)
    # notices of the turns that just finished
    try:
        await asyncio.wait_for(push_service.drain(), timeout=10)
    except TimeoutError:
        pass
    defaults.cancel()
    resync.cancel()
    sweeper.cancel()
    reader.cancel()
    digester.cancel()
    watcher.cancel()
    unindexer.cancel()
    key_usage.cancel()
    blank_docs_task.cancel()
    retention.cancel()
    security_task.cancel()
    if stop_listener is not None:
        stop_listener.cancel()
    if perf_task is not None:
        perf_task.cancel()


app = FastAPI(
    title="KloudChat API",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.env == "dev" else None,
    redoc_url=None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,  # required for the refresh cookie
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)
# per-replica open streams and request durations
app.add_middleware(perf_live.LoadMiddleware)
# outermost: every answer, a 500 included, carries the id
app.add_middleware(RequestIdMiddleware)

app.include_router(auth.router, prefix=settings.api_prefix)
app.include_router(google_auth.router, prefix=settings.api_prefix)
app.include_router(branding.router, prefix=settings.api_prefix)
app.include_router(legal.router, prefix=settings.api_prefix)
app.include_router(announcements.router, prefix=settings.api_prefix)
# no API prefix: base URL for external tools
app.include_router(llm_audio.router)  # ahead of the proxy's catch-all
app.include_router(llm.router)
app.include_router(admin.router, prefix=settings.api_prefix)
app.include_router(security.router, prefix=settings.api_prefix)
app.include_router(models.router, prefix=settings.api_prefix)
app.include_router(sessions.router, prefix=settings.api_prefix)
app.include_router(context_usage.router, prefix=settings.api_prefix)
app.include_router(search.router, prefix=settings.api_prefix)
app.include_router(runs.router, prefix=settings.api_prefix)
app.include_router(pipelines.router, prefix=settings.api_prefix)
app.include_router(user_pipelines.router, prefix=settings.api_prefix)
app.include_router(user_templates.router, prefix=settings.api_prefix)
app.include_router(forms.router, prefix=settings.api_prefix)
app.include_router(hwp.router, prefix=settings.api_prefix)
app.include_router(docx.router, prefix=settings.api_prefix)
app.include_router(sheet.router, prefix=settings.api_prefix)
app.include_router(pptx.router, prefix=settings.api_prefix)
app.include_router(media.router, prefix=settings.api_prefix)
app.include_router(workspace.router, prefix=settings.api_prefix)
app.include_router(shelf.router, prefix=settings.api_prefix)
app.include_router(skill_files.router, prefix=settings.api_prefix)
app.include_router(connectors.router, prefix=settings.api_prefix)
app.include_router(usage.router, prefix=settings.api_prefix)
app.include_router(usage.me_router, prefix=settings.api_prefix)
app.include_router(keys.router, prefix=settings.api_prefix)
app.include_router(transcriptions.router, prefix=settings.api_prefix)
app.include_router(speak.router, prefix=settings.api_prefix)
app.include_router(shares.router, prefix=settings.api_prefix)
app.include_router(push.router, prefix=settings.api_prefix)
app.include_router(issues.router, prefix=settings.api_prefix)
app.include_router(perf.router, prefix=settings.api_prefix)
app.include_router(client_errors.router, prefix=settings.api_prefix)


@app.api_route(f"{settings.api_prefix}/health", methods=["GET", "HEAD"])
async def health():
    """KloudChat and LiteLLM status reported separately; HEAD for uptime probes."""
    return {
        "status": "ok",
        "litellm": "ok" if await litellm.health() else "unavailable",
    }
