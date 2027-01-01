# Contributing to KloudChat

Thanks for taking the time. This document covers how to get a working
environment, what the review looks for, and the few conventions that are not
obvious from the code.

## Table of contents

- [Getting a stack running](#getting-a-stack-running)
- [Working on the web app](#working-on-the-web-app)
- [Working on the API](#working-on-the-api)
- [Tests](#tests)
- [Conventions](#conventions)
- [Screen copy](#screen-copy)
- [Commits and pull requests](#commits-and-pull-requests)
- [Where things live](#where-things-live)

## Getting a stack running

KloudChat runs web, API, print-renderer, media (ffmpeg) and database services, plus two
one-shot containers: `init` (data directory ownership) and `migrate` (Alembic).
Models are **not** part of this repository — they live in
[`KloudLLM`][backend], and KloudChat reaches them through a single gateway URL
configured at runtime. The tools (search, fetch, code execution, research,
retrieval, OCR) are the optional `tools` profile in `docker-compose.tools.yml`;
see [docs/tools.md](docs/tools.md).

```bash
git clone https://github.com/boanlab/KloudChat.git
cd KloudChat

cp .env.example .env
for name in KCHAT_JWT_SECRET KCHAT_SECRET_KEY KCHAT_DB_PASSWORD; do
  sed -i "s/^$name=.*/$name=$(openssl rand -hex 32)/" .env
done

make build      # docker compose -f docker-compose.yml \
                #                -f docker-compose.build.yml up -d --build
curl localhost:5173/api/health
```

The API publishes no host port; everything goes through the web container's
`/api` proxy on 5173.

`docker compose up -d` on its own pulls the published images, which is what a
deployment wants. As a contributor you want the build overlay above, so that
every image comes from your checkout.

The first account to sign up becomes the administrator, unless
`KCHAT_ADMIN_EMAIL` / `KCHAT_ADMIN_PASSWORD` are set, in which case that
account is created on first boot.

You can develop the whole workspace — projects, skills, memory, agents,
history, admin — without a backend. Model calls and tools will report
"not connected", and everything else works. Point at a backend when you need
to exercise a generation path.

## Working on the web app

The web image serves a static bundle, so source edits do not appear. Overlay
the dev compose file to swap in Vite with hot reload:

```bash
make dev        # docker compose -f docker-compose.yml \
                #                -f docker-compose.build.yml \
                #                -f docker-compose.dev.yml up -d --build
```

Or run it directly against a containerised API:

```bash
cd apps/web
npm ci
API_BASE_URL=http://localhost:5173 npm run dev -- --port 5174
                   # proxies /api through the web container
npm run lint
npm run build      # tsc -b && vite build — the typecheck is part of the build
```

`npm run build` is the gate. `oxlint` is fast and shallow; a change that lints
clean can still fail to compile.

## Working on the API

```bash
cd apps/api
python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'

ruff check .
pytest -q
```

Most unit tests exercise pure functions and the document pipelines against
fake model replies; the ones that need a database run on an in-memory SQLite
through `aiosqlite` (part of `.[dev]`). Postgres-specific behaviour is covered
by the integration scripts in [`scripts/`](scripts) or by Playwright. A column
added to a table also needs adding to any hand-written test DDL under
`apps/api/tests/`.

Migrations are applied by the one-shot `migrate` container before any `api`
replica starts. To add one:

```bash
docker compose exec api alembic revision --autogenerate -m "short description"
docker compose exec api alembic upgrade head
```

Read the generated file before committing. Autogenerate does not see server
defaults, and it will happily emit a `DROP COLUMN` for a column it could not
reflect.

## Tests

Layers, in increasing cost:

| Layer | Command | Needs |
| --- | --- | --- |
| API unit | `pytest -q` in `apps/api` | nothing |
| Web unit | `npm run test:unit` in `apps/web` | nothing |
| Web fixture suite | `npm run test:e2e:ci` in `apps/web` (one file: `npx playwright test -c playwright.ci.config.ts e2e/<name>.spec.ts`) | nothing — it serves a build and stubs the API, as in CI |
| API integration | `bash scripts/smoke-test.sh` | a running stack + an admin account |
| Browser | `npx playwright test` in `apps/web` | a running stack + a seeded account |

The integration scripts are **non-destructive**. Each run creates its own
accounts and workspace objects and deletes them at the end; they do not touch
existing users or conversations.

They read `ADMIN_EMAIL` and `ADMIN_PASS` from the repository's `.env` when they
are not already set, falling back to `KCHAT_ADMIN_EMAIL` / `KCHAT_ADMIN_PASSWORD`
— so with a stock `.env` there is nothing to pass:

```bash
bash scripts/smoke-test.sh      # auth, approval, rotation, suspension
bash scripts/workspace-test.sh  # workspace CRUD
bash scripts/context-test.sh    # context assembly reaches the answer
bash scripts/e2e-seed.sh        # create and approve the Playwright account
```

Override either of them in the environment when the account the checks should
use is not the bootstrap administrator:

```bash
ADMIN_EMAIL=you@example.com ADMIN_PASS=… bash scripts/smoke-test.sh
```

For the browser suite:

```bash
cd apps/web
npx playwright install chromium   # once
npm run test:e2e
npx playwright test --project=desktop
```

Two things about Playwright here:

**Do not override `--workers`.** The config pins `workers: 1`. Every spec signs
in as the same seeded account and several of them pick "the most recent X";
running in parallel produces failures that have nothing to do with the app.

**The image and audio specs spend real credits.** Each creates at most
one artifact, to check that the quote and the charge agree. Exclude them with
`--grep-invert` while iterating.

One rule that matters more than the layer: **watch the test fail before you fix
the code.** A spec that passes identically before and after your change is
guarding nothing.

## Conventions

**Comments explain the non-obvious why, and nothing else.** The code says what
it does. A comment is a short English noun phrase or sentence recording a
reason the code cannot show — a unit, an ordering constraint, a fail-closed
default. No history or provenance ("was", "used to", "after the incident"),
no issue or PR numbers, dates or work notes, no anecdotes, no commented-out
code. Documentation describes the current state, not how it got there.
Comments and developer documentation are in English; a Korean comment is a
brief noun phrase (nominal style, ending in a noun).

**Screens speak one vocabulary.** A page, code file, chart or diagram a turn produces is
an **artifact** (아티팩트); a company's own document to write on is a **form** (양식); a look
described in words is a **design brief** (디자인 지침).
`apps/api/tests/test_screens_use_one_set_of_words.py` fails on replaced words,
and `test_the_app_does_not_narrate_its_own_changes.py` on screens or guide
pages that describe a reorganisation (Korean phrases such as "옮겼습니다", "moved", or
"예전 이름", "old name") instead of the current state.

**The user guide feeds the in-app help.** After editing `website/docs/` or its
English translation, run `python apps/api/scripts/build_help.py`;
`tests/test_app_help.py` fails while `app/help/docs.json` is out of date.

**Fail closed on anything priced.** A provider reporting a cost of zero means
"unknown", not "free". Unknown prices are dropped from the catalogue with a
reason surfaced in the admin screen, rather than shown as a 0-credit model.

**Modality units are not interchangeable.** Chat is priced per 1k tokens,
images per image, audio per call. Any
UI that renders a price renders its unit with it.

**User-facing strings go through `useT()`.** The i18n dictionary uses the
Korean source string as the key (`lib/i18n.ts`); a new string needs an English
entry, and untranslated strings fall back to the Korean original.

**Screen copy follows one style**, in Korean and in English: see
[Screen copy](#screen-copy).

**The KloudLLM app key never leaves the API process.** No route returns it, no log
line prints it, and the browser has no path to LiteLLM. Per-user virtual keys
are what upstream calls are made with.

**A new output kind** starts at `SessionKind` in
`apps/web/src/types.ts` and the metadata table in `apps/web/src/lib/kinds.ts`.

## Screen copy

Readers are office workers and students; IT staff read the admin screens. Both
languages are written as product copy in their own right: the English states the
same facts as the Korean, but is not a translation of it. These rules cover the
web app, messages the API returns and the user guide. They do not cover model
prompts, data values, stored names or matchers, where a reworded string changes
behaviour.

**Both languages**

- Say what the person can do or what happens, not how the system does it. One
  idea per sentence.
- Labels, buttons, tabs, headings, badges and empty-state titles are short, with
  no final period. Toasts, notices and hints that are full sentences end with one.
- A failure that can be retried ends with the next step. A refusal that retrying
  cannot fix (limits, permissions, validation) names the reason instead, then
  what to do.
- No em dashes joining clauses, and no main point inside parentheses.
- Placeholders (`{name}`, `{n}`) are identical in both languages.
- Strings shown side by side (tabs, options, table heads) stay parallel.

**Korean**

- Polite register (합니다 / 하세요), never 해요체. Instructions end in 하세요, not
  해 주세요; example prompts, which are the user's own words to the AI, keep
  "…해 주세요".
- Labels are noun phrases: `저장`, `이미지 수정`, `다시 시도`.
- Retryable failure: `… 못했습니다. 잠시 뒤 다시 시도하세요.` (잠시 뒤, not 잠시 후).
- No particle after a placeholder: end the sentence on it
  (`삭제하지 못했습니다: {name}`) or put a noun after it (`'{name}' 항목을 …`).
- No space between Latin text and its particle (`Dock에`, not `Dock 에`).
- Standard product verbs and nouns instead of colloquial ones:

| Avoid | Use |
| --- | --- |
| 고르다 | 선택하다 |
| 고치다 | 수정하다 (a problem: 해결하다) |
| 쓰다 | 사용하다 (text: 작성하다) |
| 적다 | 입력하다 (long text: 작성하다) |
| 넣다 | 추가하다, 입력하다 (into a document: 삽입하다) |
| 빼다 | 제외하다, 제거하다 |
| 돌리다 | 실행하다 |
| 답 | 답변 |
| 턴 | 메시지, 요청, 답변 (by context) |
| 판 | 버전 |
| 쪽 | 페이지 |
| 그림 | 이미지 (도식 and 차트 stay) |
| 칸 | 입력란, 항목 (in a table: 셀) |
| 줄 (table row, list item) | 행, 항목 |
| 갈래 | 조건 분기 |
| 낱말 | 단어 |
| 글자 읽기 | 텍스트 인식(OCR) |
| 받아쓰기 | 음성 입력 (a recording: 전사) |
| 인스턴스 | 이 서비스, 우리 조직 |

**English**

- Sentence case, American spelling; contractions are fine.
- Buttons and menu items start with a verb (`Edit image`); labels and badges are
  short nouns.
- Retryable failure: `Couldn't save. Try again in a moment.`
- "Example: …" rather than "e.g." in running text.
- Counts are `{n}` directly followed by the plural noun (`{n} files`), which the
  code makes singular at 1. Never "(s)".
- Words: select or choose (not pick), image (not picture), answer or response,
  owner (not maker), your organization (not house, institution or instance).

**Fixed terms.** One Korean term per English term:

| English | Korean | Meaning |
| --- | --- | --- |
| Delete | 삭제 | Destroy something the user owns (conversation, section, slide, table, file, key) |
| Remove | 제거 | Take something out of a list, connection or attachment without destroying the original |
| Clear | 지우기 | Empty a value, format or filter (filter, formatting, color, search) |
| Upload | 올리기 | Send a file to the app (not 업로드) |
| Download | 내려받기 | Save a file from the app (not 다운로드) |
| Sign up | 가입하기 | Create an account (not 회원가입) |
| Select all / Select none | 모두 선택 / 모두 해제 | Bulk selection (not 전체 선택 / 전체 해제) |
| Reset password | 비밀번호 재설정 | Not 초기화 |
| Move up / Move down | 위로 옮기기 / 아래로 옮기기 | Not 이동 |
| Undo | 실행 취소 | Not 편집 취소 |
| Internal model / External model | 내부 모델 / 외부 모델 | Runs on the organisation's own servers, or at an outside provider (not 자체 서버, 자체 호스팅, 외부 판) |
| Internal only | 내부 전용 | A conversation, column or mode that uses internal models only; `strict-local` stays in code and API ids, never on a screen |
| Switch (to an external model) | 외부 모델로 전환 | What happens when an internal model is at capacity: 이용량이 많을 때 (not 붐비면, 넘기다, 대체) |
| Explore | 탐색 | Sub-tab for browsing what can be added (agents, skills, MCP servers); not 카탈로그 |
| Share | 공유 | Give others access: an agent, skill or MCP server to 우리 조직, a conversation or artifact by link. Not 공개 |
| Link scopes | 계정이 있는 사람 / 링크를 아는 사람 | Who can open a shared link. Not 구성원 공개 / 링크 공개 / 외부 공개 |

Every change to a Korean string changes its key in `lib/i18n.ts` and every use
of the literal (web, e2e, API messages, tests) in the same commit.

## Commits and pull requests

- Branch from `main`. One logical change per pull request.
- Write the commit subject in the imperative, under ~72 characters. The body
  explains why, if that is not obvious.
- Fill in the pull request template — particularly the verification section.
  "Tested locally" is not a verification.
- CI must be green: the `CI ok` check sums up every job the change needs —
  lint, config-path tests, typecheck and build, and the sharded Playwright
  fixture suite for the web app; `ruff` and `pytest` for the API; the user-guide
  build; `shellcheck` for the scripts; compose validation; and every changed
  image must build. A pull request runs only the jobs its files need (see
  [CI](docs/development.md#ci)); a push to `main` runs all of them.
- A test about speed bounds growth, not seconds: `linear_scan(run, n)`
  (`apps/api/tests/conftest.py`) fails when `run`'s CPU time grows
  quadratically from `n` to `4n`. A wall-clock bound flakes on a busy runner.

## Where things live

```
KloudChat/
├── apps/
│   ├── web/          React 19 + Vite + Tailwind v4 single-page app
│   ├── api/          FastAPI — auth, sessions, artifacts, background jobs, the app key
│   ├── print/        Headless Chromium + LibreOffice — HTML to PDF, slide pictures
│   └── media/        ffmpeg worker for uploaded audio and video
├── docs/             Architecture and operator guides
├── website/          User guide (Docusaurus, Korean and English)
├── scripts/          Integration checks against a running stack
├── tools/            Tools profile — search, fetch, exec, research, index, OCR
├── mcp/              MCP stdio server scripts mounted into the API container
└── docker-compose*.yml
```

Start with [`docs/architecture.md`](docs/architecture.md): what the code does and
why the load-bearing decisions are the way they are.

[backend]: https://github.com/boanlab/KloudLLM
