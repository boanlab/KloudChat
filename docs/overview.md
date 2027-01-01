# Overview

What KloudChat is and what it offers, for someone deciding whether to run it or
finding their way around an install. To deploy it, follow the
[README](../README.md).

## What it is

KloudChat is a self-hosted generative AI workspace for an organisation. It
brings its own authentication, credit accounting and workspace, reaches every
model through one [KloudLLM](https://github.com/boanlab/KloudLLM) gateway address and every tool through
its own tools gateway ([tools.md](tools.md)), both configured at
runtime. The browser only ever talks to the KloudChat API.

**Six surfaces, one workspace.** Chat, Report, Sheet, Slides,
Image and Audio share the same projects, knowledge files, memories,
agents and skills. What a turn produces is kept in the **file box** (파일함):

| Tab | Holds |
| --- | --- |
| Working documents (작업 문서) | Reports (an HWP file by default, or a Word file), decks (PowerPoint) and sheets (Excel) |
| Generated (만든 파일) | Pictures, sound and video |
| Artifacts (아티팩트) | HTML pages, code files, charts (PNG, SVG, CSV) and diagrams |
| Uploaded files (올린 파일) | What people attached or uploaded |

HWP, Word, PowerPoint and Excel files open in their own editors in the right-hand
panel. Pictures can be edited (a new version, the original kept) by models that
accept an image.

**Your form, or a structure from the request.** Attach a company PowerPoint or
Word form (양식) and the deck or report is written on it — its layouts, styles, header,
cover and numbering kept. Without one, the request picks the structure (minutes,
briefing, comparison, official draft, briefing deck and so on), code keeps the model
inside it, and a project's or agent's 디자인 지침 (design brief, in words) sets colour,
type and voice for reports, decks and cover images alike. Flowcharts and structure diagrams in
reports and decks are laid out by code and drawn with python-pptx: native
shapes in the `.pptx`, the same drawing as a picture in the report.

**Documents are checked, and the checks are shown.** Code checks (numbers,
figures stated two ways, placeholders nobody filled, references to a source the
reader lacks) and model checks (claims against the material, figure sentences)
name the sentences they find wrong; one repair pass rewrites only those, and
whatever is still found is listed with the answer rather than passed off as
done. Facts missing from the material are asked for before writing, or left as
`[bracketed]` blanks — never invented.

**Skills are the way into a job; agents are built from them.** The work the
product ships — minutes, bullet-style briefings (개조식), compare-and-decide
reports, official drafts, decks, spreadsheet tallies, answers from regulations,
YouTube summaries, deep research — comes as official skills a person switches
on in a conversation. A skill brings its own checks,
missing-information questions and process settings, and a person can make one
just like it. An agent fixes its instructions, model, knowledge files, the
skills it keeps on, its document format, form files, 디자인 지침 and **How it works** process, plus the bundles of
extra steps around the writing (prepare · review · finish); the order of an
agent's steps can be arranged on a canvas, with conditional branches. Other skills are
scripts and checks that change the result (calculation check, date and quote
calculation, spreadsheet clean-up, PDF tables, source check, PII masking…). An
agent's knowledge is searched
through a tool when it needs it — lexically by default, adding vector search
when the backend serves an embedding model. Everything shipped is built with
the same features a user has, so a user can build the same thing.

**Projects are a knowledge shelf.** A project holds instructions, memories and
sources — uploads, web pages, pasted text, notes, video and audio transcripts.
Each conversation chooses which sources are on,
answers cite them by number and open the passage in the original, and the
Studio makes study guides, FAQs, briefings, timelines, glossaries, mind maps,
quizzes and flashcards from the chosen sources. Uploaded audio and video are
read through a small ffmpeg worker (transcript plus frames).

**Data stays inside when it should.** External models run outside. A
`local/` model runs on the organisation's own GPUs; KloudLLM never sends it
anywhere else. When the catalogue names an OpenRouter twin for it
(`kloudllm_openrouter_twin`), KloudChat itself may hand a chat turn to that
twin while the local model is saturated (HTTP 429 `local_saturated`), so such
a model is a *hybrid* row; a `local/` model without a twin is *self-hosted*.
Strict local — the data boundary — is a `local/` model with that fallback
off. The **내부 전용** (internal only) switch in a conversation's model picker
turns it on for the conversation; once it has turns it stays on. Turns that
carry the organisation's own material — attachments, project files, memories,
an earlier strict-local turn — run strict local by default; a privacy guard
and PII masking decide what may go anywhere else. Pictures, charts, diagrams and document edits
(rewrites, reviews) follow the boundary of the conversation they
belong to, and are refused rather than sent out when no strict-local model
exists. Scanned PDFs and document photos are read by an OCR engine and, for
pages it is unsure of, a strict-local vision model — never anything else.

**Accounting is per person.** An approved account gets its own LiteLLM
virtual key, so spend and audit logs on the proxy are per person; the app
key never leaves the API container. Credits are an administrator-assigned
monthly allowance that refills — no top-up, no rollover, and failed jobs are
not charged. KloudChat enforces the limit before every turn; the LiteLLM-side
budget is a backstop 20% above it, attached to the account rather than to a
key. A conversation runs on the model picked for
it, or on the surface's default (**System settings › Model**).

### The self-hosted models

The default configuration expects two self-hosted models behind the gateway:

| Model | Does |
| --- | --- |
| `local/qwen3.8-flash` | The chat default; titles, memories and summaries, `run_code` programs, re-reading scanned pages |
| `local/qwen3.8-27b` | The report and slides default, and the helper after Flash |

Which model does which job is chosen in the admin screen (**System settings ›
Model**; 시스템 설정 › 모델 on a Korean screen); the
`.env` values only seed a fresh install. See
[Which model does what](configuration.md#which-model-does-what).

## Deployment shape

```
┌─ KloudChat (this repository) ──────┐        ┌─ KloudLLM ──────────────────────────┐
│  kloudchat-web   :5173  /api /llm  │──URL──▶│  gateway :8080  /litellm            │
│   └▶ api × N     (internal :8100)  │        └─────────────────────────────────────┘
│  kloudchat-db    :5433             │        ┌─ tools profile (this repository) ───┐
│  kloudchat-print (internal :8200)  │──URL──▶│  tools-gateway :8090  /tools/{search│
│  kloudchat-media (internal :8300)  │        │   ,fetch,exec,research,index,ocr}   │
└────────────────────────────────────┘        └─────────────────────────────────────┘
```

The web container is the only entry point: it serves the bundle and proxies
`/api` and `/llm` to the `api` service, which runs as `KCHAT_API_REPLICAS`
replicas (default 1) and publishes no host port. A one-shot `migrate`
container applies database migrations before any replica starts. `print`
(headless Chromium and LibreOffice: PDF and slide pictures) and `media`
(ffmpeg) sit on internal networks with no route out; see
[apps/print](../apps/print/README.md) and [apps/media](../apps/media/README.md).

The boundary is **one KloudLLM address and app key, one tools address and tools key**. If they go down,
sign-in, history, workspace and settings keep working; only model calls and
tools fail, and they fail honestly with "not connected".

## Connecting the backend after install

**Models.** In KloudLLM, create KloudChat's app key — the operator's master
key never goes to KloudChat:

```bash
./scripts/manage.sh app create --name kloudchat --admin    # run this in KloudLLM
```

In the account menu, open **System settings › Proxy**, paste the KloudLLM
gateway address into **KloudLLM gateway address** and the key into **KloudLLM
app key**, then save. LiteLLM is found at `<address>/litellm` unless
an explicit LiteLLM address overrides it. `KLOUDLLM_BASE_URL` and
`KLOUDLLM_APP_KEY` in `.env` seed the same values.

**Tools.** Start the tools profile ([tools.md](tools.md)), then put
its address into **System settings › Features › Integrations › Tools gateway**
(`TOOLS_BASE_URL` seeds it). The six tool endpoints (web search, document
fetch, code execution, deep research, retrieval index, OCR) are derived from
it by appending their paths. If you host one feature elsewhere, override that
single field. Each field has a connection test, and a feature with an empty
address drops quietly out of the tool list — conversation, files, projects,
memory and agents are unaffected. The tool endpoints are authenticated by a
shared key set in `.env` (`TOOLS_GATEWAY_KEY`), never in the screen.
Speech-to-text is not a tool: it goes to KloudLLM's
`/v1/audio/transcriptions` (`local/whisper-large-v3`).

## What an administrator controls

The account menu's **Manage** (관리) section:

| Entry | Route | Contents |
| --- | --- | --- |
| Manage users | `/admin/users` | Signup approval, monthly credit allowance, suspension, API keys of an account |
| Manage feedback & issues | `/admin/issues` | Reports and questions sent from the app |
| Manage announcements | `/admin/announcements` | Posts shown to everyone, with their dates |
| Usage reports | `/admin/usage` | Organisation-wide usage by person, model and surface |
| Performance | `/admin/performance` | API and host figures, and per-model calls, errors and latency |
| Audit log | `/admin/governance` | Who did what and when, split into admin · system records and user activity; security alerts |
| System settings | `/admin/system` | The tabs below |

**System settings** tabs:

| Tab | Contents |
| --- | --- |
| Proxy | KloudLLM gateway address, LiteLLM address, KloudLLM app key, connection test, model list refresh, models hidden for an unknown price |
| Model | The default model of each surface, whether models think before answering |
| Features | Enabled surfaces; tools gateway address and per-feature endpoints; OCR mode, vision model and page limit |
| Policy | Privacy guard and PII masking, internal material on strict-local, intent filter, retention, idle sign-out |
| Sign-up | Signup mode, allowed mail domains, email verification, a new account's monthly credits |
| Terms & notices | Privacy policy, terms and notices: drafts, publishing, versions people agree to |
| Email | SMTP for password reset and email verification |
| Branding | Name and logo for the sidebar and the sign-in screen |

Chat is always on. Reports, sheets and slides are on by default. Images and
audio cost credits per generation, so they default to off; a disabled surface disappears from the UI *and* the server
refuses to create sessions of that kind.

## Connecting coding agents

Tools like Claude Code and Codex can use this instance's models. The account
menu's **Agent setup** page has the configuration to paste.

```bash
export ANTHROPIC_BASE_URL=https://<this-server>/llm      # Claude Code
export OPENAI_BASE_URL=https://<this-server>/llm/v1      # Codex and friends
```

Authenticate with a key issued at `/settings/keys`. That key *is* a LiteLLM
virtual key, so spend and the model allow-list follow it, and usage is
aggregated under "API keys" on `/usage`. The monthly limit is attached to the
account rather than to the key, so issuing several keys does not raise it.
LiteLLM itself is reachable only on the private network, which makes this route
the only way in. **API access** (`/api-setup`) covers calling the KloudChat API
itself.

## Language

Korean and English, switched from the top right. The choice is stored in the
browser, and a first-time visitor follows their browser language. Strings
without a translation fall back to Korean. The user guide is published at
<https://boanlab.github.io/KloudChat> (source under `website/`).

## Screens

| Route | Contents |
| --- | --- |
| `/` · `/new/:kind` | Home and a new conversation on a surface (`chat`, `report`, `sheet`, `slides`, `image`, `av`) |
| `/s/:id` | A conversation, with its artifacts in the right-hand panel |
| `/projects` · `/projects/:id` | Project instructions, design brief and form files, the knowledge shelf (sources, Studio, notes), conversations and memories |
| `/files` | The file box: working documents, generated files, artifacts and uploads (`?tab=working\|made\|artifacts`); `/artifacts` opens its Artifacts tab |
| `/customize` | **Customize** — agents, skills and MCP servers (`?tab=agents\|skills\|connectors`), including what others shared (MCP servers are shared by reference); an agent's step canvas at `/customize/agents/:id/chain`; bundles at `/customize/bundles` |
| `/history` | Conversation history — selective and bulk deletion |
| `/usage` | Your own usage, by day, model and surface |
| `/issues` | Questions and reports you sent, with the answers |
| `/announcements` | Announcements from the administrators |
| `/settings` · `/settings/{preferences,personalization,memory,keys,access,notifications,app}` | Profile and password / defaults / about-me and response style / memories / API keys / sign-ins / notifications and push / install as an app |
| `/legal/:kind` | The published privacy policy, terms and notices (no sign-in needed) |
| `/agent-setup` · `/api-setup` | Coding-agent and API connection guides (**Agent setup**, **API access**) |
| `/share/:token` | A read-only shared link |
| `/admin/…` | See [What an administrator controls](#what-an-administrator-controls) |

### What each surface does differently

- **Chat** — real streaming. Tool calls appear inline while they run and
  collapse to one line when the turn settles. A file, chart or HTML page the
  model makes opens in the right-hand panel.
- **Report** — the outline is proposed first and writing starts once you
  approve it. The result is an HWP file (a Word file when asked), opened in
  its editor; saving keeps versions.
- **Sheet** — a spreadsheet opened in its Excel editor; the model reads the
  workbook, edits cells and formulas, or builds a new one, and the person's own
  edits are saved the same way.
- **Slides** — the outline is approved first, then the deck is written slide
  by slide and saved as a PowerPoint file on the chosen slide template or the
  conversation's PowerPoint form, opened in its editor.
- **Image** — one picture per request, with options in the composer: aspect
  ratio, text language, and a style from one of two groups. **Image** styles (auto,
  photo, illustration, infographic, watercolour) are drawn by the picture model;
  **Diagrams and charts** styles (structure, flow and concept diagrams, chart) are
  drawn as shapes or a chart, so their text is exact. **Use prompt as is**
  sends the words unchanged. The prompt and the picture read as an ordinary
  turn.
- **Audio** — narration in a chosen voice, or music, 15 to 120 seconds, in the
  same turn shape. A failure states the cause and that nothing was charged.

**Artifacts can be shared by link** — to anyone with an account on this
instance or to people without one. Links are read-only, revocable at any time,
and record who opened them. Project files and memories are never included.

**The microphone in the composer** transcribes through the backend's
speech-to-text. The transcript fills the composer rather than being sent.

**A turn outlives the tab it was started in.** Closing the page or losing the
connection does not throw the answer away — it is still written, charged and
titled. Stopping is a separate act: **Stop** tells the server before it closes the
connection, and the partial answer is kept and marked as cut off.

## Repository layout

```
KloudChat/
├── apps/
│   ├── web/                          React 19 + Vite + Tailwind v4 — see apps/web/README.md
│   ├── api/                          FastAPI — see apps/api/README.md
│   ├── print/                        Headless Chromium + LibreOffice: HTML to PDF, slide to PNG, ELK layout
│   └── media/                        ffmpeg worker for uploaded audio and video
├── docs/                             Architecture, configuration, deployment, development, tools
├── website/                          User guide (Docusaurus, Korean and English)
├── tools/                            The tools stack: gateway, search, fetch, code sandbox, research, index, OCR
├── scripts/                          Integration checks against a running stack, backups, rolling API restart
├── mcp/                              MCP stdio server scripts (YouTube transcripts)
├── docker-compose.yml                Runs the published images
├── docker-compose.build.yml          Builds the images from this checkout
├── docker-compose.dev.yml            Serves the web app from Vite
├── docker-compose.tools.yml          The tools stack (`--profile tools`)
├── Makefile                          The commands CI runs (`make help`)
└── .env.example
```
