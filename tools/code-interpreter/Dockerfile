# Pinned by digest: `:main` moves, and this container runs user code.
# To move it: docker buildx imagetools inspect ghcr.io/usnavy13/librecodeinterpreter:main
FROM ghcr.io/usnavy13/librecodeinterpreter:main@sha256:670f50425a66ed9b410f5ae1209b526f6254abe269ff2b1c479485923bb5e064

# Security fixes newer than the pinned base image
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*

COPY fonts/NanumGothic-Regular.ttf /usr/share/fonts/truetype/NanumGothic-Regular.ttf

# NanumGothic as the matplotlib default, for Korean chart labels.
RUN MPLRC="$(python3 -c 'import matplotlib; print(matplotlib.matplotlib_fname())')" && \
    sed -i -E '/^#?[[:space:]]*font\.family[[:space:]]*:/d; /^#?[[:space:]]*font\.sans-serif[[:space:]]*:/d; /^#?[[:space:]]*axes\.unicode_minus[[:space:]]*:/d' "$MPLRC" && \
    printf 'font.family: sans-serif\nfont.sans-serif: NanumGothic, DejaVu Sans, sans-serif\naxes.unicode_minus: False\n' >> "$MPLRC" && \
    fc-cache -f >/dev/null 2>&1 || true

# PDF libraries for file skills, baked into the system interpreter the nsjail sandbox runs
# (/usr/bin/python3 -> /usr/local/lib/python3.12/dist-packages); the sandbox has no network.
# The base image's `pdfminer` package shadows pdfminer.six (`pdfminer.high_level` ImportError):
# drop it, then restore pdfminer.six's files.
RUN pip uninstall -y --break-system-packages pdfminer && \
    pip install --no-cache-dir --break-system-packages --force-reinstall --no-deps pdfminer.six==20260107 && \
    pip install --no-cache-dir --break-system-packages pdfplumber==0.11.10 pypdf==6.21.4 pypdfium2==5.14.0 \
        "pillow>=13.0.0" "urllib3>=2.8.0" "soupsieve>=2.8.4" "python-engineio>=4.13.2" \
        "anyio>=4.14.2" "brotli>=1.2.1" "cairosvg>=2.9.1" "certifi>=2026.10.18" "msgpack>=1.2.3" \
        "python-multipart>=0.0.30" "python-socketio>=5.16.2" "starlette>=1.3.1,<2" && \
    python3 -c "import pypdf, pdfplumber, pdfminer.high_level, PyPDF2, pandas, openpyxl"

# KloudChat runs Python only: the other languages' toolchains and packages go
RUN rm -rf /usr/local/go /usr/local/cargo /usr/local/rustup /usr/lib/node_modules \
    /opt/java /opt/composer /root/go

# LibreOffice inside the Python sandbox, where /proc is an empty directory: its launcher checks
# only that /proc/version exists, and it binds a Unix socket to talk to itself. `bind` stays
# blocked where a sandbox has a network; without one there is no interface to listen on.
RUN rm -f /usr/bin/soffice /usr/bin/libreoffice && ln -s /usr/local/bin/soffice /usr/bin/soffice && \
    ln -s /usr/local/bin/soffice /usr/bin/libreoffice && \
    touch /var/lib/code-interpreter/empty_proc/version && \
    grep -qF 'if normalized_lang == "bash":' /app/src/services/sandbox/nsjail.py && \
    sed -i 's/if normalized_lang == "bash":/if normalized_lang == "bash" or not network:/' \
        /app/src/services/sandbox/nsjail.py

# Per-sandbox cgroup v2 limits: docker-compose.tools.yml sets `command: [cgroup-init, ...]` and
# `NSJAIL_BINARY=/usr/local/bin/nsjail-memcg`.
COPY --chmod=755 bin/cgroup-init bin/nsjail-memcg bin/soffice /usr/local/bin/

RUN rm -rf /root/.cache/matplotlib /home/*/.cache/matplotlib 2>/dev/null || true
