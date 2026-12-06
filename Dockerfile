# syntax=docker/dockerfile:1
FROM node:26-bookworm-slim AS frontend

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY assets ./assets
COPY templates ./templates
COPY renderer ./renderer
RUN npm run build:css

FROM python:3.14.10-slim AS dev

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:/usr/local/bin:$PATH" \
    DEBUG=true

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    git \
    libatomic1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /uvx /bin/
COPY --from=frontend /usr/local/bin/node /usr/local/bin/node
# Fails the build when the copied node binary cannot start (a missing shared library).
RUN node --version

COPY pyproject.toml uv.lock /opt/deps/
WORKDIR /opt/deps
RUN uv sync --frozen --no-dev --no-install-project

COPY --from=frontend /app/node_modules /opt/node/node_modules

WORKDIR /app

EXPOSE 8000

COPY tools/docker-dev-entrypoint.sh /usr/local/bin/docker-dev-entrypoint.sh
RUN chmod +x /usr/local/bin/docker-dev-entrypoint.sh

ENTRYPOINT ["docker-dev-entrypoint.sh"]
CMD ["web"]

FROM python:3.14.10-slim AS production

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    SQLITE_PATH=/app/data/db.sqlite3 \
    DEBUG=false

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    git \
    libatomic1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /uvx /bin/
COPY --from=frontend /usr/local/bin/node /usr/local/bin/node
# Fails the build when the copied node binary cannot start (a missing shared library).
RUN node --version

COPY pyproject.toml uv.lock /app/
RUN uv sync --frozen --no-dev --no-install-project

COPY . /app
COPY --from=frontend /app/node_modules /app/node_modules
COPY --from=frontend /app/static/css/site.css /app/static/css/site.css

RUN DEBUG=true \
    SECRET_KEY=build-only-not-for-runtime \
    IDENTITY_JWKS_URL=http://localhost:8000/.well-known/jwks.json \
    uv run python manage.py collectstatic --noinput --skip-checks

RUN useradd --create-home --shell /bin/bash appuser \
    && mkdir -p /app/data \
    && chown -R appuser:appuser /app \
    && chmod +x /app/tools/docker-entrypoint.sh

ENV PATH="/app/.venv/bin:$PATH"

VOLUME ["/app/data"]

EXPOSE 8000

# Coolify and Docker pick this up with no config. Worker mode passes (see the script).
# start-period covers migrations on first boot; start-interval probes every 5s during it,
# so a new deploy turns healthy quickly.
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --start-interval=5s --retries=3 \
  CMD ["python", "/app/tools/healthcheck.py"]

USER appuser

ENTRYPOINT ["/app/tools/docker-entrypoint.sh"]
