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
- Methods are added **only as needed**. First consumer is the cinema program vs. watchlist action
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

## Open questions

- endpoint URL and the exact queries needed
- how Kinoheld films are matched to Letterboxd films (to be specified with the cinema action)
