# Deployment

This guide covers running KloudChat for real users. For a laptop trial, the
[README](../README.md#deploy-from-scratch) is enough.

- [What you are deploying](#what-you-are-deploying)
- [Prerequisites](#prerequisites)
- [Install](#install)
- [TLS and reverse proxy](#tls-and-reverse-proxy)
- [Video understanding](#video-understanding)
- [Published images](#published-images)
- [Backups](#backups)
- [Upgrades](#upgrades)
- [Operational checks](#operational-checks)
- [Scaling notes](#scaling-notes)
- [Process reaping](#process-reaping)

## What you are deploying

Five long-running services, two one-shot containers, and bind-mounted data
directories:

| Container | Port | Holds |
| --- | --- | --- |
| `kloudchat-web` | 5173 → 80 | Static bundle, nginx proxying `/api` and `/llm` |
| `api` (`KCHAT_API_REPLICAS`, default 1) | internal only | All application logic; **the only process with the KloudLLM app key** |
| `kloudchat-db` | 5433 → 5432 | Postgres 16 |
| `kloudchat-print` | internal | Headless Chromium and LibreOffice: HTML to PDF, slide pictures; reachable from the API only |
| `kloudchat-media` | internal | Stock ffmpeg/ffprobe for audio/video understanding; reachable from the API only, reads uploads read-only |
| `kloudchat-init` | — | One-shot: hands the data directories to uid 1000 |
| `kloudchat-migrate` | — | One-shot: `alembic upgrade head` before any `api` replica starts |

`api` has no fixed container name and no published port — `web`'s nginx
reaches every replica by the compose service name. Reach the API through the
web container (`localhost:5173/api/…`), or one instance with
`docker compose exec api sh`.

```
./data/postgres     database files
./data/files        uploaded blobs and generated media
./data/uv-cache     MCP connector dependency cache
```

The API also mounts the host's `/proc` and `/sys/fs/cgroup` read-only for the
admin **Performance** page; remove both mounts to run without host figures.

The `kloudchat-init` container runs once before the API and exits.
Docker creates bind-mount directories as root and the API runs as uid 1000, so
it creates `files` and `uv-cache` and hands them over — without it, uploads
fail with "permission denied" on a first boot only. It and `kloudchat-migrate`
show up as `Exited (0)` in `docker compose ps -a`, which is the expected state.

Models are **not** part of this deployment. They live in
[`KloudLLM`](https://github.com/boanlab/KloudLLM) and are reached over one
gateway URL with an app key. The tools (search, fetch, code execution,
research, retrieval, OCR) are the optional `tools` profile of this repository,
reached over a second gateway URL — see [tools.md](tools.md). If either is
unavailable, sign-in, history, workspace and settings continue to work; model
calls and tools fail with an explicit "not connected".

## Prerequisites

- Docker Engine 24+ with Compose v2
- ~5 GB disk for images (the tools profile needs about 35 GB more), plus whatever uploads and generated media will need — an
  uploaded video can be hundreds of megabytes
- A TLS terminator in front (see below)
- Network reachability from the `api` containers to the KloudLLM gateway and the
  tools gateway. The browser needs no route to either.

## Install

```bash
git clone https://github.com/boanlab/KloudChat.git
cd KloudChat

cp .env.example .env

# a random value for each secret: signing key, key that seals stored secrets, database
for name in KCHAT_JWT_SECRET KCHAT_SECRET_KEY KCHAT_DB_PASSWORD; do
  sed -i "s/^$name=.*/$name=$(openssl rand -hex 32)/" .env
done
```

Compose does not run commands inside `.env`: a value written as `$(openssl …)` there is that
literal text, and the API refuses to start on it.

Then edit `.env`. At minimum:

```bash
KCHAT_COOKIE_SECURE=true                   # you are behind TLS
KCHAT_ENV=prod                             # the default, dev, serves the interactive API docs at /docs
KCHAT_CORS_ORIGINS=["https://kchat.example.com"]
KLOUDLLM_BASE_URL=http://<llm-host-ip>:8080      # the KloudLLM gateway
KLOUDLLM_APP_KEY=<key from KloudLLM: ./scripts/manage.sh app create --name kloudchat --admin>   # never the master key
TOOLS_BASE_URL=http://tools-gateway:8080          # the tools profile, if you run it
TOOLS_GATEWAY_KEY=<the tools gateway's key>       # the same, see tools.md
```

`KCHAT_DB_PASSWORD` is read when Postgres first initialises `./data/postgres`;
changing it afterwards does not change the stored password.

Every variable is described in [configuration.md](configuration.md). Which
model does which job, credits and policies are not `.env` settings: they are
chosen in the admin screen after the first start.

Then pin the images. `docker-compose.yml` ships `:latest`, which moves with
every push to main; a deployment wants a version tag:

```yaml
  migrate:
    image: boanlab/kloudchat-api:1.0.0
  api:
    image: boanlab/kloudchat-api:1.0.0
  print:
    image: boanlab/kloudchat-print:1.0.0
  media:
    image: boanlab/kloudchat-media:1.0.0
  web:
    image: boanlab/kloudchat-web:1.0.0
```

Then:

```bash
docker compose up -d
curl -fsS localhost:5173/api/health
```

Then open `http://localhost:5173` (or the TLS host name). Create the administrator either by signing up first (the first account becomes
administrator) or by setting `KCHAT_ADMIN_EMAIL` and `KCHAT_ADMIN_PASSWORD`
before the first start. Those two apply **only** when the database has no
accounts, so they cannot be used to reset a forgotten password later.

Finish in the UI, from the account menu's **System settings** (시스템 설정): the
KloudLLM gateway address and app key under **Proxy**, the tools gateway address
under **Features › Integrations › Tools gateway**, and use each field's
connection test. Then check **Model** (each surface's default) against the
models the gateway actually serves.

## TLS and reverse proxy

KloudChat does not terminate TLS. Put nginx, Caddy or a load balancer in front of
`kloudchat-web` and set `KCHAT_COOKIE_SECURE=true`.

Three requirements the proxy must satisfy:

**Do not buffer responses.** Answers stream token by token over SSE. A
buffering proxy makes them appear all at once, which reads as a hang.

**Allow long-lived responses.** A tool-using turn on a local model can run for
minutes; `CHAT_TIMEOUT_SEC` defaults to 900. The API writes an SSE comment
every 15 seconds while a turn is silent, so a proxy *idle* timeout of 60
seconds is fine — only a cap on the total response time has to be raised.

**Forward the client's address.** `X-Forwarded-For` is the only way KloudChat
learns who is connecting; without it every audit row, share visit and access
log line records the proxy. The `kloudchat-web` container then has to be told which
hops to believe — `KCHAT_TRUSTED_PROXIES`, and narrow it to this proxy's own
address wherever port 5173 is reachable by anyone else. See
[Behind a reverse proxy](configuration.md#behind-a-reverse-proxy).

```nginx
# At http level: $uri is the normalised path with the query string already
# stripped, which is what keeps access tokens out of the log (see below). No referer:
# it can carry a password reset code.
log_format KloudChat '$remote_addr - $remote_user [$time_local] '
                 '"$request_method $uri $server_protocol" $status $body_bytes_sent '
                 '"$http_user_agent"';

server {
  listen 443 ssl;
  http2 on;
  server_name kchat.example.com;

  ssl_certificate     /etc/letsencrypt/live/kchat.example.com/fullchain.pem;
  ssl_certificate_key /etc/letsencrypt/live/kchat.example.com/privkey.pem;

  # Generated media is fetched with the access token in the query string
  # (see SECURITY.md), so this vhost logs paths rather than full request lines.
  access_log /var/log/nginx/kchat.log KloudChat;

  location / {
    proxy_pass http://127.0.0.1:5173;
    proxy_http_version 1.1;
    proxy_set_header Host              $host;
    proxy_set_header X-Real-IP         $remote_addr;
    proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;

    # Streaming.
    proxy_buffering off;
    proxy_cache off;
    proxy_read_timeout 1h;

    client_max_body_size 216m;   # KCHAT_MAX_UPLOAD_MB + 16 MB, as the web container allows
  }
}
```

`client_max_body_size` must be at least `KCHAT_MAX_UPLOAD_MB` plus the
multipart wrapping (the web container's own nginx allows 16 MB more), or large
uploads fail at the proxy. The app shows a 413 from any hop as "file too large"
with the limit, but a file under the limit should never get one.

The web container sends `Content-Security-Policy`, `X-Content-Type-Options`,
`Referrer-Policy` and `Permissions-Policy` itself (`apps/web/security-headers.conf`).
It does not send `Strict-Transport-Security`, since it speaks plain HTTP; add
it at the TLS proxy once every service on that host name is served over HTTPS.

Also make sure that:

- **LiteLLM is not publicly reachable.** KloudChat's `/llm` route is the intended
  path to it, authenticated with per-user API keys.
- **Postgres stays on loopback.** Compose publishes it on `127.0.0.1:5433` for `psql` and
  backups on the host; `KCHAT_DB_BIND` widens that, so leave it unset.

## Video understanding

The `media` service runs ffmpeg for the API's video jobs ([apps/media](../apps/media/README.md)). It needs nothing beyond `docker compose up -d`; what to know when deploying:

- **Licence.** ffmpeg is LGPL/GPL. The image installs Debian's unmodified `ffmpeg` package and
  runs it as a separate program; no KloudChat code links or ships it (see `NOTICE`). Do not
  copy ffmpeg into the `api` image.
- **Isolation.** It joins only the `media` network (`internal: true`: no route out), mounts
  `./data/files` read-only, holds no secrets, and runs with a read-only root and `/tmp` in
  memory. Compose caps it at `KCHAT_MEDIA_CPUS` (4) and `KCHAT_MEDIA_MEMORY` (2 GB).
- **Models.** Speech goes to KloudLLM's `/v1/audio/transcriptions` (`local/whisper-large-v3`),
  pictures to the strict-local vision model chosen under **System settings › Features › Text
  from scans (OCR)**. Without a vision model
  videos are read for their speech only; without the worker (`KCHAT_MEDIA_URL=`) audio and
  video are transcribed whole at upload (up to Whisper's 25 MB), with no frames.
- **Size and proxies.** Audio and video go up in 8 MB pieces (`KCHAT_UPLOAD_PIECE_MB`) to
  `KCHAT_MAX_VIDEO_UPLOAD_MB` (500), so neither the web container's nginx nor a proxy in front
  needs a body limit above `KCHAT_MAX_UPLOAD_MB`; the player streams the original with HTTP
  Range, which a proxy passes through unchanged. Keep the disk in mind: a video stays on disk
  at its full size, with up to 120 keyframes (about 15 MB) beside it.
- **Load.** The job loop runs on every API replica and takes one video at a time per
  replica.

## Published images

`docker-compose.yml` runs these images; it builds nothing. They publish to
Docker Hub for `linux/amd64` and `linux/arm64`.

| Trigger | Tags |
| --- | --- |
| push to `main` | `:latest` |
| tag `v1.2.3` | `:1.2.3`, `:1.2`, `:latest` |
| tag `v1.2.3-rc1` | `:1.2.3-rc1` — a prerelease never moves `:latest` |

Version tags are immutable. `:latest` is not: both a release and a later push to
`main` write it, so it points at whichever happened most recently — after
tagging `v1.2.3`, the next merge moves `:latest` past it.

**Pin a version tag in production**, by editing the `image:` lines in
`docker-compose.yml`. `:latest` is only ever a convenience, and a pinned tag
committed to your deployment branch is a record of what is running.

Running a fork's own build means changing the `boanlab/` namespace on the same
lines to the Docker Hub account that published it.

To build from a checkout instead — a patch you have not published, or an
architecture with no published tag — overlay `docker-compose.build.yml`:

```bash
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
```

Those images are tagged `:local`, so a local build never occupies the cache
under a published version's name.

Only the image whose sources changed is rebuilt: a commit touching `apps/api/`
republishes `kloudchat-api` and leaves `kloudchat-web:latest` where it was. A tag
build publishes every image regardless, so a release always leaves a complete
set of tags behind.

Publishing from a fork needs two repository secrets — `DOCKERHUB_USERNAME` and
`DOCKERHUB_TOKEN` (an access token with Read & Write scope). The username
doubles as the image namespace, so no workflow edit is required.

## Backups

Two things are stateful and both matter: the database, and `data/files` (uploads and
generated media, which the database references by id). `scripts/backup.sh` takes both into
one dated directory. It needs `rsync` and the running `db` container. Run it daily from
root's crontab (`sudo crontab -e`), since docker creates `data` as root:

```cron
30 3 * * * cd /srv/kloudchat && bash scripts/backup.sh >> /var/log/kloudchat-backup.log 2>&1
```

| `.env` | Default | |
| --- | --- | --- |
| `KCHAT_BACKUP_DIR` | `data/backups` | Where backups go. The default is on the same disk as the data; use another disk or a mounted share in production. |
| `KCHAT_BACKUP_KEEP_DAYS` | `14` | Days a backup is kept. |

- Unchanged files are hard links to the previous backup, so a day costs the database dump
  and the new files. Use a filesystem that supports hard links; to copy backups elsewhere use
  `rsync -aH`.
- A failed run exits non-zero and removes no earlier backup. Watch the log, or the age of
  the newest directory.
- What users delete stays in the backups until they expire. The privacy policy draft has a
  blank for this period.

Restore into a fresh install, with an empty `./data/postgres`:

```bash
b=data/backups/<date>T<time>
docker compose up -d --wait db
docker compose exec -T db pg_restore -U kchat -d kchat --exit-on-error < $b/db.dump
mkdir -p data/files && sudo rsync -a --delete $b/files/ data/files/
docker compose up -d
```

(`-U` is `KCHAT_DB_USER`; the database is always `kchat`.) Try a restore on another host
before launch: a backup that has never been restored is not yet known to work.

`.env` is not in a backup by design. Keep `KCHAT_JWT_SECRET` and
`KCHAT_SECRET_KEY` in your secret store — restoring a database with a different
signing key invalidates every issued access token, and with a different
`KCHAT_SECRET_KEY` makes every stored secret (the KloudLLM app key, users' model keys,
connector credentials) unreadable. It also seals the audit trail: with another one the seals
start over, and administrators get an alert saying so.

## Upgrades

```bash
git pull                      # compose file and .env.example changes
$EDITOR docker-compose.yml    # bump the image tags to the new version
docker compose pull
docker compose up -d
docker compose logs migrate   # the migration's output
```

Migrations run automatically in the one-shot `migrate` container
(`alembic upgrade head`) before the `api` replicas start. Run `scripts/backup.sh`
first — Alembic has no down-migration guarantee here.

Rolling back means restoring that backup, not running a downgrade.

A `strict-local/<id>` name saved by an earlier version becomes `local/<id>`.
Conversations that used one stay internal-only (「내부 전용」). Agents, defaults
and preferences keep the model but not the restriction: when that model is full
and has an outside twin, a turn whose content may leave can be answered outside.
To keep a conversation inside, turn on 「내부 전용」 in it.

A conversation on Super Agent becomes an ordinary one: it keeps its stored model,
or the surface's default when it has none, and one on Super Agent (내부 전용)
stays internal-only. A Super Agent start, whether the administrator's or a
person's own, is replaced by the surface's default model; **new** conversations
are internal-only only when 「내부 전용」 is turned on in them. Check
**시스템 설정 › 모델** after the upgrade. API callers of `kloudchat/super-agent`
must name a model.

### Restarting the API without cutting answers

`docker compose up -d` recreates every `api` replica at once, so answers in
progress stop together. Each replica shuts down gracefully — it stops
accepting, gives open answers up to 120 s to finish, stores the rest as
interrupted (the reader gets 「중단됨」 and **다시 보내기**) and frees their
conversations — within the 150 s `stop_grace_period` in `docker-compose.yml`.
Keep that grace period when you write your own compose file; Docker's default
of 10 s kills answers mid-sentence.

To keep serving through an API-only deploy, replace the replicas one at a time:

```bash
docker compose pull api               # the new image under the same tag
bash scripts/rolling-restart-api.sh   # runs `migrate` first, then one replica at a time
```

For each replica the script starts a new one beside it, waits until it is
healthy, then stops the old one with the full grace period. It runs the
migrations while old replicas still serve, so use it only when the release's
migrations are additive; otherwise take the full `docker compose up -d` above.
By hand, the same thing for one replica:

```bash
docker compose up -d --no-deps --no-recreate --scale api=$((N + 1)) api
docker inspect -f '{{.State.Health.Status}}' <new container>   # until healthy
docker stop --time 150 <old container> && docker rm <old container>
```

While both run, the new replica is told the configured replica count
(`API_REPLICAS`), so with one configured replica **Stop** may not reach a turn
still running on the old one for those few seconds.

## Operational checks

```bash
curl -fsS localhost:5173/api/health
# {"status":"ok","litellm":"ok"}
```

`status` and `litellm` are reported separately on purpose: they are different
facts, and an operator has to be able to tell which side is down.
`"litellm":"unavailable"` with `"status":"ok"` means KloudChat is healthy and the
backend is not — sign-in and history still work.

`/api/health` answers `HEAD` too, for uptime probes that send it.

`docker compose ps` shows each container's health: `api` probes `/api/health`,
`web` its own `/version.json`, `print` `/health` (which starts a browser page and answers 503 once the container
holds more than 200 defunct processes).
Only `db` gates another service's start; the others are reported, not waited on.

Every API answer carries an `X-Request-ID` (a proxy's own plain id is kept), and
warnings and errors logged while serving it end in `[request_id=…]`. The web app
shows the id of a failed call under **기술 정보** on its error screen, and reports
uncaught browser errors to `POST /api/client-errors`, which only writes a
`kchat.client` log line (message, cut stack, page path, bundle version — never
message content or tokens):

```bash
docker compose logs api | grep -E 'request_id=<id>|kchat.client'
```

```bash
docker compose logs api --tail=100
docker compose ps
```

What is recorded where:

| Record | Where | Kept |
| --- | --- | --- |
| Sign-ins and sign-outs, failures, account, key, setting and policy changes, deletions, privacy decisions | Database, **Policy › Audit log** | As set under **Audit log retention** |
| Every API request: time, client address, account id, path, status, duration, request id | `data/logs/kloudchat-<date>.log` (`kchat.access`) | `KCHAT_LOG_KEEP_DAYS`, default 366 |
| A copy of every audit event, as JSON | The same file (`kchat.audit`) | The same |
| Web requests and the other containers | `docker compose logs <service>` | 10 files of 50 MB, until the container is replaced |

Dates are UTC, every `api` replica writes to the same file, and only its owner (uid 1000) and
root can read it. `data/logs` is not in
`scripts/backup.sh`.

To send the API's log to a log server as well, set `KCHAT_LOG_SYSLOG_URL` in `.env` and
recreate `api`:

```bash
KCHAT_LOG_SYSLOG_URL=tls://logs.example.com:6514    # or tcp://…:514, udp://…:514
```

Lines are RFC 5424, newline-terminated over TCP and TLS; audit events use the `authpriv`
facility with the JSON as the message, the rest `local0`. TLS checks the server's
certificate against the system CAs, or a mounted file: `tls://…:6514?ca=/path/in/container`.
While the server is unreachable up to 20,000 lines wait in memory, and after five minutes
administrators get a security alert. UDP cannot tell whether lines arrive.

A log server on another host is also what settles a dispute about the audit log: whoever
controls this host holds the key that seals the audit events
([Policy](../website/docs/admin/policy.md)). Log lines hold IP addresses, account ids and
account emails, so treat them as personal data, and keep the periods in the privacy policy in
step with these settings.

Non-destructive integration checks against a live stack:

```bash
API=https://<service-address>/api bash scripts/smoke-test.sh
```

Without `API` the scripts call `http://localhost:5173/api`, the web container. Each run creates its own accounts, exercises auth, approval, rotation and
suspension, then deletes what it created. The policy check changes the prohibited-topic
settings for a few seconds and puts them back. It does not touch existing users or
conversations. Administrator credentials come from `.env`
(`KCHAT_ADMIN_EMAIL` / `KCHAT_ADMIN_PASSWORD`, or `ADMIN_EMAIL` / `ADMIN_PASS`
if the account differs). The first sign-in changes the bootstrap password, so set
`ADMIN_PASS` to the new one afterwards; exporting `ADMIN_EMAIL` and `ADMIN_PASS` overrides
them for one run.

## Scaling notes

The API scales horizontally: set `KCHAT_API_REPLICAS` and `docker compose up -d`.

- **Migrations** run once, in `migrate`, before any replica starts.
- **Runtime settings** are cached in-process for 15 seconds and invalidated on
  write, so a change made on one replica reaches the others within that window.
  Governance is read fresh for every egress decision.
- **The stop signal** is broadcast over Postgres `NOTIFY` when there is more
  than one replica (`services/stop_signal.py`), so **Stop** reaches whichever
  replica is streaming the turn. A turn is claimed on its session row, so two
  replicas cannot answer the same conversation at once.
- **The database pool** is per replica; replicas × (`DB_POOL_SIZE` +
  `DB_MAX_OVERFLOW`) must stay under Postgres's `max_connections`.

Headroom is mostly about concurrent streaming turns: each holds an upstream
HTTP connection for as long as the answer takes. The database is not the
bottleneck at small-team scale.

## Process reaping

`api`, `print` and `media` run with `init: true`: Compose puts a minimal init process at
PID 1 to reap orphaned children. Without it, the application server (uvicorn) is PID 1 and
never waits for grandchildren such as the helpers LibreOffice starts, so defunct processes
pile up until the container's pid limit is reached and new programs fail to start. The
printer also starts each helper in its own process group and kills the whole group on
timeout. If you run the images without Compose, pass `--init` to `docker run`.
