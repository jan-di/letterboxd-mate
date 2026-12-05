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

## Protocol (from the official docs)

- Base URL `https://api.letterboxd.com/api/v0` (configurable for tests). Request signing is **not**
  required (legacy requirement, removed).
- Authentication: OAuth2 **Client Credentials**. `POST {base}/auth/token` as
  `application/x-www-form-urlencoded` with `grant_type=client_credentials`, `client_id` and
  `client_secret`; the response has `access_token` and `expires_in`. Requests send
  `Authorization: Bearer <token>`. The client renews the token shortly before it expires (and once
  on a 401) and serialises renewals.
- Pagination is cursor based (`next` cursor, `perPage` up to 100). Not needed yet beyond one page.
- Errors: 404 = not found (also for members who opted out of the API), 429 = rate limited,
  5xx/network = unavailable; 400 on search is mapped to "invalid request".

## Member lookup and search (implemented)

- `GET /member/{id}` resolves a member by Letterboxd id.
- `GET /search?input=...&include=MemberSearchItem&searchMethod=Autocomplete` searches members.
  Each result carries the member summary (id, username, display name, avatar) and a relevancy score.
  The docs do not define the fields of `MemberSearchItem`; the client assumes `{score, member}`
  where `member` is a `MemberSummary`.
- Avatars are `Image` objects with several sizes (`url`, `width`, `height`; not necessarily
  square, so the UI crops). We store the URL of one suitable size (smallest at least 96px wide,
  else the largest).

## Resolving a profile URL

The UI never resolves URLs (see above); the backend accepts a pasted URL and returns the member:

- `https://boxd.it/<lid>`: the path **is** the member's Letterboxd id (the shareable member link
  of the Letterboxd apps).
- `https://letterboxd.com/<username>/` (also with a sub-path like `/films/`): resolved through the
  API search (`/search`, members only), taking the result whose username matches exactly
  (case-insensitive). The website itself must not be used for this: it answers automated requests
  with 403 (verified), and we do not disguise our client. Only the exact hosts `boxd.it`,
  `letterboxd.com` and `www.letterboxd.com` are accepted.

## Caching

Letterboxd data is cached per [caching.md](caching.md). In particular, **film details are stored in
our database** and not fetched on every use; they are refetched only when too old or when hot data
is specifically needed.

## Protocol (from the official docs)

- Base URL `https://api.letterboxd.com/api/v0` (configurable for tests). Request signing is **not**
  required (legacy requirement, removed).
- Authentication: OAuth2 **Client Credentials**. `POST {base}/auth/token` as
  `application/x-www-form-urlencoded` with `grant_type=client_credentials`, `client_id` and
  `client_secret`; the response has `access_token` and `expires_in`. Requests send
  `Authorization: Bearer <token>`. The client renews the token shortly before it expires (and once
  on a 401) and serialises renewals.
- Pagination is cursor based (`next` cursor, `perPage` up to 100). Not needed yet beyond one page.
- Errors: 404 = not found (also for members who opted out of the API), 429 = rate limited,
  5xx/network = unavailable; 400 on search is mapped to "invalid request".

## Member lookup and search (implemented)

- `GET /member/{id}` resolves a member by Letterboxd id.
- `GET /search?input=...&include=MemberSearchItem&searchMethod=Autocomplete` searches members.
  Each result carries the member summary (id, username, display name, avatar) and a relevancy score.
  The docs do not define the fields of `MemberSearchItem`; the client assumes `{score, member}`
  where `member` is a `MemberSummary`.
- Avatars are `Image` objects with several sizes (`url`, `width`, `height`; not necessarily
  square, so the UI crops). We store the URL of one suitable size (smallest at least 96px wide,
  else the largest).

## Resolving a profile URL

The UI never resolves URLs (see above); the backend accepts a pasted URL and returns the member:

- `https://boxd.it/<lid>`: the path **is** the member's Letterboxd id (the shareable member link
  of the Letterboxd apps).
- `https://letterboxd.com/<username>/` (also with a sub-path like `/films/`): a `HEAD` request to
  the profile page returns the member id in the `x-letterboxd-identifier` response header (as
  documented by Letterboxd). This is a request to the website, not the API; it lives in the client
  package as well. Only the exact hosts `boxd.it`, `letterboxd.com` and `www.letterboxd.com` are
  accepted (we make requests to them, so no arbitrary hosts).

## Caching

Letterboxd data is cached per [caching.md](caching.md). In particular, **film details are stored in
our database** and not fetched on every use; they are refetched only when too old or when hot data
is specifically needed. Member profiles (display snapshot) are cached too, see caching.md.

## Lists

Needed by the [Track list](actions.md#track-list) action (list selector).

- `GET /list/{id}` returns a list; the client keeps its `ListSummary` fields: id, name, number of
  films (`filmCount`) and owner (a `MemberSummary`).
- `GET /search?input=...&include=ListSearchItem&searchMethod=Autocomplete` searches lists; each
  result carries `{score, list}` where `list` is a `ListSummary`.
- `https://boxd.it/<id>`: the path **is** the list's Letterboxd id, like for members. The backend
  checks that the id is a list (`GET /list/{id}`, 404 otherwise). `letterboxd.com/<user>/list/<slug>/`
  links cannot be resolved through the API (the website refuses automated requests) and are not
  accepted.
- A list snapshot (id, name, owner username and display name, number of films) is cached per
  [caching.md](caching.md).

## Open questions

To be answered before the corresponding features are implemented:

- rate limits (the docs state none; the client maps 429 to a typed error and does not retry
  blindly)
- terms of use regarding storing and caching Letterboxd data (they take precedence over
  [caching.md](caching.md) if stricter). We currently store only the public display snapshot of a
  member (id, username, display name, avatar URL).
