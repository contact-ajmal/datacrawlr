# syntax=docker/dockerfile:1.7
ARG PYTHON_VERSION=3.12

# ---------------------------------------------------------------------------
# Stage 1: builder — resolve and install dependencies into /opt/venv.
# ---------------------------------------------------------------------------
FROM python:${PYTHON_VERSION}-slim-bookworm AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:$PATH

# Pull a pinned uv binary; keeps build inputs deterministic.
COPY --from=ghcr.io/astral-sh/uv:0.9.27 /uv /usr/local/bin/uv

# A handful of deps (e.g. asyncpg) build C extensions; install build tools.
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 1) Install dependencies *only* (no project) so dep changes don't force
#    project re-installs and vice versa. uv.lock pins the closure.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv venv "$VIRTUAL_ENV" \
    && uv sync --frozen --no-install-project --extra dev

# 2) Copy source and install the project itself. README.md is referenced
#    from pyproject.toml's [project].readme so it has to be present at
#    build time even though it isn't shipped in the wheel.
COPY README.md ./
COPY src ./src
COPY alembic ./alembic
COPY alembic.ini ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --extra dev


# ---------------------------------------------------------------------------
# Stage 2: runtime — slim image with the venv + source, run as non-root.
# ---------------------------------------------------------------------------
FROM python:${PYTHON_VERSION}-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    VIRTUAL_ENV=/opt/venv \
    PATH=/opt/venv/bin:$PATH

# libpq is required by psycopg-style drivers; curl is handy for healthchecks.
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl libpq5 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system app \
    && useradd --system --gid app --home-dir /app --shell /usr/sbin/nologin app \
    && install -d -o app -g app /app \
    && install -d -o app -g app /tmp/prom_multiproc

WORKDIR /app

COPY --from=builder /opt/venv /opt/venv
COPY --from=builder --chown=app:app /app/src /app/src
COPY --from=builder --chown=app:app /app/alembic /app/alembic
COPY --from=builder --chown=app:app /app/alembic.ini /app/alembic.ini
COPY --chown=app:app pyproject.toml /app/pyproject.toml

USER app

EXPOSE 8000

CMD ["uvicorn", "datacrawlr.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
