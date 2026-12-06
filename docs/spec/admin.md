# Admin area

App users with the **admin** flag (`users.is_admin`, set via `mate user create --admin`) get an admin
area in the web UI. Admin is an app-wide flag, independent of [Set roles](set.md#roles):
it grants **no** access to any Set and its configuration.

## Access

- All `/api/admin/*` routes require an authenticated admin. Non-admins get `403`, anonymous requests `401`.
- The SPA shows the entry point (`/admin`) only to admins; hiding it is a convenience, the API check is
  what counts.

## Users and invites

Admins see a basic, read-only **list of all app users**: username, role (admin or user), status
(active or inactive) and creation date. Nothing else about a user (no Sets, no login methods).

Admins can **create an invite** (see [auth.md](auth.md#invites)) with the same options as
`mate invite create`: an optional note, an optional validity in hours (default `MATE_INVITE_TTL_HOURS`)
and whether the registered user becomes an **admin** (default: a normal user). The link is shown once,
right after creation; listing or revoking invites stays with the CLI.

## Cache browser (read-only)

Admins can browse everything in the [cache](caching.md).

- Strictly **read-only**: no editing, deleting or refreshing of cache entries.
- Cached data is not owned by a Set, so it is shown without reference to Sets. For each
  entry only the **number** of Sets using it is shown, never which ones.
- One entry per **cache kind**. Every new cache kind (see caching.md) must be added to the browser in
  the same change that introduces it.
- Per kind: total entry count and a paginated, searchable list of entries.
- Per entry: the cached fields, when it was fetched, and whether it is stale (older than its TTL).

Kinds so far (the menu lists them in this order, grouped by service):

| Kind | Content | Search by |
| --- | --- | --- |
| `letterboxd-users` | Letterboxd member profile snapshots | username, display name, Letterboxd id |
| `letterboxd-lists` | Letterboxd list snapshots | name, owner, Letterboxd id |
| `kinoheld-cinemas` | Kinoheld cinema (venue) snapshots | name, city, Kinoheld id |
| `letterboxd-films` | Letterboxd film details | name, Letterboxd id |
| `letterboxd-rankings` | Ordered film ids of list and dynamic list sources: key, number of films, list version | key |
| `letterboxd-film-stats` | Letterboxd film statistics | Letterboxd id |
| `letterboxd-activity` | Per member: when the activity was last fetched, the newest cached item, number of cached items | Letterboxd id |
| `letterboxd-unwatched` | Short-lived next unwatched film per user and source | source key, user id |
| `letterboxd-watchlists` | Per member: when the watchlist was read in full and the number of films on it | Letterboxd id |
| `letterboxd-watched` | Per member: when the watched films were read in full, the number of films and how many are rated | Letterboxd id |
| `kinoheld-programs` | Per cinema: number of films and showtimes of the cached program | cinema id, cinema name |
| `kinoheld-matches` | Kinoheld film → Letterboxd film matches (and films without a match) with the score | Kinoheld or Letterboxd film id |

The last eight are shown as a generic table (key, summary, fetched, stale). The number of
Sets is shown for rankings and next unwatched entries (actions using that source); it does
not apply to films.

## Tasks

Admins can browse the [task queue and its history](worker.md#tasks), read-only.

- Strictly **read-only**: no retrying, cancelling or deleting of tasks.
- Like the cache, tasks are shown **without reference to Sets** and without their payload; only
  type, queue, status and timing are shown.
- **Worker status** at the top: alive (with start time, last heartbeat and the task it is running
  now) or **not alive** (last heartbeat, or "never started"), see [heartbeat](worker.md#heartbeat).
- Summary: the number of tasks per status.
- Paginated list, newest first, filterable by status, queue and type (free text on the type).
- Per task: type, queue, status, attempts (of maximum), created, scheduled for (`run_at`), started,
  finished, duration, and the error if there is one.
- Finished tasks disappear after the [retention period](worker.md#tasks) (30 days).
