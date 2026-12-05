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
  are shared across Workspaces. Cached data is not owned by a Workspace.
- **TTLs defined so far**:
  - Letterboxd member profile (display snapshot: username, display name, avatar URL): **7 days**.
  - Kinoheld cinema (venue data: name, address, coordinates): **30 days**. Stored when a cinema is
    added to an action (always fetched fresh at that moment); searching does not cache.
  - Letterboxd list (display snapshot: name, owner, number of films): **1 day**. Stored when a
    list is selected for an action (always fetched fresh at that moment); searching does not cache.
- **Browsable**: every cache kind is listed in the read-only [admin cache browser](admin.md).
- **Open question**: further TTL values and cleanup of unused cache entries; to be specified when
  each data kind is first implemented.
