# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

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

[Unreleased]: https://github.com/jan-di/letterboxd-mate/commits/main
