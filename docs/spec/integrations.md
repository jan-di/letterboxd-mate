# External integrations

Rules for every external service the application talks to.

## Services

| Service | Purpose | Client |
| --- | --- | --- |
| [Letterboxd API](letterboxd-api.md) | Film, member, list, watchlist and diary data | Own client (no maintained Python client exists) |
| [Kinoheld API](kinoheld-api.md) | Cinema program | Own client (no maintained Python client exists) |
| Telegram | Channel delivery and pairing (see [channels.md](channels.md#telegram)) | `python-telegram-bot` (only its `Bot` API class) |

## Own API clients

Clients we write ourselves must be:

- **Self-contained classes** with a clean split from their consumers. A client knows the remote API
  (HTTP, auth, request/response shapes, errors) and nothing about Workspaces, actions, the database
  or caching. Consumers (services) depend on the client, never the other way round.
- **Located in their own package** inside the backend (one sub-package per service), with no imports
  from `services/`, `api/` or `models.py`.
- **Typed**: responses are parsed into explicit typed models (not passed around as raw dicts), so API
  changes fail at the boundary.
- **Async** and constructed with explicit configuration (base URL, credentials, HTTP client), so they
  can be replaced by a fake in tests. Tests of consuming code never hit the real API.
- **Incremental**: only the API methods we actually need are implemented. Add a method when a feature
  requires it, not speculatively.
- **Throttled and failure-aware**: respect the remote rate limits, use timeouts, and raise clear,
  typed errors (not found, rate limited, unavailable, auth failed) that callers can handle.
- **Silent about secrets**: credentials and tokens are never logged.

Credentials and endpoints are configured only via `MATE_*` settings.

## Caching

Data fetched from external services is cached according to [caching.md](caching.md). Caching lives
in the consuming service layer, not in the clients.
