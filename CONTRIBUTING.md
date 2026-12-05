# Contributing

Thanks for helping out! This covers local setup and development. For what the project is, see the
[README](README.md).

## Ground rules

- The product concept in [docs/spec/](docs/spec/README.md) is **binding**. Read the relevant spec before changing
  business logic, models, API or UI. If something needs to deviate, change the spec in the same change.
- Record relevant changes (new functionality, notable fixes, changes of business logic) in
  [CHANGELOG.md](CHANGELOG.md) under `[Unreleased]`.
- Project conventions and code layout are described in [AGENTS.md](AGENTS.md).

**Stack:** Python 3.15 · FastAPI · SQLAlchemy 2 (async) + Alembic · Postgres · React + Vite · uv · pnpm

## Layout

| Path | What |
| --- | --- |
| `backend/` | FastAPI app, `mate` operator CLI, migrations, tests |
| `frontend/` | React SPA |
| `docs/spec/` | The binding specification |
| `Dockerfile` | One image: builds the SPA, serves it from the API process |
| `compose.yaml` | Dev Postgres |

## Local development

In VS Code: install the recommended extensions, copy the env file (first command below), then click
**▶ Start Dev** in the status bar (or run the task *Start all Dev Services*). It starts Postgres,
the backend, the worker and the frontend, each in its own terminal. The CLI/manual steps are:

```sh
cp backend/.env.example backend/.env
docker compose up -d db                  # Postgres

cd backend
uv sync
uv run mate user create jan --admin      # prompts for password
uv run mate serve --reload --port 8000
uv run mate worker --reload              # second terminal: background worker, restarts on code changes

cd ../frontend                           # another terminal
pnpm install
pnpm dev                                 # http://localhost:5173, proxies /api to :8000
```

Postgres data lives in `docker/data/postgres/` (bind mount, gitignored). To reset the dev database:
`docker compose down && rm -rf docker/data`.

Tests: `cd backend && uv run pytest` (needs the compose Postgres; override with `MATE_TEST_DATABASE_URL`).
Lint: `uv run ruff check . && uv run ruff format .`

See the [README](README.md) for configuration (`MATE_*` variables) and the operator CLI.
