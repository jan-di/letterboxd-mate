# letterboxd-mate

Personal Letterboxd companion: Kinoheld cinema data + Telegram interaction/notifications, with a
small web UI for configuration. Invite-only, 5–10 users total, so favour simplicity over scale
(in-memory throttling, Postgres-backed sessions and caching are deliberate).

## Specs (binding)

The product concept lives in `docs/spec/` (start with `docs/spec/README.md`): Workspaces, members and
roles, Letterboxd users, channels, actions. These specs are **authoritative**.

- Read the relevant spec before designing or changing business logic, models, API or UI.
- Follow them exactly. If something needs to deviate, change the spec first (in the same change)
  and tell the user; never diverge silently.
- Specs are written ahead of the code and may describe things not implemented yet. Parts marked
  *Placeholder* or *Open question* must be specified with the user before they are implemented.
- Use the spec terminology (Workspace, Member, Channel, Action, ...) in code, API and UI.

## Stack

- Backend: Python 3.15, FastAPI, SQLAlchemy 2 (async, asyncpg), Alembic, Typer CLI (`mate`). Managed with **uv**.
- Frontend: React + Vite + TypeScript SPA, react-router. Managed with **pnpm**.
- DB: Postgres. Deploy: one Docker image serving the API and the built SPA (same origin).

## Layout

- `backend/src/letterboxd_mate/` – `app.py` (app factory, CSRF guard, SPA serving), `config.py`
  (`MATE_*` settings), `models.py`, `services/` (business logic, no HTTP), `api/` (routes, deps),
  `worker.py` (background worker: scheduler + task executor, `mate worker`), `cli.py`, `migrations/` (Alembic, lives inside the package).
- `backend/tests/` – pytest against a real Postgres (`mate_test` database, created by the test suite if missing).
- `frontend/src/` – `api.ts` (fetch client), `auth.tsx`, `pages/`.

## Commands

```sh
docker compose up -d db                      # dev Postgres
cd backend && uv sync
uv run pytest                                # tests
uv run ruff check . && uv run ruff format .  # lint + format
uv run mate --help                           # operator CLI
cd frontend && pnpm install && pnpm dev      # :5173, proxies /api to :8000
pnpm build                                   # typecheck + build
```

## Conventions

- Settings: only via `MATE_*` env vars (`config.py`); document new ones in `backend/.env.example` and README.
- The app applies pending Alembic migrations on startup (`MATE_AUTO_MIGRATE`), so never rely on a manual step.
- Schema changes: add an Alembic migration (`alembic revision --autogenerate` via
  `letterboxd_mate.migrate.alembic_config()`), review it, and keep tests running through migrations.
- Services take an `AsyncSession` and don't commit; routes/CLI own the transaction.
- State-changing `/api` requests require the `X-Mate-CSRF: 1` header (the SPA client sets it).
- Tokens (sessions, invites) are stored hashed; never log or store raw tokens.
- Registration is invite-only: users are created via `mate user create` or an invite link.
- Changelog: record relevant changes (new functionality, notable fixes, changes of business logic) in
  `CHANGELOG.md` under `## [Unreleased]` ([Keep a Changelog](https://keepachangelog.com/en/1.1.0/) format:
  Added / Changed / Deprecated / Removed / Fixed / Security), in the same change. Skip purely internal
  refactorings, tests and formatting.
