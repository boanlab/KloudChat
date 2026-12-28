# Configuration

KloudChat is configured in two places, and the split matters:

| | Where | When it applies |
| --- | --- | --- |
| **Bootstrap** | `.env`, read by `docker compose` | At container start |
| **Runtime** | Admin screens, stored in `system_settings` | Immediately, no restart |

The rule for what goes where: **what the deployment needs lives in `.env`;
everything else is decided in the admin screen.** Addresses, ports, secrets,
the database, replicas, cookies and storage paths are deployment. Which model
does which job, whether models think, and policy such as a new account's
credits are product choices, stored in the database. See
[Deployment settings and product settings](#deployment-settings-and-product-settings)
for every setting's side.

Resolution order is **database → environment → code default**. The environment
is a working bootstrap so that a fresh deployment runs before anyone opens the
admin screen; anything an administrator saves afterwards takes precedence and
keeps taking precedence. Editing `.env` will not undo a value set in the UI.
For the product choices the environment is only the first-install seed: a
migration writes it into the database once, so from then on the `.env` line
does nothing and can be removed.

Most runtime values are cached in-process — they are read on every model call —
and the cache is invalidated on write. With more than one API replica, those
display and feature settings reach the others within the cache TTL. Two values
that can authorize external data movement deliberately bypass that rule:
governance is read fresh for every egress decision, and model-boundary metadata
is refreshed from LiteLLM before strict-local eligibility is trusted. If the
authoritative governance read fails, the chat and report/slides
send path return `503 governance_unavailable` before reading the
model catalogue, creating a message, issuing a key, charging credit or calling
an upstream model. A cached policy remains useful for display, but never
authorizes raw, masked or strict-local egress.

---

## Deployment settings and product settings

| Side | Settings | Why there |
| --- | --- | --- |
| Deployment | `JWT_SECRET`, `SECRET_KEY`, `KLOUDLLM_APP_KEY`, `TOOLS_GATEWAY_KEY`, `CODE_INTERPRETER_API_KEY`, `SCRAPER_API_KEY`, `BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD`, `BOOTSTRAP_ADMIN_NAME` | Secrets and keys. Never in a screen a browser can read; the app key can be replaced in **System settings › Proxy** but is never shown. |
| Deployment | `KLOUDLLM_BASE_URL`, `LITELLM_BASE_URL`, `TOOLS_BASE_URL`, `PRINT_BASE_URL`, `SEARXNG_URL`, `SCRAPER_URL`, `CODE_INTERPRETER_URL`, `DEEP_RESEARCH_URL`, `INDEX_URL`, `OCR_URL`, `GUIDE_BASE_URL`, `APP_BASE_URL` | Addresses of services this stack talks to. The gateway, LiteLLM, tool and mail-link addresses can also be overridden in **System** (they move without a redeploy); the environment is their boot value. |
| Deployment | `DATABASE_URL`, `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `API_REPLICAS`, `ENV`, `API_PREFIX` | Database and processes. |
| Deployment | `CORS_ORIGINS`, `COOKIE_SECURE`, `COOKIE_DOMAIN`, `REFRESH_COOKIE_NAME`, `KCHAT_TRUSTED_PROXIES`, `KCHAT_WEB_PORT`, `KCHAT_API_URL` | Network, proxy and cookie security: they depend on how the host is exposed. |
| Deployment | `FILE_STORAGE_DIR`, `MAX_UPLOAD_MB`, `STORAGE_RECLAIM_AT`, `GEOIP_DATABASE` | Storage paths and what the volume can hold (the upload limit must agree with the proxy's body limit). |
| Deployment | `JWT_ALGORITHM`, `ACCESS_TOKEN_TTL_MIN`, `REFRESH_TOKEN_TTL_DAYS`, `REFRESH_GRACE_SEC`, `LOGIN_MAX_FAILURES`, `LOGIN_LOCKOUT_MIN`, `ARGON2_TIME_COST`, `ARGON2_MEMORY_COST`, `ARGON2_PARALLELISM` | Sign-in mechanics, tuned to the host's CPU and the threat model, not a product choice. |
| Deployment | `CHAT_TIMEOUT_SEC`, `CHAT_STALL_SEC`, `TURN_DRAIN_SEC`, `COMPLEX_DOCUMENT_SLOTS`, `COMPLEX_DOCUMENT_WAIT_SEC`, `COMPLEX_DOCUMENT_CALL_SEC`, `TOOL_TIMEOUT_SEC`, `MAX_TOOL_HOPS`, `TITLE_TIMEOUT_SEC`, `AGENT_DRAFT_TIMEOUT_SEC`, `LITELLM_TIMEOUT_SEC`, `LITELLM_PROBE_TIMEOUT_SEC`, `AUTO_ROUTING_CLASSIFIER_TIMEOUT_SEC`, `FILE_CONTEXT_CHARS`, `DEFAULT_CONTEXT_WINDOW`, `WEB_SEARCH_RESULTS`, `WEB_SEARCH_SCRAPE` | Timeouts and per-turn load, set by how fast the GPU nodes and the search backend are. |
| Deployment | `SANDBOX_IN_BOUNDARY`, `SELF_HOSTED_THINKING_MODELS`, `OCR_VISION_MODEL`, `KNOWLEDGE_DIGEST_MODEL`, `SKILL_DRAFTS`, `TIMEZONE` | Facts about the infrastructure: whether the sandbox is inside the boundary, which served models think unless told not to, which served vision model reads pages best when the administrator picked **Auto**, which strict-local model writes the per-file digests of project material (only a strict-local one is ever used; empty: code digests only), whether this is an evaluation instance, the install's time zone. |
| Deployment | `CREDITS_PER_USD`, `LITELLM_BUDGET_HEADROOM` | Accounting constants (shown read-only under **System settings › Proxy**). |
| Deployment | `PERF_*` | Performance monitoring: mounts and thresholds of this host. |
| Product, seeded once | `DEFAULT_CHAT_MODEL`, `DEFAULT_REPORT_MODEL`, `DEFAULT_SLIDES_MODEL`, `DEFAULT_SHEET_MODEL`, `DEFAULT_IMAGE_MODEL`, `DEFAULT_AUDIO_MODEL`, `SELF_HOSTED_CHAT_THINKING`, `EXTERNAL_CHAT_THINKING` | **System settings › Model** (`models.*`, `thinking.*` in `system_settings`). The environment seeds a fresh install once. |
| Product, seeded once | `DEFAULT_MONTHLY_CREDITS` | **System settings › Sign-up** (`credits.default_monthly`). Seeded once the same way. |
| Product, environment as fallback | `ADAPTIVE_ROUTING_DEFAULT`, `ADAPTIVE_CLASSIFIER_MODEL_DEFAULT`, `ADAPTIVE_ECONOMY_MODELS_DEFAULT`, `ADAPTIVE_QUALITY_DEFAULT`, `ADAPTIVE_QUALITY_MODELS_DEFAULT`, `INTERNAL_DATA_STRICT_LOCAL_DEFAULT` | **System settings › Routing** and **System settings › Policy** (`governance` row). The environment only fills the row when it is first created. |
| Product, environment as fallback | `BRAND_NAME`, `SIGNUP_MODE`, `SMTP_HOST` … `SMTP_FROM` | **System settings › Branding / Signup / Mail**. A stored value wins; with none stored the environment applies. |
| Product, admin screen only | enabled surfaces, OCR on/off, reading mode, vision model, page limit, contact address, signup domains and verification, logo, governance policies | No environment variable. |

---

## Environment variables

These are consumed by `docker-compose.yml` and passed to the API container.
The variable names in `.env` are prefixed `KCHAT_`; the names the application
itself reads are in the second column.

### Required

| `.env` | Container | Notes |
| --- | --- | --- |
| `KCHAT_JWT_SECRET` | `JWT_SECRET` | Access token signing key. Generate with `openssl rand -hex 32`. Compose refuses to start without it. Rotating it invalidates every issued access token — the intended response to a suspected compromise. |
| `KCHAT_SECRET_KEY` | `SECRET_KEY` | Seals stored secrets: users' LiteLLM keys, issued API keys, connector credentials, secret system settings. Generate the same way. Empty falls back to a key derived from `JWT_SECRET` (logged as a warning at startup), so rotating the signing key would also make every stored secret unreadable. Once set, the API re-seals existing rows on its next start; rows sealed under the derived key still open until then. |

### Backend integration

| `.env` | Container | Default | Notes |
| --- | --- | --- | --- |
| `KLOUDLLM_BASE_URL` | `KLOUDLLM_BASE_URL` | — | The [KloudLLM](https://github.com/boanlab/KloudLLM) gateway. LiteLLM is derived as `<address>/litellm`. |
| `KLOUDLLM_APP_KEY` | `KLOUDLLM_APP_KEY` | — | KloudChat's KloudLLM application key, from `./scripts/manage.sh app create --name kloudchat --admin` in KloudLLM; it creates the per-person LiteLLM users, keys and budgets. **Never KloudLLM's master key**, which stays with its operator (the API ignores `LITELLM_MASTER_KEY` and warns at startup when it is set). Never leaves the API process and is not returned by any route, including admin routes. A value saved under **System settings › Proxy** wins. |
| `LITELLM_BASE_URL` | `LITELLM_BASE_URL` | derived | Only when LiteLLM is not at `<KLOUDLLM_BASE_URL>/litellm`. |
| `TOOLS_BASE_URL` | `TOOLS_BASE_URL` | — | The tools gateway of the `tools` profile ([tools.md](tools.md)): `http://tools-gateway:8080` when merged with this stack, `http://<tools-host>:8090` on another host. Setting it derives the six tool endpoints by appending paths. `/tools/index` is optional: without it, agent knowledge is searched lexically. `/tools/ocr` is optional: without it, scanned PDF pages are not read (document photos still are, by a strict-local vision model, when one is chosen). |
| `TOOLS_GATEWAY_KEY` | `TOOLS_GATEWAY_KEY` | — | Shared secret the tools gateway requires on every `/tools/*` request, sent as `X-Tools-Key`. The same variable configures the gateway when the tools run from this `.env`. Generate with `openssl rand -hex 32`. Attached only to requests under a configured tool address (see below); blank sends nothing and the gateway answers 401. |
| `SEARXNG_URL`, `SCRAPER_URL`, `CODE_INTERPRETER_URL`, `DEEP_RESEARCH_URL`, `INDEX_URL`, `OCR_URL` | same | — | Per-tool addresses, used when a tool is not behind the tools gateway (they map to search, fetch, exec, research, index and ocr). A saved address in **System settings › Features › Integrations › Tools gateway** wins. Set them on the `api` service; compose does not pass them from `.env`. |
| `SCRAPER_API_KEY`, `CODE_INTERPRETER_API_KEY` | same | `internal-shim-noauth`, — | Bearer keys for the fetch and exec backends when they are not behind the tools gateway. |
| `KCHAT_PRINT_BASE_URL` | `PRINT_BASE_URL` | `http://kloudchat-print:8200` | The printer — a headless browser that turns a finished document into a PDF that looks like the screen. Compose runs one, on a network with no route out. Blank turns it off: exports still produce a PDF, drawn by the structural renderer, carrying the words without the template's own layout. |

The two gateways give these paths:

```
<KLOUDLLM_BASE_URL>/litellm      models, embeddings, rerank, speech (/v1/audio/*), pictures (/images/*)
<TOOLS_BASE_URL>/tools/search    web search
<TOOLS_BASE_URL>/tools/fetch     document fetch
<TOOLS_BASE_URL>/tools/exec      code execution
<TOOLS_BASE_URL>/tools/research  deep research (MCP)
<TOOLS_BASE_URL>/tools/index     retrieval index for agent knowledge and chat uploads
<TOOLS_BASE_URL>/tools/ocr       text from scanned pages (ocr-shim); `OCR_URL` without the gateway
```

Speech-to-text is not a tool: transcripts come from KloudLLM's
`/v1/audio/transcriptions` with `STT_MODEL` (`local/whisper-large-v3`) under the
app key.

Scanned pages are read in the background (`services/ocr_jobs.py`): the engine
first, and pages it is unsure of or that hold a ruled table again by a vision
model. That model is chosen in the admin screen (**System settings › Features › Text recognition (OCR)**) and must be a `local/` model that
declares vision; right before each page is sent it is checked to be served, and it is always called with no twin
fallback, so the page never leaves.

A feature with no address drops out of the tool list. It does not break
anything else.

#### Tools gateway key

The tools gateway (`tools-gateway`, [tools.md](tools.md)) refuses `/tools/*`
with `401 {"error":"unauthorized"}` unless the request carries
`X-Tools-Key: <TOOLS_GATEWAY_KEY>`; `/health` stays open. KloudLLM's `/litellm/*`
is authenticated by LiteLLM itself and never gets this key.

The API attaches the key in one place, `services/tools_gateway.py`: every
client that talks to a tool backend (web search, document fetch, code
execution, the deep-research MCP connector, the retrieval index, the OCR
engine, and the admin screen's connection test) is built by
`tools_gateway.client()`, whose request hook adds the header only when the
request URL lies under one of the six tool addresses in effect (same scheme,
host, port and path prefix) and strips it otherwise — so it never reaches a
fetched page, a user's own MCP server or a redirect target. The MCP client is
narrower still: it sends the key only to the deep-research address. The `youtube`
catalogue connector, a stdio process that calls speech-to-text itself, gets no
tools key: its `WHISPER_URL` is the LiteLLM address and its `WHISPER_API_KEY` a
LiteLLM key the API mints from the app key and limits to `STT_MODEL`
(`litellm.stt_key()`, stored sealed). The admin screen's connection test reports a 401 from
the gateway as a key mismatch.

Where it is set:

| Repository | File | Variable |
| --- | --- | --- |
| KloudChat | `.env` | `TOOLS_GATEWAY_KEY` (compose passes it to the API) |
| Tools host | `.env` | `TOOLS_GATEWAY_KEY` (`docker-compose.tools.yml` passes it to the gateway; the same file when the tools run beside KloudChat) |

Rotation (brief 401s on tool calls between steps 3 and 4 are expected; run
it when nobody is mid-turn):

1. `openssl rand -hex 32` → the new key.
2. Write it to the `.env` file(s).
3. Recreate the API so it sends the new key: `docker compose up -d api`.
4. Recreate only the tools gateway:
   `docker compose -f docker-compose.tools.yml --profile tools up -d --no-deps --force-recreate tools-gateway`
   (add `-f docker-compose.yml` first when the tools run beside KloudChat).
5. Check: **System settings › Features › Integrations › Tools gateway** → test each tool, or
   `curl -s -o /dev/null -w '%{http_code}' -H "X-Tools-Key: $KEY" <TOOLS_BASE_URL>/tools/search/healthz`
   (200) and the same without the header (401).

### Accounts and policy

| `.env` | Container | Default | Notes |
| --- | --- | --- | --- |
| `KCHAT_ADMIN_EMAIL` | `BOOTSTRAP_ADMIN_EMAIL` | — | Applied only when the database has no accounts at all. Blank means the first signup becomes administrator. |
| `KCHAT_ADMIN_PASSWORD` | `BOOTSTRAP_ADMIN_PASSWORD` | — | Set both to create an administrator on first boot. Never commit a value — this file is published. |
| — | `BOOTSTRAP_ADMIN_NAME` | `관리자` | Display name of that administrator. |
| `KCHAT_SIGNUP_MODE` | `SIGNUP_MODE` | `approval` | `open` (active immediately), `approval` (admin approves), `closed` (signup disabled). |
| `KCHAT_DEFAULT_MONTHLY_CREDITS` | `DEFAULT_MONTHLY_CREDITS` | `500000` | First-install seed of **System settings › Sign-up › Monthly credits for new accounts**, which then decides. Assigned at approval unless the administrator overrides it. 1 credit = $0.00001, so 500,000 ≈ $5/month. |
| `KCHAT_DEFAULT_CHAT_MODEL` | `DEFAULT_CHAT_MODEL` | `local/qwen3.8-flash` | First-install seed of **System settings › Model › Default chat model** (as are the four rows below). Absent from the catalogue (or outside an account's allowlist) → the first allowed chat model in catalogue order; price never picks a default. |
| `KCHAT_DEFAULT_REPORT_MODEL` / `KCHAT_DEFAULT_SLIDES_MODEL` | `DEFAULT_REPORT_MODEL` / `DEFAULT_SLIDES_MODEL` | `local/qwen3.8-27b` | Per-surface defaults for Report and Slides; documents keep the larger model while chat uses the faster one. Empty falls back to the chat default. |
| `KCHAT_DEFAULT_SHEET_MODEL` | `DEFAULT_SHEET_MODEL` | empty | Default model of the Sheet surface; empty follows the chat default. A new sheet conversation starts on Super Agent unless a model is picked (**System settings › Routing** sets the start mode). |
| `KCHAT_DEFAULT_IMAGE_MODEL` | `DEFAULT_IMAGE_MODEL` | `bytedance-seed/seedream-5-0-flash` | Default picture model, for the image surface and for pictures in reports and decks. The picture models are whatever the gateway's catalogue lists; one that does not honour an aspect ratio is offered square only (`imagegen.aspects_for`). Absent from the catalogue → pictures are unavailable until an administrator picks one (`409 default_image_model_unset`); outside an account's allowlist → the first picture model it may use. A strict-local conversation never uses it: see [Governance](#governance-system-settings--policy-adminsystempolicy). |
| `KCHAT_DEFAULT_AUDIO_MODEL` | `DEFAULT_AUDIO_MODEL` | `local/qwen3-tts` | The Audio surface's default. Absent from the catalogue → audio is unavailable until an administrator picks one (`409 default_audio_model_unset`). |

### Super Agent and Auto

Super Agent has no switch: the model picker always lists **Super Agent** and **Super Agent
(strict-local)** first on chat, report, sheet and slides, and a new conversation there starts on
the surface's default from **System settings › Model** (see [Model](#model)). An entry whose class
table has no model an account may use is shown as unavailable only while a conversation is
on it; a new conversation then starts on the surface's model. **System settings › Routing** holds its
classifier (`adaptive_classifier_model_id`, a live zero-cost strict-local model) and the
class table (`super_agent_rules`, the admin's changes to `super_agent.DEFAULT_RULES`; see
docs/architecture.md, "Super Agent"). A `super` pick must be a chat model the gateway
serves; a `super_strict` pick must be strict-local. The API setting
`api_super_agent_enabled` (**System settings › Features**, on unless set to `0`) lists the
`kloudchat/super-agent` model ids on the `/llm` proxy.

The two Auto lanes (`adaptive_routing_enabled`, `adaptive_economy_model_ids`,
`adaptive_quality_enabled`, `adaptive_quality_model_ids`) are accepted by the API but not
offered in the picker:

- **Auto · Save credits** (cost) sends a turn classified as low-complexity to one of
  one to three ordered economy models: cheaper than the chosen model on known
  prices, with a stated context window and a boundary
  no wider than the chosen model's.
- **Auto · Favour quality** (quality) sends a turn classified as high-complexity to one
  of one to three ordered upgrade models. An upgrade never widens the data
  boundary of the chosen model and keeps the turn's tools.

Run information is declared by the gateway and is optional everywhere. `GET /models` adds
`runInfo` to a model when the gateway declares any of `model_info.kloudllm_quantization`,
`kloudllm_kv_cache`, `kloudllm_engine` (self-hosted: the weights' quantization, the KV-cache dtype,
the serving engine and version), `kloudllm_provider_pinned`, `kloudllm_zdr` and `kloudllm_run_policy`
(external: the pinned provider and its quantization, ZDR, and the policy that applies:
`open_weight_strict` for disclosed-quantization ZDR endpoints, `zdr_only`). A client that does
not know the field ignores it, and a model that declares nothing has `runInfo: null`. The
picker shows one chip at most and the rest behind a pressed ⓘ. Each assistant message records
`routing.runInfo`: the model that answered, the provider the gateway reported for the call
(OpenRouter's `provider` field, carried through LiteLLM's stream by the gateway), whether a fallback answered, the declared facts of that model, and
the call settings the app sent (temperature, top_p, seed, max_tokens, reasoning effort, and a
short hash of the system prompt, never its text). It is public to whoever can read the
message and lives in the message's routing JSON.

A model's boundary comes from its name and the catalogue's
`model_info.kloudllm_openrouter_twin`. KloudLLM serves only `local/<id>` models
and never forwards one outside; each OpenRouter twin is a visible model of its
own. A `local/` model whose row names a twin is `hybrid` — KloudChat itself
may hand a chat turn to the twin when KloudLLM answers `429 local_saturated` —
a `local/` model without one is `self_hosted` and strict local, and any other
model is `external`. Strict local (the data boundary) is a `local/` model with
that fallback off: the strict column, a conversation switched to 내부 전용
(internal only), a turn the policy keeps inside, a `strict-local/` name on `/llm/v1`, and shelf,
OCR, speech and image calls use it that way. `unknown` models are never economy candidates; a
`hybrid` one qualifies only under a `hybrid` or `external` chosen model, an
`external` one only under an `external` chosen model.

Auto is an explicit, per-conversation choice. The selected real model remains
the reference model and a new conversation starts in manual mode. In chat, a
turn with attachments, forced web search, selected skills, a starting
template, an agent or a project keeps the chosen model, as does a turn that
requires calculation on the cost lane. A classifier outage or uncertain
verdict keeps the chosen model. Classification reads the complete
answer-visible message envelope and tool definitions; if that payload exceeds
80,000 characters, Auto keeps the chosen model instead of truncating context.
A cost-routed answer runs without tools and with LiteLLM fallback disabled, so
a later tool result cannot overflow the smaller context window and an error is
shown instead of silently retrying the premium model.

### Transport

| `.env` | Container | Default | Notes |
| --- | --- | --- | --- |
| `KCHAT_COOKIE_SECURE` | `COOKIE_SECURE` | `false` | **Set to `true` behind TLS.** The refresh cookie is httpOnly; over plain HTTP it is readable on the wire. Also switches `SameSite` from `Lax` to `None`. |
| — | `REFRESH_COOKIE_NAME`, `COOKIE_DOMAIN` | `kchat_refresh`, unset | Name and `Domain` attribute of the refresh cookie. |
| `KCHAT_CORS_ORIGINS` | `CORS_ORIGINS` | `["http://localhost:5173"]` | JSON array of exact origins. Credentialed requests make a wildcard impossible. |
| `KCHAT_WEB_PORT` | — | `5173` | Host port for the web container. |
| `KCHAT_API_URL` | `KCHAT_API_URL` | `http://api:8100` | nginx upstream, resolved at run time so the API can move hosts without an image rebuild. `api` is the compose service name, not a fixed container: nginx re-resolves it on every request (`resolver 127.0.0.11`), so it reaches every `api` replica. |
| `KCHAT_MAX_UPLOAD_MB` | `MAX_UPLOAD_MB` (api), `KCHAT_MAX_UPLOAD_MB` (web) | `200` | One file's ceiling, in MB, for the API and the web container's nginx alike. |
| `KCHAT_MAX_VIDEO_UPLOAD_MB` | `MAX_VIDEO_UPLOAD_MB` | `500` | One audio/video file's ceiling. Such files go up in pieces, so nginx's body limit does not grow with it. `/auth/config` reports it as `upload.maxMediaMb`. |
| `KCHAT_UPLOAD_PIECE_MB` | `UPLOAD_PIECE_MB` | `8` | One piece of a pieced upload; never above `MAX_UPLOAD_MB`. |
| `KCHAT_BUILD_VERSION` | — (web build argument) | build time | Names the web bundle. It is written to `/version.json`, which open pages poll on focus and every ten minutes to offer a reload after a deploy. |
| `KCHAT_API_REPLICAS` | `API_REPLICAS` | `1` | `api` instances. Migrations run once in the one-shot `migrate` container first, so replicas booting together never race `alembic upgrade head`. The `api` service publishes no host port — reach the API through the web container (`curl localhost:5173/api/health`) or one instance with `docker compose exec api sh`. The stop button's cancellation signal is per-process (`_STOPPING` in `app/routers/sessions.py`); above one replica each process also broadcasts and listens for it over Postgres `NOTIFY` (`services/stop_signal.py`), so a stop request reaches whichever instance is actually streaming. At `1` the broadcast is skipped and no listener connection is held open. |

### Video understanding

| `.env` | Container | Default | Notes |
| --- | --- | --- | --- |
| `KCHAT_MEDIA_URL` | `MEDIA_URL` (api) | `http://kloudchat-media:8300` | The media worker. Blank: audio/video are transcribed whole at upload (Whisper's 25 MB), no frames, no timestamps. |
| `KCHAT_VIDEO_MAX_MINUTES` | `VIDEO_MAX_MINUTES` (api) | `240` | Longest audio/video read; longer ones are refused before upload. Keep `KCHAT_MEDIA_MAX_SECONDS` (worker) at or above it. |
| `KCHAT_VIDEO_FRAMES_PER_MINUTE` | `VIDEO_FRAMES_PER_MINUTE` (api) | `4` | Keyframes read per minute of video (after near-duplicates are dropped). |
| `KCHAT_VIDEO_MAX_FRAMES` | `VIDEO_MAX_FRAMES` (api) | `120` | Keyframes read per video at most; a longer video's frames are thinned evenly. |
| — | `VIDEO_VISION_PARALLEL` (api) | `4` | Frames read at once by the vision model. |
| `KCHAT_MEDIA_JOBS` | `MEDIA_JOBS` (media) | `2` | ffmpeg runs at once in the worker. |
| `KCHAT_MEDIA_THREADS` | `MEDIA_THREADS` (media) | `2` | Threads per ffmpeg run. |
| `KCHAT_MEDIA_MAX_SECONDS` | `MEDIA_MAX_SECONDS` (media) | `14400` | The worker's own ceiling on a video's length. |
| — | `MEDIA_SCAN_PARALLEL` (media) | `4` | Decoders side by side when looking for changes. |
| — | `MEDIA_KEYFRAME_MIN_HEIGHT` / `MEDIA_KEYFRAME_MAX_GAP` (media) | `900` / `6` | A picture at least this tall whose keyframes come at least every this many seconds is read at its keyframes only (about a third of a full decode at 1080p); a slide shown for less than the gap may be missed. |
| `KCHAT_MEDIA_CPUS` / `KCHAT_MEDIA_MEMORY` | — (compose) | `4` / `2g` | The worker container's CPU and memory caps. |

Which vision model reads frames is the OCR one (System settings › Features › Text from scans): only a
strict-local model with vision is ever sent a frame.

### Database

| `.env` | Container | Default |
| --- | --- | --- |
| `KCHAT_DB_USER` | part of `DATABASE_URL` | `kchat` |
| `KCHAT_DB_PASSWORD` | part of `DATABASE_URL` | `kchat` |
| `KCHAT_DB_BIND` | host address Postgres is published on (port 5433) | `127.0.0.1` |
| `KCHAT_DB_POOL_SIZE` | `DB_POOL_SIZE` | `10` |
| `KCHAT_DB_MAX_OVERFLOW` | `DB_MAX_OVERFLOW` | `20` |

Postgres is published on host port **5433** because 5432 is commonly already
taken by a vector database on the same host. Change both credentials before
exposing the port beyond the compose network.

Each `api` replica runs one uvicorn process, so `DB_POOL_SIZE +
DB_MAX_OVERFLOW` is that replica's database budget. Postgres's own
`max_connections` (100 by default) is the ceiling across every replica
sharing the database: replicas × (pool + overflow), plus one listener
connection per replica above one, must stay under it.

### Advanced

Not exposed in `.env.example`; set them directly on the `api` service in
`docker-compose.yml` when you need to. Defaults live in
[`apps/api/app/core/config.py`](../apps/api/app/core/config.py).

Some of them compose already passes through from `.env`: `ENV` as
`KCHAT_ENV`, `TIMEZONE` as `KCHAT_TIMEZONE`, `GEOIP_DATABASE` as
`KCHAT_GEOIP_DATABASE`, `SELF_HOSTED_THINKING_MODELS` as
`KCHAT_SELF_HOSTED_THINKING_MODELS`, and the two thinking switches (first-install seeds, in
`x-first-install-seeds`, which both `migrate` and `api` receive). The others take
effect only when added to the `api` service's `environment:`.

| Variable | Default | Notes |
| --- | --- | --- |
| `ENV` | `dev` | `prod` disables `/docs`. Set through `KCHAT_ENV`. |
| `ACCESS_TOKEN_TTL_MIN` | `15` | |
| `REFRESH_TOKEN_TTL_DAYS` | `30` | |
| `LOGIN_MAX_FAILURES` | `5` | Failed sign-ins in a row, on one address, before it is locked. Counted from the audit log, so no extra table; a success ends the run. Unknown addresses are locked the same way so the response does not say which exist. |
| `LOGIN_LOCKOUT_MIN` | `15` | How long a locked address refuses sign-in, measured from the last failure. Attempts while locked are logged as `locked` and neither verify the password nor extend the lock. |
| `REFRESH_GRACE_SEC` | `15` | Window in which a just-rotated refresh token may be replayed without being treated as theft. Two tabs restoring a session at once send the same cookie; without the leeway, the loser is logged out of everything. |
| `CHAT_TIMEOUT_SEC` | `900` | A tool-using turn on a large local model runs for minutes. |
| `CHAT_STALL_SEC` | `180` | The longest gap allowed between two chunks of a streamed model reply; a stream that stops sending is given up here instead of at `CHAT_TIMEOUT_SEC`. Time to the first token counts, so keep it above a long prompt's prefill. |
| `TURN_DRAIN_SEC` | `120` | At shutdown, how long answers in progress may still finish, counted from SIGTERM; the rest are stored as interrupted and their conversations freed. Keep it, plus about 20 s, under the container's `stop_grace_period` (150 s in `docker-compose.yml`) and in step with uvicorn's `--timeout-graceful-shutdown`. |
| `COMPLEX_DOCUMENT_SLOTS` | `0` | How many complex document turns (Super Agent's `complex_document` row: a form followed, many source files, a chart or paper-figure deck, a long source) may run at once on a self-hosted model, across all API replicas (Postgres advisory locks). `0` (the default) is no cap. Set it when the row names a slow self-hosted model that chat shares (a single server with few sequences). |
| `COMPLEX_DOCUMENT_WAIT_SEC` | `120` | How long such a turn waits in line (「대기 중 · n번째」) before the `document` row's model writes it instead. |
| `DOCUMENT_SECTION_CONCURRENCY` | `4` | How many sections of a long report are written at the same time (at least 1). A higher value stops helping once the model node is saturated by several people writing at once. |
| `COMPLEX_DOCUMENT_CALL_SEC` | `480` | How long one whole-answer call of a report or deck on the complex row's model may take before the `document` row's model is asked instead. |
| `DOCUMENT_HARD_SHARE` / `DOCUMENT_DECK_HARD_SHARE` | `0.5` / `0.3` | The most a report's sections, or a deck's content slides, the upper model may write; the writer keeps the rest. A deck's charts carry its numbers, so fewer slides need the upper model. |
| `DOCUMENT_UPPER_CALLS` | `3` | Upper-model calls of a deck's hard and repair stages; a deck needing more has the rest done by the writer. |
| `TOOL_TIMEOUT_SEC` | `300` | Per-tool ceiling. `MAX_TOOL_HOPS` is what bounds the turn. |
| `RESEARCH_TIMEOUT_SEC` | `1800` | Deep-research modes that take 5 to 30 minutes (`detailed_research`, `generate_report`). |
| `MAX_TOOL_HOPS` | `8` | Model↔tool round trips per turn; past eight a model is usually in a retry loop. The last hop runs without tools so the turn still ends in an answer. |
| `MAX_UPLOAD_MB` | `200` | Exists so one upload cannot fill the disk. Set it as `KCHAT_MAX_UPLOAD_MB` in `.env`: compose hands that one value to the API and to `web`, whose nginx allows a request body 16 MB larger (multipart wrapping; computed at container start by `kchat-body-size.envsh`). `/auth/config` reports it as `upload.maxMb`, and the web app refuses a larger file before sending it. A proxy in front needs the same room — see the deployment guide. |
| `STORAGE_RECLAIM_AT` | `0.8` | Disk fill (used ÷ total) past which the files of deleted accounts are removed, oldest first, until the volume is back under it. Checked every 30 minutes and from the admin usage screen's **Clean up files** button. `0` disables the sweep. Living accounts are never touched. |
| `BLANK_DOC_SWEEP_HOURS` | `6` | Hours after which an untouched blank office document (HWP, Word, PowerPoint or Excel started with "start blank", never edited, no message, file or share in its conversation) is deleted together with its empty conversation, for browsers that closed before the screen's own drop reached the server. A reload, a closed tab or a phone sent to the background does not ask for the drop (they cannot be told apart in the browser), so this sweep is what clears them. Checked every 30 minutes; a document a tab pinged within the last three minutes, and documents in a project, are left alone. `0` disables the sweep. |
| `FILE_CONTEXT_CHARS` | `24000` | Floor for the characters of attached text carried per turn before excerpting. A model gets 35 % of its context window (about 2.5 characters a token, capped at 150,000) — its own window, or `DEFAULT_CONTEXT_WINDOW` when the catalogue does not state one — so a sixteen-page paper reaches a 128k-token model whole. |
| `KNOWLEDGE_MODELS` | — | The knowledge shelf's model per output kind, as JSON over the table in `services/shelf_models.py` (e.g. `{"quiz": {"strictModel": "local/qwen3.8-27b", "effort": "none"}}`): `strictModel` where internal material must stay inside, `model` where it may leave, `effort` `none` or `high`. Empty keeps the evaluated defaults. |
| `KNOWLEDGE_CONCURRENCY` | `2` | Knowledge-shelf model calls in flight at once per API replica (source guides, studio outputs, their checks). The self-hosted models serve conversations on the same nodes. |
| `DEFAULT_CONTEXT_WINDOW` | `131072` | The window (tokens) a chat is fitted to when the model's own is unknown — most hosted models, whose LiteLLM metadata carries no `max_input_tokens`. Longer conversations are cut and summarised instead of resent whole every turn. A model's real window goes in `MODEL_OVERRIDES` as `context_window`. |
| `CREDITS_PER_USD` | `100000` | The single exchange rate. Adjust this when provider prices move, rather than re-cutting everyone's allowance. |
| `LITELLM_BUDGET_HEADROOM` | `0.2` | How far above the KloudChat allowance the proxy-side budget sits. A backstop that sits exactly on the limit fires first, blocking someone with a number no screen shows them. |
| `ARGON2_TIME_COST` / `ARGON2_MEMORY_COST` / `ARGON2_PARALLELISM` | `3` / `65536` / `4` | `memory_cost` is in KiB. |
| `ADAPTIVE_CLASSIFIER_MODEL_DEFAULT` | `local/qwen3.8-flash` | The Auto classifier of a fresh governance row; once an administrator saves **System settings › Routing**, the saved value wins. |
| `WEB_SEARCH_RESULTS` / `WEB_SEARCH_SCRAPE` | `5` / `3` | Each scrape is a page fetch; this trades answer quality against turn latency. |
| `APP_BASE_URL` | — | Origin used to build password reset links. Never taken from the request `Host`, which is attacker-controlled. |
| `TIMEZONE` | `Asia/Seoul` | IANA name. The service time zone: the date given to the model on every turn, the monthly credit refill (the 1st at its midnight), the daily usage bars, and every date the web app prints or groups by (sent to the browser in `/auth/config`, whatever the browser's own zone). Every timestamp in the database stays UTC. Set through `KCHAT_TIMEZONE`. |
| `GEOIP_DATABASE` | — | Path to a MaxMind GeoLite2 City `.mmdb`. Empty disables region lookup; see [Where an address is](#where-an-address-is). Set through `KCHAT_GEOIP_DATABASE`. |
| `AGENT_DRAFT_TIMEOUT_SEC` | `45` | Drafting an agent from a description or a skill. |
| `TITLE_TIMEOUT_SEC` | `20` | Naming a conversation and extracting memories. Both are best effort, so this is short: a title that takes longer than the turn did is not worth waiting for. |
| `LITELLM_TIMEOUT_SEC` / `LITELLM_PROBE_TIMEOUT_SEC` | `20` / `4` | The master-key client — provisioning a user, issuing a key, listing the catalogue — and the probe behind the admin connection test. **Not the model call**, which is `CHAT_TIMEOUT_SEC` above; raising this one will not help a generation that is being cut off. |
| `AUTO_ROUTING_CLASSIFIER_TIMEOUT_SEC` | `8` | Auto's classification call. On timeout the quality model answers. |
| `FILE_STORAGE_DIR` | `/srv/data/files` | Where uploads and generated media are written. Mount it, or a container rebuild loses every picture. |
| `SELF_HOSTED_CHAT_THINKING` | `false` | First-install seed of **System settings › Model**'s thinking switch. Whether self-hosted chat models may think before answering. Off sends `enable_thinking: false` to the models named below. Set through `KCHAT_SELF_HOSTED_CHAT_THINKING`. |
| `SELF_HOSTED_THINKING_MODELS` | `qwen3.8-flash` | Comma-separated name fragments of self-hosted models that think unless told not to. Set through `KCHAT_SELF_HOSTED_THINKING_MODELS`. |
| `SELF_HOSTED_THINKING_BUDGET_LOW`, `SELF_HOSTED_THINKING_BUDGET_HIGH` | `500`, `2000` | The thinking-token cap (`thinking_token_budget`, passed through the gateway to vLLM) sent with `enable_thinking: true` to those models when the routed effort is `low`, or `high` and deeper. Without a cap a thinking call can run many times longer. `0` sends no cap. Models that do not think by default are unaffected. |
| `SELF_HOSTED_PRESENCE_PENALTY_MODELS` / `SELF_HOSTED_PRESENCE_PENALTY` | `qwen3.8-27b` / `1.0` | Comma-separated name fragments of self-hosted models that are sent this `presence_penalty`. |
| `SELF_HOSTED_PROMPT_CACHE_ORDER` | `false` | Whether self-hosted writers get the cache-ordered system prompt (fixed blocks first, architecture § Prompt caching) that external models always get. Turn it on only when the vLLM serving them has prefix caching on; with it off the order buys nothing. |
| `CONNECTOR_TOOLS_EAGER_MAX` | `6` | A connector with more enabled tools than this sends them to the model by name only, with a `load_tools` step that brings the schemas it asks for (architecture § Prompt caching); fewer go out whole every hop. |
| `SELF_HOSTED_DEFER_CONNECTOR_TOOLS` | `false` | Whether self-hosted writers get that by-name list too. |
| `EXTERNAL_CHAT_THINKING` | `false` | First-install seed, as above. The same for external chat models; off sends OpenRouter's `reasoning` switch. Set through `KCHAT_EXTERNAL_CHAT_THINKING`. |
| `INTERNAL_DATA_STRICT_LOCAL_DEFAULT` | `true` | Default of the governance switch that keeps turns carrying internal material (attachments, project files, memories) on strict-local models. The admin screen's value wins once saved. Compose reads it under this name, without the `KCHAT_` prefix. |
| `ADAPTIVE_ROUTING_DEFAULT` / `ADAPTIVE_QUALITY_DEFAULT` | `true` / `true` | Initial value of the two Auto lane switches in a fresh governance row. |
| `ADAPTIVE_ECONOMY_MODELS_DEFAULT` / `ADAPTIVE_QUALITY_MODELS_DEFAULT` | `local/qwen3.8-flash` / `deepseek/deepseek-v4.1-flash,z-ai/glm-5.3-flash` | Initial model lists of those lanes (comma-separated). |
| `OCR_VISION_MODEL` | `local/qwen3.8-flash` | The vision model used when **Text from scans** is set to **Auto**. |
| `KNOWLEDGE_DIGEST_MODEL` | `local/qwen3.8-flash` | Writes the per-file digests of project material. Only a `local/` model is used, never its twin; empty gives code digests only. |
| `SANDBOX_IN_BOUNDARY` | `true` | Whether the code sandbox counts as inside the data boundary, so that strict-local turns are offered code execution. Keep `true` only when the sandbox has no network. |
| `SKILL_DRAFTS` | `false` | Seeds skills with `status: draft` (administrator-private, runnable). Off: neither. |
| `GUIDE_BASE_URL` | `https://boanlab.github.io/KloudChat` | Base address of the user guide that in-app help links to. |
| `VAPID_PRIVATE_KEY` / `VAPID_PUBLIC_KEY` / `VAPID_SUBJECT` | — | Web push key pair, passed from `KCHAT_VAPID_*`. Empty: the API generates a pair on first start and keeps it sealed in the database. The subject (`mailto:` or `https:`) is the contact push services see; empty uses the contact address of the admin settings. |
| `PUSH_PER_MINUTE` / `PUSH_BACKOFF_SEC` / `PUSH_EXTRA_HOSTS` | `6` / `1.0` / `[]` | Notices per user per minute (all devices together), the first retry wait (doubles per attempt), and push-service hosts allowed besides the browsers' own. |
| `API_REPLICAS` / `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | `1` / `10` / `20` | Set through `KCHAT_API_REPLICAS`, `KCHAT_DB_POOL_SIZE`, `KCHAT_DB_MAX_OVERFLOW` (above). |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM` | —, `587`, `starttls`, —, —, — | Seed values for **System settings › Email**; the admin screen wins. |
| `BRAND_NAME` | `KloudChat` | Service name when **System settings › Branding** has none stored. |
| `PERF_*` | | See [Performance monitoring](#performance-monitoring). |

---

### Performance monitoring

The admin **Performance** page (`/admin/performance`) reads `metric_samples`,
written once a minute: every `api` replica writes its own open streams, running
turns and request durations, and one replica (holding a Postgres advisory
lock) also reads the host and LiteLLM's request log, folds
minute rows into 10-minute rows after `PERF_RAW_HOURS` and deletes rows older
than `PERF_RETENTION_DAYS`. Set these on the `api` service like the variables
above.

| Variable | Default | Notes |
| --- | --- | --- |
| `PERF_MONITORING` | `true` | Off: nothing is collected. |
| `PERF_RAW_HOURS`, `PERF_RETENTION_DAYS` | `48`, `30` | How long one-minute rows are kept before folding into 10-minute rows, and when rows are deleted. |
| `PERF_HOST_PROC`, `PERF_HOST_CGROUP` | `/host/proc`, `/host/cgroup` | The host's `/proc` and `/sys/fs/cgroup`, mounted read-only in `docker-compose.yml`. Without them the page has no host or container figures. Containers are named from their processes (command line, process names, bind-mount sources) and from `PERF_DNS_NAMES`; there is no docker socket. |
| `PERF_DNS_NAMES` | `web,db,print,kloudchat-web,kloudchat-db,kloudchat-print` | Container names resolved to addresses to label containers. |
| `PERF_DISKS` | `data=/srv/data/files,docker=/` | `label=path` pairs whose filesystems are reported. |
| `PERF_MODEL_LOGS` | `true` | Per-model calls, tokens, latency and errors from LiteLLM `/spend/logs/v2` (the app key; no prompts or responses are read). |
| `PERF_API_CPU_MAX` | `80` | Percent of one core per api replica, sustained for `PERF_API_CPU_SUSTAIN_MIN` (15): the "consider adding an api replica" verdict. |
| `PERF_MEM_MAX`, `PERF_DISK_WARN`, `PERF_DISK_CRITICAL`, `PERF_ERROR_RATE_MAX` | `90`, `85`, `95`, `5` | Host memory, disk and model error-rate verdicts, sustained for `PERF_SUSTAIN_MIN` (10). |

`GET /api/admin/perf/metrics` (an admin's bearer token) returns the latest
value of every series in the Prometheus text format, for Grafana.

## Behind a reverse proxy

The web container serves the app and proxies `/api/`. When something else
answers the internet in front of it — the usual arrangement — two things have
to line up or every audit row, share visit and access log line records the proxy
instead of the person.

**The proxy in front must send the header.** nginx:

```nginx
proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
proxy_set_header X-Forwarded-Proto $scheme;
proxy_set_header Host $host;
```

Nothing on the KloudChat side can invent an address that was never sent.

**The web container must be told which hops to believe.** It resolves the
client from `X-Forwarded-For` for trusted hops only, and ignores the header
from anywhere else — which is what stops a client from naming its own address.
`KCHAT_TRUSTED_PROXIES` is the trusted set, one `set_real_ip_from` directive
per entry:

| `.env` | Default |
| --- | --- |
| `KCHAT_TRUSTED_PROXIES` | the private ranges plus loopback |

The default suits a proxy on the same host or Docker network. **Narrow it
wherever the web port is reachable by anyone else** — every address in the set
can name itself anything:

```
KCHAT_TRUSTED_PROXIES="set_real_ip_from 10.1.2.3;"
```

Also set `KCHAT_COOKIE_SECURE=true` behind TLS.

### Where an address is

Three screens show a region beside an address: the visits on a shared link, an
account's own access log, and the admin audit trail.

The lookup is **offline only**. Resolving addresses through a third-party
service would send every visitor's address off the instance, so KloudChat reads
a MaxMind DB file from disk or says nothing:

1. Download `GeoLite2-City.mmdb` (free, needs a MaxMind account).
2. Mount it into the API container.
3. Set `GEOIP_DATABASE` to its path.

With no file configured, those screens show the address alone. Private ranges
never reach the database and read **Private network** (`내부망`).

---

## Runtime settings (System settings)

The **System settings** (시스템 설정) screen (`/admin/system`, in the account menu) is stored in
`system_settings`, editable by administrators, and applied without a restart.
Secrets in this table are encrypted at rest with `SECRET_KEY` (or, when that is
unset, a key derived from `JWT_SECRET`).

### Proxy

- **KloudLLM gateway address** — LiteLLM (`/litellm`) is found under it;
  empty uses `KLOUDLLM_BASE_URL`.
- **LiteLLM address** — empty uses `LITELLM_BASE_URL`, else
  `<KloudLLM gateway address>/litellm`.
- **KloudLLM app key** — the key from `./scripts/manage.sh app create --name
  kloudchat --admin` (run in KloudLLM), never KloudLLM's master key. Never displayed once saved; leaving
  the field blank keeps the current key. The tool endpoints use
  `TOOLS_GATEWAY_KEY` from `.env` instead. Per-person keys are created in the app's
  KloudLLM team (the `litellm.team_id` setting, else the app key's own team from
  `/key/info`), so the budget and limits KloudLLM sets on the app (`app create
  --budget/--rpm`) cover them. The speech-to-text key (YouTube connector) is minted again
  when the gateway, its address or the app key changes, or when the gateway refuses it.
- Connection test (it reports an app key created without `--admin`, which cannot create
  per-person accounts and keys), model list refresh, and the models hidden because their
  price is unknown.

### Features

- **Features** (enabled surfaces) — see [Enabled surfaces](#enabled-surfaces-features).
- **Integrations › Tools gateway** — one address (the `tools` profile's gateway, [tools.md](tools.md))
  derives the six tool endpoints. Each
  feature has its own address field and connection test; a filled field
  overrides the derived one if you host that feature elsewhere.
- **Text recognition (OCR)** — on/off, reading mode (engine, vision model or both),
  the strict-local vision model (**Auto** picks `OCR_VISION_MODEL`), and the most
  pages read from one document.

### Mail

Host, port, security (`starttls` / `ssl` / `none`), username, password,
envelope sender. Named modes rather than a boolean because the two encrypted
modes use different ports and a different handshake, and picking the wrong one
produces a timeout with no clue which.

With no SMTP host, outbound mail is disabled and password reset is hidden.
Telling people to contact an administrator beats a reset link that never
arrives. The only mail this system sends is what a person triggered: a password
reset they asked for, or the confirmation of an address they signed up with.

### Signup

- **Mode** — `open` / `approval` / `closed`, overriding `SIGNUP_MODE` when set.
- **Allowed domains** — a comma-separated list of mail domains that may
  register; empty allows any. Subdomains are not implied.
- **New accounts' monthly credits** — granted at signup (open mode) or
  approval; the approval dialog can still set a different number per account.
- **Email verification** — when on, a new account is `pending` until the link
  in the confirmation mail is clicked (24 hours, single use); then `open`
  activates it and `approval` hands it to an administrator. Approving an
  account counts as confirming its address. Needs SMTP: without a mail server
  the switch is inert and signups go through unverified, and the screen says
  so.

### Model

Which model does which job when the person has not chosen one (**Models by
job**): the default of each surface (chat, report, slides, sheet, image,
audio), and whether self-hosted and external models think before answering. Chat and image must be chosen (`422 model_chat_required`,
`422 model_image_required`), and audio too while the catalogue serves
one (`422 model_audio_required`); report, sheet and slides
left empty follow the chat default. Price never picks a default.

Chat, report, slides and sheet also offer **Super Agent** and **Super Agent (strict-local)**,
listed first; Super Agent is the default for all four
(`system_settings` `routing.chat`, `routing.report`, `routing.slides`, `routing.sheet`: `super`,
`super_strict`, `manual`, or empty for report, slides and sheet to follow chat; unset means
`super`). A new conversation starts in that mode unless the person picked a model or a Super Agent
entry for that surface (home screen or Settings › Preferences) or its agent has its own model; a project conversation where
internal material stays strict-local starts on `super_strict`. With a Super Agent entry
chosen, the model last chosen for the surface stays stored as the fallback a turn uses when
the class table has nothing usable. An agent saved with no model follows its surface's
default. Helper work (titles, memories, running summaries, `run_code` programs, tie-breaks) has no
model setting of its own: it runs on the Super Agent table's self-hosted rows, which may hand
over to their twin when saturated on a turn that may leave; a strict-local
turn uses the strict view of the same `local/` model (no twin fallback). A saved model the gateway no longer serves stays
selectable as it is, marked unavailable, and is not swapped silently.

### Routing

Super Agent's classifier and class table — see
[Super Agent and Auto](#super-agent-and-auto). The table includes the document
rows: the model that writes reports and slides, the one for complex documents,
and the one for outlines, hard parts and repairs (empty: the writer does them).

#### Which model does what

Defaults of a fresh install (Super Agent's built-in table, `super_agent.DEFAULT_RULES`; the
second model is the row's strict-local column):

| Work | Model | Set by |
| --- | --- | --- |
| Everyday chat, rewriting, code (`simple`, `chat`, `transform`, `code` rows) | `local/qwen3.8-flash` | **System settings › Routing** |
| Calculation, charts and dashboards, current events, long input, hard reasoning (`calc`, `visual`, `current`, `long`, `reasoning`) | `deepseek/deepseek-v4.1-flash` / `local/qwen3.8-flash` | **System settings › Routing** |
| Report and deck writing (`document`, `complex_document`) | `local/qwen3.8-flash` | **System settings › Routing** |
| Outline and storyline (`document_plan`) | `z-ai/glm-5.3-flash` / `local/qwen3.8-flash` | **System settings › Routing**; empty: the writer |
| Hard sections or slides, and repairs (`document_hard`, `document_repair`) | `z-ai/glm-5.3` / `local/qwen3.8-flash` | **System settings › Routing**; empty: the writer |
| After 「다시」, 「더 자세히」 or an empty answer (`escalation`) | `deepseek/deepseek-v4.1-flash` / `local/qwen3.8-flash` | **System settings › Routing** |
| Super Agent classifier | `local/qwen3.8-flash` (strict) | **System settings › Routing › Classifier model** |
| Titles, memories, running summary | the `simple` row's self-hosted model | **System settings › Routing**; an outside model there is skipped |
| `run_code` file programs | the `code` row's self-hosted model, then Flash, then 27B | **System settings › Routing** |
| Missing-information questions judged against the material | the conversation's model when strict-local, else the first strict-local model | — |
| Re-reading scanned pages, video frames | `local/qwen3.8-flash` (strict) | **System settings › Features › Text recognition (OCR)** |
| A fixed model (picked by the person, or a surface default in manual mode) | chat `local/qwen3.8-flash`; report and slides `local/qwen3.8-27b` | **System settings › Model** |

Helper work runs only on self-hosted models. A hybrid one may hand a call over to its
OpenRouter twin when KloudLLM refuses it as saturated (429 `local_saturated`), and only on a
turn that may leave; on a strict-local turn it waits for room instead. Thinking is
off by default because it costs minutes a call instead of seconds.

### MCP servers

MCP servers are shared the way skills are: **by reference**. A person adds a
server under **Customize › MCP servers** and, from its detail screen, chooses
**Share with your organization** (`visibility = org`); it then appears in the
store (**Explore**, `GET /connectors/store`). Someone who installs it
(`POST /connectors/install/{id}`) gets a row that only points at the shared one
(`origin_id`, empty `endpoint`): the address, the sharer's shared environment
values and the gateway key are read from the shared server at run time and are
never copied. The receiver enters only the credentials the sharer listed under
**Credentials recipients enter** (`required_env`, up to 8); any other
variable is refused (`422 env_not_allowed`), a missing one too
(`422 missing_env`). When sharing ends, or the sharer's server is removed, the
reference reads `originGone` and cannot run. Stopping to share, or deleting, a
server others installed is refused until the sharer confirms the sharing is
withdrawn first (`409 connector_in_use` on delete).

A server is **Official** while its sharer is an administrator. Only an
administrator can add or share a stdio server (it runs on the API host) and set
`tools_key_var`/`tools_key_feature`, **Provide to everyone by default**
(`by_default`) and **Show in store** (`listed`); others get
`403 shared_admin_only`. A non-administrator's own http/sse server must be on
the public internet: loopback, private, link-local and metadata addresses and
the deployment's service names are refused when saved and when called. Internal
servers are therefore added and shared by an administrator.

A **Built in** server is installed (as a reference) for every active user:
everyone at once when an administrator saves it with the switch on, a new user
when the account becomes active (sign-up, e-mail verification, approval), and
anyone still missing it when the API starts (a background task, one replica at
a time under an advisory lock). Users can switch the connector or its tools off
but cannot remove it (`409 connector_default`). Tools are copied from a
connected install synced since the server last changed, otherwise listed by the
server once per process (60 s limit); a server that does not answer leaves the
copy in error with **Reconnect**. A server that asks each user for credentials
(`required_env`) cannot be built in (`422 catalog_default_env`).

Shipped servers, all built in and owned by the oldest administrator:

| Slug | Runs | Needs |
|---|---|---|
| `time` | `uvx --with 'mcp<2' mcp-server-time --local-timezone=Asia/Seoul` | PyPI reachable from the API container on first run (uv cache under `/srv/data/uv-cache`) |
| `youtube` | `uv run --script /srv/mcp/youtube.py` | `./mcp` mounted at `/srv/mcp`; speech-to-text address for videos without captions |
| `deep-research` | `${TOOLS_RESEARCH_URL}/mcp` | the deep-research address (`TOOLS_BASE_URL` + `/tools/research`, the tools profile's `deep-research` service); runs within `TOOL_TIMEOUT_SEC` |

### Enabled surfaces (Features)

Report, sheet, slides, image and audio can be turned on and off. Chat
cannot — without conversation there is nothing this instance can do.

Report, sheet and slides default to on. Image and audio default to
**off**, because each generation spends credits.

Disabling a surface removes it from the UI **and** makes the server refuse to
create sessions of that kind. Hiding it alone leaves it enabled for anyone who
types the URL.

### Branding

Service name and logo for the sidebar and the sign-in screen. PNG, JPG or WebP,
up to 2 MB.

**SVG is rejected.** The logo is served without authentication — the sign-in
screen has to render it before anyone is authenticated — and SVG can carry
script. The stored filename contains a content hash, so replacing the logo
changes its URL and no cache serves the old one.

### Governance (System settings › Policy, `/admin/system/policy`)

The intent filter (prohibited request categories), conversation retention (applied when
saved and swept hourly, `governance` retention loop: message text, earlier answers, steps, the
record of what was sent outside, the running summary and pipeline snapshots), an
idle sign-out timer (enforced by the browser; `0` disables it) and the privacy
policies below:

- **Internal material stays strict-local** — on by
  default (`INTERNAL_DATA_STRICT_LOCAL_DEFAULT`). A chat, report or deck turn
  that carries the organisation's own material — an attachment, a project's
  files or instructions, a memory — runs on the chosen model's strict view
  (a hybrid `local/x` without its twin fallback), else the first strict-local safe model
  in the order the admin set on the governance screen (the list is a priority
  list, kept as saved),
  else it is refused with `internal_data_requires_strict_local`. This is decided
  before any Auto lane, and a strict-local writer is never moved outward.
  Pictures, charts, figures and document edits (fact-check, review, section,
  slide or block rewrite, a theme read from a file) follow the boundary of the
  conversation they belong to: inside it they use strict-local models only — a
  picture goes to the person's **strict-local picture model** preference, else
  the first strict-local picture model — and are refused with the same code
  when there is none. A document edit carrying personal data also stays
  strict-local rather than being masked, since the mask would be written back
  into the document; a web fact-check of such a document is refused
  (`factcheck_needs_web`).

- **Personal data masking** is the organisation-wide upper bound for what leaves the
  boundary. When enabled, matching content on its way to an external, hybrid or
  unknown-boundary model is always masked and raw external delivery cannot be
  enabled. A turn that stays on strict-local models — a strict-local model the
  person picked, a Super Agent strict-local conversation, or a turn moved
  strict-local by **internal material on strict-local** — reads the prompt,
  attachments, history and material as given, and its answer keeps the values
  the person gave. The only thing that leaves such a turn is a web search query,
  under **Outside search in strict-local conversations**, masked on its way out. An answer whose turn went
  out masked shows what was sent, as sent (**View what was sent externally**), to the
  conversation's owner.
- **Outside search in strict-local conversations** — whether a strict-local
  turn may send a web search query out: ask each time (default), always allow
  (queries only), or disabled. Material is never sent; a person can only make
  it stricter.
- **Personal data protection for external models** (the external data guard) protects chat, where the person
  is asked. Nobody is asked on a report or deck turn or a published bot's question: personal
  data there keeps the turn on the same `local/` writer's strict view, else it is masked
  (`_document_route`, `_resolve_privacy` `unattended`). Administrators
  choose the privacy-safe models from the strict view of any self-hosted chat model
  (`models.strict_choices`: a `self_hosted` row, or a `hybrid` `local/` row without its
  twin); stale or unknown model IDs are rejected
  (`privacy_safe_models_must_be_strict_local`). The list is a priority order the
  administrator sets on the governance screen, kept as saved.
  Administrators may optionally allow a user to choose raw external delivery
  after detection. A fresh install starts with the guard on and raw delivery
  disallowed.

Each user can choose `ask`, strict-local routing, masked external delivery or,
when permitted, raw external delivery as the default action. The server
rechecks the administrator policy on every turn, so a saved raw preference has
no effect once the allowance is removed.

Policy is applied **before a message write, credit charge or completion call**.
Detected values are not returned in the decision response or stored in audit
metadata. See the context-assembly section of `architecture.md` for the scanned
sources, model metadata contract and surface limits.

---

## Per-user settings

| Screen | Contents |
| --- | --- |
| `/settings` | Profile, password |
| `/settings/preferences` | Default model, interface behaviour, privacy default action, the strict-local picture model (shown when two or more exist) |
| `/settings/personalization` | About-me and response-style text prepended to every chat |
| `/settings/memory` | Memories, global or per project |
| `/settings/keys` | API key issue and revocation |
| `/settings/access` | Sign-in history and active sessions |
| `/settings/notifications` | Notifications and web push |
| `/settings/app` | Installing the web app |

An issued API key **is** a LiteLLM virtual key: spend and the model allow-list
follow it. The monthly limit is attached to the account rather than to the key,
so issuing more keys splits one allowance instead of multiplying it.

---

## Credits

One number governs everything: `credits_per_usd`, default 100,000, so
1 credit = $0.00001.

Each modality is sold in a different unit, and the UI always renders the unit
alongside the number:

| Modality | Unit |
| --- | --- |
| Chat, report, slides | per 1k tokens (input and output priced separately) |
| Image | per image |
| Audio | per call |

Input is billed as well as output. What a picker shows prominently is the
output price, but on a shared proxy the money actually goes on long context —
count output only, and a 100k-token prompt is effectively free.

**A model whose price is unknown is dropped from the catalogue.** Upstream
reporting 0 means "price unknown", not "free". Models reported at zero are
treated as free only when self-hosting is certain — a known free provider, an
internal `api_base`, an explicit override, or an OpenRouter `:free` suffix.
Everything else is removed, and `GET /api/admin/settings` reports what was
dropped and why.
