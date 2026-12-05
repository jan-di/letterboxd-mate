# Letterboxd API

Official documentation: https://api-docs.letterboxd.com/

A REST API. No well-maintained Python client exists, so we write our own, following the rules in
[integrations.md](integrations.md).

## Access

- The application uses **one set of API credentials (client id and client secret)** for everything.
- Only **public data** is used. No login to, or authorization on behalf of, individual Letterboxd
  accounts is ever required (see [letterboxd-users.md](letterboxd-users.md)).
- Credentials are configured via `MATE_*` settings and documented in `backend/.env.example` and the
  README.

## Client

- Self-contained async client class in its own package, as required by
  [integrations.md](integrations.md).
- It owns everything protocol-specific: authentication and token handling, request building, response
  parsing into typed models, pagination, rate limiting and error mapping.
- Methods are added **only as needed**. Initially expected needs, in order of likely use:
  - resolve a member by id, and search members by name (for the user assistant)
  - member data: watchlist, diary entries, watched films
  - list and list entries
  - film details
- The member id used everywhere in our data model is the **Letterboxd id** of the member (see
  [letterboxd-users.md](letterboxd-users.md)). Resolving a profile URL to an id is the client's or
  a service's job, not the UI's.

## Caching

Letterboxd data is cached per [caching.md](caching.md). In particular, **film details are stored in
our database** and not fetched on every use; they are refetched only when too old or when hot data
is specifically needed.

## Open questions

To be answered from the official documentation before the client is implemented, then written down
here:

- exact authentication flow (token acquisition, lifetime, refresh) and whether requests must
  additionally be signed
- base URL and API versioning
- rate limits and pagination conventions
- terms of use regarding storing and caching Letterboxd data (they take precedence over
  [caching.md](caching.md) if stricter)
