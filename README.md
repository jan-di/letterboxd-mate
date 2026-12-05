# letterboxd-mate

Personal Letterboxd companion (Kinoheld cinema data + Telegram), with a small web UI.
Invite-only, built for a handful of users.

**Stack:** Python 3.15 · FastAPI · SQLAlchemy 2 (async) + Alembic · Postgres · React + Vite · uv · pnpm

## Layout

| Path | What |
| --- | --- |
| `backend/` | FastAPI app, `mate` operator CLI, migrations, tests |
| `frontend/` | React SPA (login, register via invite, home) |
| `Dockerfile` | One image: builds the SPA, serves it from the API process |
| `compose.yaml` | Dev Postgres |

## Local development

In VS Code: install the recommended extensions, copy the env file (first command below), then click
**▶ Start Dev** in the status bar (or run the task *Start all Dev Services*). It starts Postgres,
the backend and the frontend, each in its own terminal. The CLI/manual steps are:

```sh
cp backend/.env.example backend/.env
docker compose up -d db                  # Postgres

cd backend
uv sync
uv run mate user create jan --admin      # prompts for password
uv run mate serve --reload --port 8000

cd ../frontend                           # second terminal
pnpm install
pnpm dev                                 # http://localhost:5173, proxies /api to :8000
```

Postgres data lives in `docker/data/postgres/` (bind mount, gitignored). To reset the dev database:
`docker compose down && rm -rf docker/data`.

Tests: `cd backend && uv run pytest` (needs the compose Postgres; override with `MATE_TEST_DATABASE_URL`).
Lint: `uv run ruff check . && uv run ruff format .`

## Operating

```sh
mate user create NAME [--admin]     mate user list      mate user set-password NAME     mate user set-admin NAME [--revoke]
mate invite create --note "Anna"    mate invite list    mate invite revoke ID
mate serve                          mate db upgrade   (manual; serve migrates on startup)
```

`mate invite create` prints a one-time link (`<MATE_PUBLIC_URL>/register?token=…`). The invitee
chooses their own username and password there. Links expire (default 72h) and work once.

## Configuration

All via `MATE_*` environment variables (a `backend/.env` file is read in development). See `backend/.env.example`.

| Variable | Default | Notes |
| --- | --- | --- |
| `MATE_DATABASE_URL` | required | `postgresql://user:pass@host/db` |
| `MATE_PUBLIC_URL` | `http://localhost:5173` | Used for invite links; `https://` turns on Secure cookies |
| `MATE_SESSION_TTL_DAYS` | 30 | |
| `MATE_INVITE_TTL_HOURS` | 72 | |
| `MATE_AUTO_MIGRATE` | true | Apply pending migrations on every startup (any way of starting the app) |
| `MATE_STATIC_DIR` | unset | Built frontend; set to `/app/static` in the image |
| `MATE_LETTERBOXD_CLIENT_ID`, `MATE_LETTERBOXD_CLIENT_SECRET` | unset | Letterboxd API credentials (client credentials flow); without them, adding Letterboxd users is unavailable |
| `MATE_KINOHELD_URL` | `https://next-live.kinoheld.de/graphql` | Kinoheld GraphQL endpoint (no credentials needed) |
| `MATE_TELEGRAM_BOT_TOKEN` | unset | Used in later steps |

## Deployment

```sh
docker build -t letterboxd-mate .
docker run --env-file .env.prod -p 8000:8000 letterboxd-mate
```

The app applies pending migrations on startup. The `compose.yaml` Postgres is for development only; in production point `MATE_DATABASE_URL` at your own database.
Run it behind a TLS-terminating reverse proxy and set `MATE_PUBLIC_URL` to the `https://` address.

## Security notes

- Passwords: Argon2id. Sessions: random token in an HttpOnly, SameSite=Lax cookie; only its SHA-256
  is stored in Postgres, so sessions are revocable and a DB leak doesn't expose live tokens.
- CSRF: state-changing `/api` calls must carry `X-Mate-CSRF: 1` (the SPA does this).
- Login throttle: 5 failures per username per 15 min, in memory (single process; resets on restart).
