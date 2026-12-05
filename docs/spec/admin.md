# Admin area

App users with the **admin** flag (`users.is_admin`, set via `mate user create --admin`) get an admin
area in the web UI. Admin is an app-wide flag, independent of [Workspace roles](workspace.md#roles):
it grants **no** access to any Workspace and its configuration.

## Access

- All `/api/admin/*` routes require an authenticated admin. Non-admins get `403`, anonymous requests `401`.
- The SPA shows the entry point (`/admin`) only to admins; hiding it is a convenience, the API check is
  what counts.

## Cache browser (read-only)

Admins can browse everything in the [cache](caching.md).

- Strictly **read-only**: no editing, deleting or refreshing of cache entries.
- Cached data is not owned by a Workspace, so it is shown without reference to Workspaces. For each
  entry only the **number** of Workspaces using it is shown, never which ones.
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

The last five are shown as a generic table (key, summary, fetched, stale). The number of
Workspaces is shown for rankings and next unwatched entries (actions using that source); it does
not apply to films.

## Tasks

Admins can browse the [task queue and its history](worker.md#tasks), read-only.

- Strictly **read-only**: no retrying, cancelling or deleting of tasks.
- Like the cache, tasks are shown **without reference to Workspaces** and without their payload; only
  type, queue, status and timing are shown.
- **Worker status** at the top: alive (with start time, last heartbeat and the task it is running
  now) or **not alive** (last heartbeat, or "never started"), see [heartbeat](worker.md#heartbeat).
- Summary: the number of tasks per status.
- Paginated list, newest first, filterable by status, queue and type (free text on the type).
- Per task: type, queue, status, attempts (of maximum), created, scheduled for (`run_at`), started,
  finished, duration, and the error if there is one.
- Finished tasks disappear after the [retention period](worker.md#tasks) (30 days).
