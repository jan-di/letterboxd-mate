# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.3.0] - 2026-12-18

### Changed

- Production deploy example (`docker/compose.yaml`): the Postgres data now lives in a bind mount at `docker/data/postgres` instead of the named volume `postgres`. Existing deployments keep their data by moving it into that folder (or by keeping the named volume in their own compose file).

### Fixed

- Cinema program: a test run now only checks the cinema of the tested action instead of all cinemas of the Set. Scheduled runs still cover the whole Set.
- Next unwatched tracking: when a user watches the film that was announced as their next unwatched film, the track actions are now re-evaluated right away in every Set the user is in (before: only in the Set of the Activity action that noticed it), and also when the film was only marked as watched (before: only diary entries).

## [1.2.0] - 2026-12-12

### Changed

- Messages no longer repeat the city after the cinema name when the name already contains it.
- Cinema program: a film that is missing from a cinema's Kinoheld program for a short time (24 hours by default, `MATE_CINEMA_REMOVAL_GRACE_HOURS`) no longer counts as gone, so it is not announced again when it reappears.

### Fixed

- After saving a newly added action, the settings page showed its default settings and still counted as unsaved, although the changed settings had been stored.

## [1.1.0] - 2026-12-06

### Added

- Actions have a *Test* button: it queues a test run of the saved action that announces again what it would announce (next unwatched film, the activity of the last 7 days, current cinema matches) even if nothing changed. Its messages are marked as test messages in the feed and in Telegram. A test is refused while a run of the action is queued or running. The danger zone of the Set settings has a button to remove all test messages.
- Lists can also be added with a `letterboxd.com/<user>/list/<name>/` link, not only `boxd.it` share links.

### Changed

- Confirmation questions (delete set, disconnect login, leave with unsaved changes, ...) use an in-app dialog instead of the browser/OS one.
- Deleting actions and removing channels are draft changes too (marked "Removed", with Undo, deleted on save).
- Adding, removing and changing the role of members is part of the draft as well. Problems such as leaving the Set without a Manager are listed in the save bar, which disables "Save changes" until they are resolved.
- Adding an action or a Letterboxd user and removing a Letterboxd user now only change the draft: they are created, removed and start running when the settings are saved, and "Reset changes" discards them.
- A newly paired Telegram channel starts disabled and is switched on by saving the settings, so it no longer receives messages with default settings before it was configured.
- "Show rank" of track actions is greyed out while the Set has no enabled Activity action, as it has no effect then.
- The "Disconnect" button for an SSO connection is disabled when it is the only way to log in.

### Fixed

- Searching lists by name returned no results.

## [1.0.0] - 2026-12-06

First release.

### Added

- **Sets** with members and roles: everything is configured inside a Set (Letterboxd users, channels, actions).
- **Letterboxd users** management within a Set.
- **Actions**, each with its own settings: tracking of lists and next unwatched films (a film logged in the diary
  triggers an immediate re-evaluation), activity, and the **cinema program** action.
- **Cinema program** action (hourly): reads the program of a cinema from Kinoheld, matches its films to Letterboxd films
  (title search, scored by year, title, director and runtime; subtitles are ignored if the full title finds nothing;
  matches are cached) and announces films on the watchlist of a Letterboxd user when they start playing, play in another
  cinema, or come back. The message shows the film (cover, director, rating) and, per cinema, the next showtime, the
  days it runs and a link to Kinoheld; cinemas of a Set that show the same film at the same time are combined. It can
  also compare with the films a user has **watched** (optional minimum rating), e.g. to announce a favourite that plays
  again. Failed runs are visible in the action's status and the worker log, not as a message.
- **Telegram channels**, a Telegram bot profile (picture, descriptions, commands), translations and a Telegram settings
  action.
- **Background worker** (scheduler and task executor) via `mate worker`.
- **Web UI** (German and English) with its own design and icons; after logging in, users return to the page they
  asked for.
- **Invite-only registration**: `mate invite create` / `list` / `revoke`; invites create normal users, `--admin` creates
  admins. Users can also be created with `mate user create`.
- **Login methods**: password and OIDC single sign-on (`MATE_OIDC_*`), enabled independently (`MATE_PASSWORD_LOGIN`);
  a user can have both. The profile page sets or changes the password and connects or disconnects SSO accounts.
- Optional **open registration** through SSO (`MATE_OIDC_REGISTRATION`, off by default) and an **admin mapping** from an
  ID token claim such as groups, roles or entitlements (`MATE_OIDC_ADMIN_CLAIM` / `MATE_OIDC_ADMIN_VALUE`).
- **Admin area**: read-only task queue and worker status, browser for all cached data (Letterboxd users, lists, films,
  film statistics, activity, rankings, next unwatched, watchlists, watched films; Kinoheld cinemas, programs and film
  matches), and a **Users** page with a user list and invite creation (note, validity, admin or normal user).
- `GET /metrics` serves Prometheus/OpenMetrics metrics (API requests, database, worker heartbeat and backlog, tasks,
  inventory), protected by a bearer token (`MATE_METRICS_TOKEN`).
- Multi-arch (`linux/amd64`, `linux/arm64`) Docker image published to ghcr.io by a GitHub Actions pipeline, and a
  hardened production `docker/compose.yml` (Postgres, API, worker) with health checks and an example env file.
- Mock OIDC provider (`oidc-mock`) in the dev compose file.
- MIT license.

### Security

- Passwords are hashed with Argon2 off the event loop, and hashes are upgraded automatically when the parameters change.
- Sessions slide (active users stay signed in) and are stored hashed; over HTTPS the cookie is named
  `__Host-mate_session`.
- Login attempts are throttled per IP and username (5 failures per IP + username, 20 attempts per IP, 50 per username,
  per 15 min) and recorded before the password is checked; invalid invite tokens are limited per IP. The throttle's
  memory use is bounded. Set `MATE_FORWARDED_ALLOW_IPS` when running behind a reverse proxy.
- Responses carry a Content-Security-Policy, `X-Frame-Options: DENY`, `nosniff`, a referrer policy and (over HTTPS) HSTS.
- A warning is logged when `MATE_PUBLIC_URL` is not HTTPS, since session cookies then lack the `Secure` flag.

[Unreleased]: https://github.com/jan-di/letterboxd-mate/compare/v1.2.0...HEAD
[1.2.0]: https://github.com/jan-di/letterboxd-mate/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/jan-di/letterboxd-mate/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/jan-di/letterboxd-mate/releases/tag/v1.0.0
