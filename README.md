<p align="center">
  <img src="frontend/public/favicon.svg" alt="letterboxd-mate logo" width="96" height="96">
</p>

<h1 align="center">letterboxd-mate</h1>

<p align="center">A personal Letterboxd companion: cinema program and Letterboxd activity, delivered via Telegram.</p>

## What is it?

letterboxd-mate combines [Letterboxd](https://letterboxd.com) with cinema data from
[Kinoheld](https://www.kinoheld.de) and notifies you through Telegram. A small web UI is used to
configure it.

- **Sets** bundle everything that belongs together: members (Managers and Viewers), the
  Letterboxd users being observed, channels and actions.
- **Letterboxd users** are the accounts a Set keeps an eye on.
- **Channels** are where messages go, e.g. a Telegram chat.
- **Actions** are what a Set does, e.g. posting the cinema program for the films you care about.

It is invite-only and built for a handful of users, so it favours simplicity over scale. The full
product concept is in [docs/spec/](docs/spec/README.md).

## Contributing

Local setup, development workflow and conventions are in [CONTRIBUTING.md](CONTRIBUTING.md).
Notable changes are listed in [CHANGELOG.md](CHANGELOG.md).

## Operating

```sh
mate user create NAME [--admin]     mate user list      mate user set-password NAME     mate user set-admin NAME [--revoke]
mate invite create --note "Anna"    mate invite list    mate invite revoke ID
mate serve                          mate db upgrade   (manual; serve migrates on startup)
mate worker [--reload|--check]      (background worker; exactly one, see below)
```

`mate worker` runs the scheduler and the task queue ([docs/spec/worker.md](docs/spec/worker.md)). In
production it is a **second container** from the same image (`command: mate worker`), with the same
environment as the API. Run exactly one; a second one refuses to start. It does not migrate: start the
API first (it waits up to a minute for the schema). In development run `uv run mate worker --reload` (restarts on code changes) in
another terminal. Admins see the worker's heartbeat and all tasks under *Admin → Tasks*;
`mate worker --check` exits 0 if the worker is alive and 1 otherwise, which makes it the container
health check of the worker (e.g. `HEALTHCHECK --start-period=60s CMD mate worker --check`, or the
equivalent in your orchestrator). The image's built-in health check is the API's (`GET /api/health`, which
also queries the database), so the worker container must override it; [docker/compose.yml](docker/compose.yml)
sets both.

### Monitoring

With `MATE_METRICS_TOKEN` set the API serves `GET /metrics` (OpenMetrics if the scraper asks for it, else the
Prometheus text format):

```yaml
scrape_configs:
  - job_name: letterboxd-mate
    authorization: {credentials: "<MATE_METRICS_TOKEN>"}   # sent as a Bearer token
    static_configs: [{targets: ["localhost:8000"]}]
```

It exposes the API's HTTP request counts and durations (`mate_http_*`, by route template) and, read from the
database on each scrape, the state of the whole system including the worker, which has no port of its own:
`mate_db_up`, `mate_worker_up`, `mate_worker_heartbeat_age_seconds`, `mate_tasks{queue,status}`,
`mate_tasks_oldest_due_age_seconds` (worker backlog), `mate_tasks_failed_last_hour`, and inventory gauges
(`mate_users`, `mate_sets`, `mate_actions`, `mate_channels`, ...). Sensible alerts: `mate_worker_up == 0`,
`mate_db_up == 0`, a growing `mate_tasks_oldest_due_age_seconds`.

`mate invite create` prints a one-time link (`<MATE_PUBLIC_URL>/register?token=…`). The invitee
chooses their own username and password there, or registers with single sign-on (OIDC), depending on the
enabled login methods. Links expire (default 72h) and work once. Users can add a password or further SSO
connections later on their profile page.

### Single sign-on (OIDC)

Password login and OIDC are enabled independently (see [docs/spec/auth.md](docs/spec/auth.md)); a user can have
both. Register `<MATE_PUBLIC_URL>/api/auth/oidc/callback` as redirect URI at your provider. An SSO account is
never created or linked by login alone: it needs an invite, or the user connects it on their profile page.
For local development `docker compose up -d oidc-mock` starts a mock provider (personas in
`docker/oidc-mock/users.yaml`); enable it with the commented OIDC lines of `backend/.env.example`.
To bootstrap an SSO-only admin: `mate invite create`, register through the link, then `mate user set-admin NAME`.

## Configuration

All via `MATE_*` environment variables (a `backend/.env` file is read in development). See `backend/.env.example`.

| Variable | Default | Notes |
| --- | --- | --- |
| `MATE_DATABASE_URL` | required | `postgresql://user:pass@host/db` |
| `MATE_PUBLIC_URL` | `http://localhost:5173` | Used for invite links; `https://` turns on Secure cookies |
| `MATE_PASSWORD_LOGIN` | false | Allow username/password login and registration. Both login methods are off by default; the app refuses to start unless at least one is enabled |
| `MATE_OIDC_ENABLED` | false | Allow OIDC single sign-on; requires the three settings below |
| `MATE_OIDC_ISSUER`, `MATE_OIDC_CLIENT_ID`, `MATE_OIDC_CLIENT_SECRET` | unset | The provider and the client registered there |
| `MATE_OIDC_NAME` | `OIDC` | Label of the login button |
| `MATE_OIDC_SCOPES` | `openid profile email` | |
| `MATE_SESSION_TTL_DAYS` | 30 | |
| `MATE_INVITE_TTL_HOURS` | 72 | |
| `MATE_AUTO_MIGRATE` | true | Apply pending migrations on every startup (any way of starting the app) |
| `MATE_STATIC_DIR` | unset | Built frontend; set to `/app/static` in the image |
| `MATE_LETTERBOXD_CLIENT_ID`, `MATE_LETTERBOXD_CLIENT_SECRET` | unset | Letterboxd API credentials (client credentials flow); without them, adding Letterboxd users is unavailable |
| `MATE_KINOHELD_URL` | `https://next-live.kinoheld.de/graphql` | Kinoheld GraphQL endpoint (no credentials needed) |
| `MATE_METRICS_TOKEN` | unset | Enables `GET /metrics` (Prometheus/OpenMetrics) for scrapers sending `Authorization: Bearer <token>`; unset, the endpoint does not exist. Use a long random value, e.g. `openssl rand -hex 32` |
| `MATE_TELEGRAM_BOT_TOKEN` | unset | The app's one Telegram bot (from @BotFather), used by the API and the worker. Without it Telegram channels cannot be added. Only the worker polls its updates, and only while a channel is being connected; do not run another process that polls the same bot |
| `MATE_TELEGRAM_BOT_NAME` | `Letterboxd Mate` | Display name of the bot (max. 64 characters); a name set in @BotFather is overwritten. The worker sets the rest of the bot's profile (picture, descriptions incl. `MATE_PUBLIC_URL`, commands, no default admin rights) on every start, so use a bot of its own per environment |

## Deployment

```sh
docker build -t letterboxd-mate .
docker run --env-file .env.prod -p 8000:8000 letterboxd-mate
```

CI (`.github/workflows/docker.yml`) builds a multi-arch (`linux/amd64`, `linux/arm64`) image and pushes it to
`ghcr.io/jan-di/letterboxd-mate`: `edge` and `sha-…` for `main`, `1.2.3` / `1.2` for `v*` tags. Pull requests only build.

For a complete setup use the hardened [docker/compose.yml](docker/compose.yml) (Postgres, API and worker):

```sh
cp docker/.env.example docker/.env      # fill in POSTGRES_PASSWORD, MATE_PUBLIC_URL, tokens
docker compose -f docker/compose.yml up -d
docker compose -f docker/compose.yml exec app mate user create NAME --admin
```

It runs everything as an unprivileged user with all capabilities dropped, `no-new-privileges`, a read-only
root filesystem, resource limits and an internal-only database network. The app is published on
`127.0.0.1:8000` only, for your reverse proxy.

The app applies pending migrations on startup. The root `compose.yaml` Postgres is for development only; otherwise point `MATE_DATABASE_URL` at your own database.
Run it behind a TLS-terminating reverse proxy and set `MATE_PUBLIC_URL` to the `https://` address.

## Security notes

- Passwords: Argon2id. Sessions: random token in an HttpOnly, SameSite=Lax cookie; only its SHA-256
  is stored in Postgres, so sessions are revocable and a DB leak doesn't expose live tokens.
- OIDC: authorization code flow with PKCE, `state` and `nonce`; the ID token signature, issuer, audience and
  expiry are verified. The flow is bound to the starting browser by a cookie and expires after 10 minutes.
- CSRF: state-changing `/api` calls must carry `X-Mate-CSRF: 1` (the SPA does this).
- Login throttle (in memory: single process, resets on restart), per 15 min: 5 attempts per IP + username
  (cleared by a successful login), 20 per IP, 50 per username; 10 invalid invite tokens per IP.
  Behind a reverse proxy set `MATE_FORWARDED_ALLOW_IPS` to the proxy's address, or the limits see only the proxy's IP.
- Sessions expire 30 days after last use. Over HTTPS the cookie is `__Host-` prefixed and `Secure`; the app also
  sends CSP, HSTS, `X-Frame-Options: DENY` and `nosniff`.

## License

[MIT](LICENSE). See [CHANGELOG.md](CHANGELOG.md) for notable changes.
