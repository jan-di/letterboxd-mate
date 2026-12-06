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
  cinema (**implemented**).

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

## Program (observed)

- `programByMovie(cinemaIds: [id], excludeExpired: true, first, page)` returns the program of a
  cinema grouped by film (`paginatorInfo { hasMorePages }`, `data`). The client reads pages of 50
  until there are no more (at most 10). Per entry: `movie` (a `MovieInterface`) and `showGroups`
  (one per version of the film, e.g. language), each with its `cinema { urlSlug city { urlSlug } }`
  and `shows { data { id beginning } }`. `beginning` is a time with offset (the cinema's local
  time). The client merges the shows of all groups of a film, sorted and without duplicates, and
  keeps `slug` links.
- Per film the client keeps: `id`, `title` (usually German), `titleOriginal`, `productionYear`
  (text), `released` (German release date), `duration` (minutes), `urlSlug` and `directors[].name`.
  None of it is a Letterboxd, TMDb or IMDb id of the film (the directors have such ids, which are
  not used).
- **Links** (kinoheld.de): the program of a cinema filtered to one film is
  `https://www.kinoheld.de/kino/<city slug>/<cinema slug>/vorstellungen?showGroups=<film slug>`
  (confirmed by the project owner), built from the slugs above; without the cinema's slugs the
  link is the film's general page `https://www.kinoheld.de/film/<film slug>`.

## Matching films to Letterboxd

Kinoheld films are matched to Letterboxd films by title search and scoring (done by a service,
not by the clients, see [integrations.md](integrations.md)). Letterboxd's search knows alternative
(also German) titles of a film, so the German and the original title are both searched.

1. **Candidates**: Letterboxd search for films (`/search`, `include=FilmSearchItem`) with the
   original title, if it differs, and the title. The second search only happens if the first did
   not give a confident result. At most 10 results per search. Letterboxd's search needs every
   word to occur in a title, so if no candidate is accepted yet, the titles are searched again
   **without a subtitle** (the part after the last colon, e.g. `: Live Viewing`, which cinemas
   add to event screenings), provided what is left is at least 3 letters long.
2. **Score** of a candidate (0 to 1), a weighted mean over the signals both sides have (missing
   data is skipped, not punished):

   | Signal | Weight | Value |
   | --- | --- | --- |
   | **Release year**: Kinoheld's production year or release year (the closer of the two) against the candidate's year | 0.30 | difference 0: 1, 1: 0.7, 2: 0.3, 3: 0.1, more: 0 |
   | **Title**: similarity (letters only, case, accents and punctuation ignored) of any Kinoheld title with the candidate's name, original name or any alternative name | 0.40 | 0 to 1 |
   | **Director**: a Kinoheld director is among the candidate's directors (names compared as titles) | 0.25 | 1 or 0 |
   | **Runtime**: Kinoheld's duration against the candidate's | 0.05 | within 3 minutes: 1, within 10: 0.5, else 0 |

3. **Accept** the best candidate if its score is at least **0.7**, or if the year differs by at
   most one and a director matches. Otherwise the film has **no match**.
4. A match stores the Letterboxd film id and the score; see [caching.md](caching.md#rules) for how
   long. Cast and genres are not used: Letterboxd's search results do not carry them, and
   fetching them per candidate would cost a request each.

## Open questions

- cleanup of cached programs and matches that are not used anymore
