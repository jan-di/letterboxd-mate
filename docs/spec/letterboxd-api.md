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
- Pagination is cursor based (`next` cursor, `perPage` up to 100).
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

## Lists

Needed by the [Track list](actions.md#track-list) action (list selector).

- `GET /list/{id}` returns a list; the client keeps its `ListSummary` fields: id, name, number of
  films (`filmCount`) and owner (a `MemberSummary`).
- `GET /search?input=...&include=ListSearchItem&searchMethod=FullText` searches lists (`Autocomplete` returns no lists, verified); each
  result carries `{score, list}` where `list` is a `ListSummary`.
- `https://boxd.it/<id>`: the path **is** the list's Letterboxd id, like for members. The backend
  checks that the id is a list (`GET /list/{id}`, 404 otherwise). `https://letterboxd.com/<user>/list/<slug>/`
  links are resolved like profile URLs, through the API search (the website refuses automated
  requests): search lists for the words of the slug, keep the results owned by that username, and fetch
  them (`GET /list/{id}`, up to 5; search results carry no `links`) to take the one whose
  `letterboxd` link has exactly that username and slug (case-insensitive). If the search
  does not return it, the link is reported as not found with the hint to provide a `boxd.it` link.
- A list snapshot (id, name, owner username and display name, number of films) is cached per
  [caching.md](caching.md).

## Films, list entries and unwatched films

Needed by [Next unwatched tracking](actions.md#next-unwatched-tracking).

- `GET /film/{id}`: film details; the client keeps id, name, release year (`releaseYear`) and the
  poster (`poster`, an `Image`; the largest size is used for messages, which is a good
  picture for Telegram as well). Links to a film are built as `https://boxd.it/<id>`.
- `GET /list/{id}` also returns `version`, which the client keeps (as text) for cache validation.
- `GET /list/{id}/entries` returns the entries of a list in the list's order
  (`items[].film`). With `member=<id>&memberRelationship=NotWatched` only the films that member
  has not watched are returned, in the same order, so `perPage=1` gives the member's next
  unwatched film.
- `GET /films?sort=<Sort>` returns films in the given order (the values of `SORTS` in
  [actions.md](actions.md#track-dynamic-list)); with `member` and `memberRelationship` it is
  filtered the same way.
- Pagination follows the `next` cursor, `perPage` up to 100. The client offers a method that
  collects up to a given number of films.
- A member whose data cannot be read answers 404, mapped to *not found*.

## Member activity and film statistics

Needed by the [Activity](actions.md#activity) action.

- `GET /member/{id}/activity?where=OwnActivity&include=<types>` returns the member's own activity,
  **newest first**, paginated. The client fetches the types `DiaryEntryActivity`,
  `ReviewActivity`, `WatchlistActivity`, `FilmLikeActivity`, `FilmRatingActivity` and `FilmWatchActivity` (a film marked as watched; not announced, it only triggers [Watched film](actions.md#next-unwatched-tracking) re-evaluation) and reads, per
  item: `type`, `whenCreated`, and depending on the type `diaryEntry`, `review` (log entries with
  `film`, `rating`, `like`, `diaryDetails.rewatch`, `review.text`/`containsSpoilers`,
  `tags2[].displayTag`) or `film` (+ `rating` for ratings). A film carries `directors[].name`.
  The client collects pages until it reaches an item older than a given time.
- `GET /film/{id}/statistics` returns `rating` (average), `counts` (`watches`, `likes`,
  `reviews`) and `ratingsHistogram` (a count per half star, ascending).
- Review texts contain simple HTML; the client returns them twice: as plain text (paragraph and
  line breaks become line breaks, tags removed, entities decoded) and as safe markup (only
  formatting tags and http(s) links kept, see [channels.md](channels.md#message-types)).

## Film search and watchlists

Needed by the [Cinema program](actions.md#cinema-program) action.

- `GET /search?input=...&include=FilmSearchItem` searches films; each result carries `{score, film}`
  where `film` is a film summary. Besides the fields above the client keeps `originalName`,
  `alternativeNames` (other, also translated titles; this is what finds a film by its German
  name) and `runTime` (minutes). Results carry `directors` as well.
- `GET /films?member=<id>&memberRelationship=InWatchlist` returns the films on a member's watchlist
  (same pagination and film summaries as the unwatched films above; up to 50 pages of 100).

## Open questions

To be answered before the corresponding features are implemented:

- rate limits (the docs state none; the client maps 429 to a typed error and does not retry
  blindly)
- terms of use regarding storing and caching Letterboxd data (they take precedence over
  [caching.md](caching.md) if stricter). We currently store only the public display snapshot of a
  member (id, username, display name, avatar URL).

## Watched films and ratings

Needed by the `watched` option of the [Cinema program](actions.md#cinema-program) action.

- `GET /films?member=<id>&memberRelationship=Watched` returns the films the member has watched
  (like the watchlist read with `InWatchlist`). The member's rating is read from the
  member relationship that comes with each film when `member` is given
  (`relationships[].relationship.rating`, 0.5 to 5; absent if not rated; verified against the live
  API). The relationship also has `whenWatched`, which is not used (it may be missing). The API
  can filter by rating itself (`memberMinRating`), but the whole list is cached with ratings so
  that actions with different minimums share it.
- A member whose data cannot be read answers 404, mapped to *not found*.
