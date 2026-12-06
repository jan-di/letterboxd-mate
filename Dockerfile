# syntax=docker/dockerfile:1

# --- Frontend build -----------------------------------------------------------------------
FROM node:26-alpine AS frontend
RUN npm install -g pnpm@12
WORKDIR /frontend
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
RUN pnpm build

# --- Backend deps + package ---------------------------------------------------------------
FROM python:3.15-slim AS backend
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock backend/.python-version ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/src ./src
RUN uv sync --frozen --no-dev --no-editable

# --- Runtime ------------------------------------------------------------------------------
FROM python:3.15-slim
RUN useradd --system --uid 1000 --no-create-home mate
WORKDIR /app
COPY --from=backend /app/.venv /app/.venv
COPY --from=frontend /frontend/dist /app/static
ENV PATH="/app/.venv/bin:$PATH" MATE_STATIC_DIR=/app/static PYTHONUNBUFFERED=1
USER mate
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=30s CMD python -c "import urllib.request as u; u.urlopen('http://localhost:8000/api/health')"
# The background worker is the same image with `mate worker` as command (see README); the HTTP check above
# does not apply to it, give it `mate worker --check` as its health check instead.
# Serves (migrates on startup) API + frontend. Operator commands: `docker exec <c> mate user create ...`
CMD ["mate", "serve"]
