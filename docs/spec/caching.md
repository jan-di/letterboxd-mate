# Caching of external data

External data is cached in our own database where it makes sense, to keep the number of API calls low
and the application fast.

## Principle

Do not fetch the same data from an external API again and again. Store it in the database together
with when it was fetched, and refetch only if it is **too old** or there is a **specific reason** to
need hot data.

## Rules

- **Layer**: caching is done by services (which own the database session), never inside the API
  clients (see [integrations.md](integrations.md)).
- **Persisted**: caches live in Postgres, not in process memory, so they survive restarts.
- **Fetch time**: every cached record stores when it was fetched.
- **Max age per data kind**: each kind of data has its own maximum age (TTL), defined in code, and is
  refetched when older. Rule of thumb:
  - slowly changing reference data (e.g. film details, cinema/venue data): long TTL
  - frequently changing user data (e.g. watchlist, diary, lists): short TTL, or fetched fresh by the
    action that needs it
- **Hot data on demand**: a caller can explicitly ask for fresh data (bypassing the TTL) when there is
  a specific reason, for example the user explicitly triggers a refresh, or an action's correctness
  depends on current data. This must be a deliberate choice at the call site, not the default.
- **Stale fallback**: if a refetch fails and a cached copy exists, the cached copy may be used and
  the failure logged; actions must not fail just because a cache refresh failed, unless fresh data is
  strictly required.
- **Identity**: cached records are keyed by the remote id (for Letterboxd the Letterboxd id), so they
  are shared across Sets. Cached data is not owned by a Set.
- **TTLs defined so far**:
  - Letterboxd member profile (display snapshot: username, display name, avatar URL): **7 days**.
  - Kinoheld cinema (venue data: name, address, coordinates): **30 days**. Stored when a cinema is
    added to an action (always fetched fresh at that moment); searching does not cache.
  - Letterboxd list (display snapshot: name, owner, number of films): **1 day**. Stored when a
    list is selected for an action (always fetched fresh at that moment); searching does not cache.
  - Letterboxd film details (name, release year, poster URL, directors): **30 days**. Stored when a film
    is first needed for a message.
  - Letterboxd list (snapshot): additionally carries the list's **version**, which changes when
    the list changes; see rankings.
  - Rankings (ordered film ids of a source, see [Next unwatched
    tracking](actions.md#next-unwatched-tracking)): a **list** ranking is valid as long as the
    list's version is unchanged (at most **7 days**, as a safety net; **1 hour** if the API gives
    no version). A **dynamic list** ranking (per order and limit) is valid for **1 hour**. In
    both cases it is refetched immediately when a film that must be in it is missing.
  - Next unwatched film of a Letterboxd user for a source: valid only for the **shared fetching
    window** below (10 minutes).
  - Letterboxd film statistics (average rating, counts, ratings histogram): **1 day**. Fetched
    when an activity message needs them.
  - Letterboxd member activity: items are kept for **7 days** (they are only needed until every
    action has seen them); a member's activity is fetched at most once per **shared window of 1
    minute**, and only what is newer than the newest item already cached.
  - Letterboxd watchlist of a member (ids of the films on it): **6 hours**. It is read in full
    when it is needed and older than that. In between it is kept up to date with the
    member's own `watchlist` activity: whenever an activity fetch (see below) sees a film that was
    added to the watchlist, the film is added to the cached watchlist, because we know it
    happened. Nothing is stored for a member whose watchlist was never read in full. Removals are
    only noticed by the next full read. The film details that come with it are stored as film
    details.
  - Letterboxd watched films of a member (ids with the member's rating, if rated): **6 hours**,
    read in full when needed and older than that. Not kept up to date in between (a film watched
    in the meantime is seen at the next full read; a rating, too).
  - Kinoheld program of a cinema (films with their showtimes and the Kinoheld details used for
    matching): **6 hours**. Programs change a few times a week (mostly when a new week is
    published); the hourly run only refetches what is older than that.
  - Match of a Kinoheld film to a Letterboxd film ([matching](kinoheld-api.md#matching-films-to-letterboxd)):
    a found match is **kept indefinitely** (a film does not become another film; cleanup of unused
    matches is part of the open question below). A film without a match is searched again after
    **7 days** (Letterboxd may have added it, or Kinoheld completed its data).
- **Browsable**: every cache kind is listed in the read-only [admin cache browser](admin.md).
- **Open question**: further TTL values and cleanup of unused cache entries; to be specified when
  each data kind is first implemented.

## Shared fetching

Cached data is global (see *Identity*), and so are the requests. Several actions, in the same or in
different Sets, may need the same remote data: three Sets following the same list
need its ranking once, not three times; two Sets tracking the same Letterboxd user on the
same list ask once for that user's next unwatched film.

For data that must not be served from an old cache (a list's version, the next unwatched film)
the rule is a **shared window of 10 minutes**: a copy fetched within the window by any action is
used by the others; otherwise it is fetched again. The window is much shorter than the interval
of the runs (1 hour), so a run never works with data older than its own previous run: changes
are always seen at the next run. Tasks run one at a time (see [worker.md](worker.md)), so two
runs never fetch the same thing concurrently.
