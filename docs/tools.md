# Tools

Web search, document fetch, code execution, deep research, the retrieval index
and OCR run as KloudChat's **tools profile**: `docker-compose.tools.yml`, with
the sources under [`tools/`](../tools). Models are not part of it — chat,
embeddings, rerank, speech and pictures are served by
[KloudLLM](https://github.com/boanlab/KloudLLM), which the tools call like any
other client.

- [What runs](#what-runs)
- [Same host as KloudChat](#same-host-as-kloudchat)
- [A separate tools host](#a-separate-tools-host)
- [Environment](#environment)
- [Pointing the API at the tools](#pointing-the-api-at-the-tools)
- [Images and tests](#images-and-tests)

## What runs

Every service is in the `tools` profile, so `docker compose up` without
`--profile tools` starts none of them.

| Service | Gateway path | What it does |
| --- | --- | --- |
| `tools-gateway` (Caddy) | — | The only published port (`TOOLS_GATEWAY_PORT`, 8090). Requires `X-Tools-Key` on `/tools/*`; injects the fetch and exec service keys |
| `search-shim` + `searxng` + `valkey` | `/tools/search` | SearXNG behind a result cache and an in-flight cap; safe search forced |
| `crawl4ai-shim` | `/tools/fetch` | One headless Chromium rendering pages to text; on a network shared with the gateway alone |
| `code-interpreter` + redis + MinIO | `/tools/exec` | nsjail sandboxes for the analysis and file tools |
| `deep-research` | `/tools/research` | MCP research server; searches through `search-shim`, thinks with a KloudLLM model |
| `index-shim` + `index-db` (pgvector) | `/tools/index` | Chunk, embed (`local/bge-m3`), store and search; rerank with `local/bge-reranker-v2-m3` |
| `ocr-shim` | `/tools/ocr` | PaddleOCR on CPU for scanned pages |

Speech-to-text is not a tool: the API calls KloudLLM's
`/v1/audio/transcriptions` (`local/whisper-large-v3`) directly.

The gateway answers `401 {"error":"unauthorized"}` without the key, strips the
header before proxying, and refuses to start without `TOOLS_GATEWAY_KEY`; a key
under 32 characters denies every request. `GET /health` is open.

## Same host as KloudChat

Append the variables of [`tools/.env.example`](../tools/.env.example) to
KloudChat's `.env`, except `KLOUDLLM_BASE_URL`, which is already there: in a
`.env` the last line of a name wins, so a blank second one clears it. Its
`TOOLS_GATEWAY_KEY` serves both the gateway and the API. Fill in the secrets, write the SearXNG settings and start
both files as one project:

```bash
./tools/scripts/gen-searxng-config.sh
docker compose -f docker-compose.yml -f docker-compose.tools.yml --profile tools up -d
```

Both files are project `kloudchat`; the gateway joins KloudChat's default
network, so the API reaches it at `http://tools-gateway:8080` and the published
port is only needed by other hosts. Keep passing both files (and
`--profile tools`) to every `docker compose` command that should see the tools,
and keep the tools' secrets in `.env` from then on: merged, compose checks
their required variables even for commands that do not start them.

## A separate tools host

Check out the repository on that host, copy `tools/.env.example` to `.env` at
its root and fill it in, then run the tools file alone:

```bash
./tools/scripts/gen-searxng-config.sh
docker compose -f docker-compose.tools.yml --profile tools up -d
```

Open `TOOLS_GATEWAY_PORT` to the KloudChat host only (a private network or a
firewall rule); the tools gateway speaks plain HTTP.

## Environment

All in [`tools/.env.example`](../tools/.env.example):

| Variable | Required | Meaning |
| --- | --- | --- |
| `TOOLS_GATEWAY_KEY` | yes | `X-Tools-Key` the API must send; 32+ hex characters. Same value as the API's `TOOLS_GATEWAY_KEY` |
| `TOOLS_GATEWAY_PORT` | — | Published port, default 8090 |
| `KLOUDLLM_BASE_URL` | for research and vector search | KloudLLM gateway root without `/v1`, e.g. `http://<llm-host>:8080` |
| `KLOUDLLM_SERVICE_KEY` | with the above | A KloudLLM application key (`./scripts/manage.sh app create --name kloudchat-tools` on the KloudLLM host) |
| `DEEP_RESEARCH_MODEL` | — | Default `qwen3.8-27b`, run as `local/qwen3.8-27b`; a name with a slash is used as written |
| `SEARXNG_SECRET_KEY` | yes | Written into `tools/searxng/settings.yml` by `gen-searxng-config.sh` |
| `NAVER_CLIENT_ID`, `NAVER_CLIENT_SECRET` | — | Both set enables the naver engines |
| `SCRAPER_API_KEY` | yes | Fetch shim key, injected by the gateway |
| `CODE_INTERPRETER_API_KEY` | yes | Code execution key, injected by the gateway as `x-api-key` |
| `CODE_INTERPRETER_MINIO_PASSWORD` | yes | Sandbox file store; `_USER`, `_BUCKET` default to `code-interpreter` |
| `INDEX_DB_PASSWORD` | yes | pgvector database; `INDEX_DB_USER` defaults to `index` |
| `INDEX_EMBED_MODELS`, `INDEX_RERANK_MODEL` | — | Defaults `local/bge-m3`, `local/bge-reranker-v2-m3`; an empty rerank model skips the stage |

Generate each secret with `openssl rand -hex 32`. Runtime data goes under
`./data/tools/` (code-interpreter redis and MinIO, the index database).

Without `KLOUDLLM_BASE_URL` deep research has no model and the index stores no
vectors; KloudChat then falls back to lexical search.

## Pointing the API at the tools

Set the tools address in **System settings › Features › Integrations › Tools
gateway**, or as `TOOLS_BASE_URL` on the `api`
service, together with the same `TOOLS_GATEWAY_KEY`. The API derives each tool
as `<tools address>/tools/<feature>` (`search`, `fetch`, `exec`, `research`,
`index`, `ocr`):

| Shape | Tools address |
| --- | --- |
| Same host | `http://tools-gateway:8080` |
| Another host | `http://<tools-host>:8090` |

The API sends `X-Tools-Key` to these addresses only, never to KloudLLM or
anywhere else.

## Images and tests

The six built images are published with the others as
`<namespace>/kloudchat-<service>` (`search-shim`, `crawl4ai-shim`,
`code-interpreter`, `deep-research`, `index-shim`, `ocr-shim`); a push to `main`
rebuilds those whose `tools/<service>/` changed. To build from this checkout:

```bash
docker compose -f docker-compose.tools.yml --profile tools build
```

Unit tests run per service, as CI's `Tools · unit tests` job does:

```bash
pip install pytest pyyaml httpx
for d in tools/*/tests; do (cd "${d%/tests}" && python -m pytest -q tests); done
```
