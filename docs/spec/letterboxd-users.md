# Letterboxd users

A Set has a list of **Letterboxd users**: the Letterboxd accounts whose data (watchlist, diary,
watched films, lists, ...) the Set's actions work with.

## Identity

- A Letterboxd user is identified by its **unique Letterboxd id** (the stable id of the Letterboxd
  API, not the username, which can change). This id is what is stored in the database.
- The same Letterboxd user may be added to any number of Sets.
- Within one Set, a Letterboxd user appears at most once.
- Besides the id, a display snapshot (username, display name, avatar) may be stored for the UI. It
  is cached data and may be refreshed; the id is authoritative. The snapshot is stored once per
  Letterboxd user (shared across Sets, see [caching.md](caching.md)); the Set only
  stores the link. Members of a Set can see the list; only Managers can add or remove.

## Adding a user (assistant)

The UI provides an assistant so that managers never have to know ids. Two ways to select a user:

1. **By URL**: the manager pastes a Letterboxd profile URL; the app resolves it to the id.
2. **By search**: the manager searches by name and picks one of the results.

Accepted URLs: `https://boxd.it/<id>` (the path is the Letterboxd id) and profile URLs
`https://letterboxd.com/<username>/` (see [letterboxd-api.md](letterboxd-api.md)). Search needs at
least 2 characters and is only available to Managers (it consumes API quota).

In both cases the resolved user is shown (name, avatar) for confirmation before it is added. Adding
(and removing) only changes the page's draft; it takes effect when the settings are saved
([ui.md](ui.md#editing-and-unsaved-changes)).

## Data access

- Data is fetched through the **Letterboxd API** using the application's **client credentials**.
- Only public data is used. No login to or authorization on behalf of individual Letterboxd accounts
  is ever required or requested.
- Consequently, users with private data cannot be fully observed; actions must handle missing or
  hidden data gracefully.

## Use by actions

- By default, every action works with **all** Letterboxd users of the Set.
- An action can optionally restrict itself to a **subset** of the Set's Letterboxd users
  (see [actions.md](actions.md)).
- Removing a Letterboxd user from a Set also removes it from every action's subset selection.
