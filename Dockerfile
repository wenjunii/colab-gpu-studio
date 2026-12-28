FROM node:22-alpine AS web
WORKDIR /web
COPY web/package*.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim AS python-deps
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /bin/uv
# Build the pinned Pillow source with the codecs Studio uses.
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libjpeg-dev libwebp-dev zlib1g-dev && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-python-downloads --no-cache

FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    libjpeg62-turbo libwebp7 libwebpdemux2 libwebpmux3 zlib1g && rm -rf /var/lib/apt/lists/*
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app/api PATH="/app/.venv/bin:$PATH"
WORKDIR /app
COPY --from=python-deps /app/.venv /app/.venv
COPY api/ ./api/
COPY scripts/ ./scripts/
COPY migrations/ ./migrations/
COPY alembic.ini ./
COPY --from=web /web/dist ./web/dist
RUN groupadd -g 10001 studio && useradd -u 10001 -g studio -d /data studio && mkdir /data && chown studio:studio /data
USER studio
EXPOSE 8788
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8788","--no-access-log"]
