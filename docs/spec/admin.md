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

Kinds so far:

| Kind | Content | Search by |
| --- | --- | --- |
| `letterboxd-users` | Letterboxd member profile snapshots | username, display name, Letterboxd id |
| `kinoheld-cinemas` | Kinoheld cinema (venue) snapshots | name, city, Kinoheld id |
| `letterboxd-lists` | Letterboxd list snapshots | name, owner, Letterboxd id |
