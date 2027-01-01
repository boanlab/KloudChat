# KloudChat

[![CI](https://github.com/boanlab/KloudChat/actions/workflows/ci.yml/badge.svg)](https://github.com/boanlab/KloudChat/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

A self-hosted AI workspace for an organisation: chat, reports, sheets, slides,
images and audio, with its own accounts and credits. Models come from a
[KloudLLM](https://github.com/boanlab/KloudLLM) gateway.
More: [docs/overview.md](docs/overview.md).

## Requirements

| Machine | Needs |
|---|---|
| KloudChat host | Linux, Docker (Compose v2), git, openssl |
| Models | A running KloudLLM gateway the host can reach |

## Deploy from scratch

**1. Get the code**

```bash
git clone https://github.com/boanlab/KloudChat.git && cd KloudChat
```

**2. Create `.env`**

```bash
cp .env.example .env
for name in KCHAT_JWT_SECRET KCHAT_SECRET_KEY KCHAT_DB_PASSWORD; do
  sed -i "s/^$name=.*/$name=$(openssl rand -hex 32)/" .env
done
```

Then set the two KloudLLM lines in `.env`:

```bash
KLOUDLLM_BASE_URL=http://<llm-host>:8080
KLOUDLLM_APP_KEY=<key>   # on the KloudLLM host: ./scripts/manage.sh app create --name kloudchat --admin
```

**3. Start**

```bash
docker compose up -d
curl localhost:5173/api/health   # {"status":"ok","litellm":"ok"}
```

`litellm` other than `ok` means the KloudLLM address or key is wrong; fix
`.env` and run `docker compose up -d` again.

**4. Create the administrator**

Open `http://<host>:5173` and sign up. The first account becomes the
administrator; later sign-ups wait for approval under **Manage users**.

**5. Add the tools** (optional)

Web search, page fetch, code execution, deep research, document search and
OCR. Without them chat and documents still work.

```bash
grep -v '^KLOUDLLM_BASE_URL=' tools/.env.example >> .env
for name in TOOLS_GATEWAY_KEY SEARXNG_SECRET_KEY SCRAPER_API_KEY \
            CODE_INTERPRETER_API_KEY CODE_INTERPRETER_MINIO_PASSWORD INDEX_DB_PASSWORD; do
  sed -i "s/^$name=.*/$name=$(openssl rand -hex 32)/" .env
done
echo 'TOOLS_BASE_URL=http://tools-gateway:8080' >> .env
```

Set `KLOUDLLM_SERVICE_KEY` in `.env` to a second KloudLLM key
(`./scripts/manage.sh app create --name kloudchat-tools`), then:

```bash
./tools/scripts/gen-searxng-config.sh
docker compose -f docker-compose.yml -f docker-compose.tools.yml --profile tools up -d
```

From then on pass both files and `--profile tools` to every `docker compose`
command. Tools on another host: [docs/tools.md](docs/tools.md).

**6. Put it behind TLS** (for real users)

Uncomment the production lines in `.env` (`KCHAT_ENV`, `KCHAT_COOKIE_SECURE`,
`KCHAT_CORS_ORIGINS`), run `docker compose up -d`, and point an HTTPS proxy
at port 5173 with response buffering off:
[docs/deployment.md](docs/deployment.md#tls-and-reverse-proxy).

## Next

- Upgrade: `bash scripts/backup.sh && git pull && docker compose pull && docker compose up -d`
- Backups: [docs/deployment.md](docs/deployment.md#backups)
- Every setting: [docs/configuration.md](docs/configuration.md)
- All documentation: [docs/](docs/README.md)
- User guide: <https://boanlab.github.io/KloudChat>
- Contributing: [CONTRIBUTING.md](CONTRIBUTING.md)

## License

Apache-2.0, see [LICENSE](LICENSE).
