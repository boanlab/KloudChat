# slim, not alpine: argon2-cffi and asyncpg ship glibc wheels; musl builds them
# from source.
FROM python:3.15-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv

# tzdata: the configured `timezone` setting (monthly credit reset, model date).
# curl/git: uv fetches PEP 723 script dependencies on first run.
# fonts-nanum: embedded in exported PDFs; reportlab's CID fonts render Korean
# only where the viewer ships the Adobe-Korea1 CMaps. fonts-dejavu-core: accented Latin
# names (ř, ő, ễ) the Nanum faces lack.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata curl ca-certificates git fonts-nanum \
       fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

# Pretendard, the figure face, so labels are measured with the widths the renderer draws.
# Same pinned release as the print image (SIL Open Font License 1.1); fetched at build.
ARG PRETENDARD_VERSION=1.3.9
RUN apt-get update && apt-get install -y --no-install-recommends unzip \
    && curl -fsSL -o /tmp/pretendard.zip \
      "https://github.com/orioncactus/pretendard/releases/download/v${PRETENDARD_VERSION}/Pretendard-${PRETENDARD_VERSION}.zip" \
    && mkdir -p /usr/share/fonts/opentype/pretendard \
    && unzip -j -o /tmp/pretendard.zip "public/static/Pretendard-Regular.otf" "public/static/Pretendard-Bold.otf" \
      -d /usr/share/fonts/opentype/pretendard \
    && rm /tmp/pretendard.zip \
    && apt-get purge -y unzip && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*

# Title faces for the words set on pictures from an in-house model (services/image_text.py),
# beside Nanum above. SIL Open Font License 1.1, from Google Fonts at a pinned commit; the
# licence text of each family is kept with its files. Listed in NOTICE.
ARG GOOGLE_FONTS_COMMIT=06bfe0d62a98375cb09c942fa18e68bd32cff057
RUN set -e; base="https://raw.githubusercontent.com/google/fonts/${GOOGLE_FONTS_COMMIT}/ofl"; \
    dir=/usr/share/fonts/truetype/kloudchat; mkdir -p "$dir"; \
    for pair in blackhansans:BlackHanSans-Regular dohyeon:DoHyeon-Regular jua:Jua-Regular \
                gaegu:Gaegu-Bold nanumbrushscript:NanumBrushScript-Regular \
                yeonsung:YeonSung-Regular; do \
      family="${pair%%:*}"; file="${pair##*:}"; \
      curl -fsSL -o "$dir/$file.ttf" "$base/$family/$file.ttf"; \
      curl -fsSL -o "$dir/$file.OFL.txt" "$base/$family/OFL.txt"; \
    done

# MCP stdio servers: PEP 723 scripts and PyPI servers via uv/uvx, the MCP
# project's reference servers via node/npx.
COPY --from=ghcr.io/astral-sh/uv:0.5.29 /uv /uvx /usr/local/bin/
COPY --from=node:22-slim /usr/local/bin/node /usr/local/bin/node
COPY --from=node:22-slim /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx
# The node image's npm carries older dependencies with known flaws.
ARG NPM_VERSION=12.2.3
# Newest tar npm runs on: tar 8 drops the stream interface npm extracts with.
ARG TAR_VERSION=7.5.24
RUN npm install -g --no-audit --no-fund "npm@${NPM_VERSION}" \
    && cd /tmp && npm pack --silent "tar@${TAR_VERSION}" \
    && dir=/usr/local/lib/node_modules/npm/node_modules/tar && rm -rf "$dir" && mkdir "$dir" \
    && tar -xzf "tar-${TAR_VERSION}.tgz" -C "$dir" --strip-components=1 && rm "tar-${TAR_VERSION}.tgz" \
    && npm --version && npx --version && npm cache clean --force

# Dependencies read from pyproject so the two lists cannot drift. pip removed after use:
# connectors install through uv, and pip vendors an old setuptools.
COPY pyproject.toml ./
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']))" > /tmp/requirements.txt \
    && pip install --no-cache-dir -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt \
    && pip uninstall -y pip

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

# Uploaded blobs (compose mounts a volume over it) and the uv/npm caches for
# connector dependencies; all must be writable by the runtime user.
ENV UV_CACHE_DIR=/srv/data/uv-cache \
    NPM_CONFIG_CACHE=/srv/data/npm-cache
RUN mkdir -p /srv/data/files /srv/data/uv-cache /srv/data/npm-cache \
    && useradd --uid 1000 --create-home kchat \
    && chown -R kchat:kchat /srv
USER kchat

EXPOSE 8100
# --timeout-graceful-shutdown: answers in progress get a bounded time on SIGTERM; give the
# container a stop timeout above it (compose: stop_grace_period).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8100", "--timeout-graceful-shutdown", "120"]
