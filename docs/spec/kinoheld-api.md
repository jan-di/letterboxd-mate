# Kinoheld API

A **GraphQL** API. There is no public documentation and, as far as known, **no credentials are
needed**. No well-maintained Python client exists, so we write our own, following the rules in
[integrations.md](integrations.md).

## Client

- Self-contained async client class in its own package, as required by
  [integrations.md](integrations.md).
- It owns the GraphQL specifics: queries and variables, parsing responses into typed models, error
  mapping (including GraphQL-level errors in an otherwise successful HTTP response), throttling.
- Queries are defined in the client package, not in consuming code.
- Methods are added **only as needed**. First consumer is the cinema program action
  (see [actions.md](actions.md)): find cinemas, and get the program (films and showtimes) of a
  cinema.

## Unofficial API

Since the API is undocumented and unofficial, it can change without notice:

- Response parsing must be strict at the boundary and fail with a clear error when the shape changes,
  rather than produce wrong data.
- Behaviour must be derived from observed responses; the observations the client relies on are
  documented in the client's code and tests (with recorded sample responses for tests).
- Be conservative with request volume; rely on [caching](caching.md).

## Caching

Cinema and program data is cached per [caching.md](caching.md): venue data with a long TTL, program
data with a short TTL.

## Endpoint and queries (observed)

- Endpoint: `https://next-live.kinoheld.de/graphql` (configurable via `MATE_KINOHELD_URL`), plain
  `POST` of `{"query", "variables"}` as JSON, no authentication. **Introspection is enabled**, which
  is how the schema was explored. GraphQL errors arrive as HTTP 200 with an `errors` array.
- **Cinemas**: `cinemas(search, proximity, ids, first, page)` returns a paginator (`paginatorInfo`,
  `data`). `first` is at most **100** (more is an error). `search` matches the cinema name
  (substring, case-insensitive). `ids` fetches specific cinemas (unknown ids are ignored).
  `proximity` is `{location: {latitude, longitude}, distance}` (or `{city: <name>}`);
  `distance` must be **at least 15** (km) or the query fails. The server-side radius is coarse
  (it also returns cinemas somewhat beyond it), so the client keeps only cinemas within the
  requested radius itself, using each cinema's `distance`. Without a location `distance` is
  meaningless (relative to an unknown origin) and must be ignored. `search` and `proximity` combine.
  Fields used: `id`, `name`, `street`, `postcode { postcode }`, `city { name }`, `latitude`,
  `longitude`, `distance`, `isClosed`, `isHidden`, `thumbnailImage`, `heroImage`; closed or hidden
  cinemas are not offered.
- **Pictures**: `thumbnailImage` (portrait, often `null`) and `heroImage` (wide banner) are `Image`
  objects whose `url(params:)` accepts resize arguments (`width`, `height`, `fit`); we request a
  160×160 `crop`. Cinemas without their own picture get Kinoheld's generic fallback with
  `isFallback: true`. The cinema's picture is the thumbnail, else the hero image, never a fallback
  (then there is none). Only the URL is stored, the bytes are never copied: browsers load the
  picture from Kinoheld directly.
- **Places**: `cities(search, first)` returns cities with `id`, `name`, `latitude`, `longitude`;
  `search` also matches postcodes. Used to turn a typed place into coordinates for the proximity
  search.

## Open questions

- the exact queries for the program (films and showtimes): added with the action's program step
- how Kinoheld films are matched to Letterboxd films (to be specified with the cinema action)
