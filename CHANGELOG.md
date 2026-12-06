# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Removed

- A failed run of an action no longer sends a message to the channels of the Set. The failure stays visible in the
  action's status and in the worker log.

### Changed

- Workspaces are now called **Sets** (UI, API under `/api/sets`, database, Telegram messages, specs). Existing data is
  migrated automatically.

### Added

- Optional open registration through single sign-on: `MATE_OIDC_REGISTRATION=true` lets unknown OIDC users register
  without an invite (default off, invite-only as before).
- Admin mapping for single sign-on: `MATE_OIDC_ADMIN_CLAIM` / `MATE_OIDC_ADMIN_VALUE` make users admins when that ID
  token claim (groups, roles, entitlements; string or list) contains the value. Synced at each SSO login.
- Invites can make the registered user an admin: `mate invite create --admin` (invites create normal users by default;
  `mate invite list` shows the role).
- The admin area has a **Users** page with a basic user list and a form to create invites (note, validity, admin or
  normal user).
- `GET /metrics` serves Prometheus/OpenMetrics metrics (API requests, database, worker heartbeat and backlog, tasks,
  inventory), protected by a bearer token. Enabled by setting `MATE_METRICS_TOKEN`.
- The compose file defines Docker health checks for both the app (`/api/health`) and the worker
  (`mate worker --check`); the image's health check now has a start period.

- A film a user logs in their diary that is their announced next unwatched film of a tracked list now triggers an
  immediate re-evaluation of that tracking instead of waiting for the hourly run.
- The **cinema program** action now runs (hourly): it reads the program of the cinema from Kinoheld, matches its films
  to Letterboxd films (title search, scored by year, title, director and runtime; matches are cached for good) and
  announces films on the watchlist of a Letterboxd user when they start playing, play in another cinema, or come back.
  The message shows the film like other messages (cover, director, rating) and, per cinema, the next showtime, the days
  it runs and a link to Kinoheld. Cinemas of a Set that show the same film at the same time are combined into one
  message. Nothing is announced when a film stops playing. Links lead to the cinema's program filtered to the film, the
  message says how many showtimes the film has, and Telegram shows no link previews for it.
- The **cinema program** action can also compare with the films a user has **watched** (new option next to the
  watchlist, with an optional **minimum rating**), to announce a favourite that plays in a cinema again, e.g. for an
  anniversary. A film that is already playing when you watch it stays silent: it is only announced once it has left
  all cinemas of the Set and starts playing again. It is off for new actions. Watched films and their
  ratings are cached (6 hours; admin cache browser).
- Letterboxd watchlists are cached (6 hours) and kept up to date with the user's own watchlist activity.
- Admin cache browser: Letterboxd watchlists, Kinoheld programs and Kinoheld film matches.
- OIDC single sign-on as a second login method, configurable via `MATE_OIDC_*`. Password login and OIDC can be enabled
  independently (`MATE_PASSWORD_LOGIN`); a user can have both. Registration via invite works with either.
- Profile page to set or change the password and to connect or disconnect SSO accounts.
- Mock OIDC provider (`oidc-mock`) in the dev compose file.
- After logging in, the user is redirected to the page they originally requested.
- Workspaces with members and roles, and Letterboxd user management within a workspace.
- Actions, including the cinema program action with cinema selection, migrated from letterboxd-followbot.
- Settings for all action types.
- Telegram channels, a Telegram bot profile (picture, descriptions, commands) and Telegram translations.
- Telegram settings action.
- Background worker (scheduler and task executor) via `mate worker`.
- Status and error messages on actions when they fail.
- Web UI with its own design and icons.
- GitHub Actions pipeline that builds and publishes a multi-arch (`linux/amd64`, `linux/arm64`) Docker image to ghcr.io.
- Hardened production `docker/compose.yml` (Postgres, API, worker) with an example env file.
- MIT license.

### Changed

- Docker image builds the frontend with Node.js 26.
- Sessions now slide: active users stay signed in instead of being logged out 30 days after login.
- Over HTTPS the session cookie is named `__Host-mate_session`; existing users must log in again once after the update.

### Fixed

- Event screenings whose Kinoheld title carries a subtitle that Letterboxd's title lacks (e.g. "BTS World Tour Arirang
  Jakarta: Live Viewing") are now matched: if the full titles find nothing, the search is repeated without the subtitle.
  Films that were already cached as "no match" are searched again after 7 days.

### Security

- Login throttle now records each attempt before the password is checked, so parallel guesses can no longer exceed the limit.
- Login attempts are limited per IP and username (5 failures per IP + username, 20 attempts per IP, 50 per username, per 15 min) so a stranger can't lock a user out; invalid invite tokens are limited per IP too. Set `MATE_FORWARDED_ALLOW_IPS` when running behind a reverse proxy.
- The throttle's memory use is bounded.
- Password hashing runs off the event loop, so login floods can't stall the app.
- Password hashes are upgraded automatically when the Argon2 parameters change.
- Responses carry a Content-Security-Policy, `X-Frame-Options: DENY`, `nosniff`, a referrer policy and (over HTTPS) HSTS.
- A warning is logged when `MATE_PUBLIC_URL` is not HTTPS, since session cookies then lack the `Secure` flag.

[Unreleased]: https://github.com/jan-di/letterboxd-mate/commits/main
