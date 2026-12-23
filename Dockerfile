# Multi-stage Dockerfile for API, Ingestion Worker, and Migration Job.
# Build context must be repository root.

FROM node:22.14-alpine AS web-builder
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12.8-slim-bookworm AS runtime
WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    STATIC_DIR=/app/app/static

RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.6.14 /uv /usr/local/bin/uv

COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --frozen --no-dev --no-install-project

COPY lumen_rag ./lumen_rag
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./
COPY scripts ./scripts
COPY data ./data
COPY --from=web-builder /web/dist ./app/static

RUN uv sync --frozen --no-dev

RUN useradd --create-home --uid 1000 ekp \
    && mkdir -p /app/.data/objects \
    && chown -R ekp:ekp /app

USER ekp

ENV PATH="/app/.venv/bin:${PATH}"
EXPOSE 8080

ENTRYPOINT ["python", "-m", "app.entrypoint"]
