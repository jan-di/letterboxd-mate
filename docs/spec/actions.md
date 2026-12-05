# Actions

An **action** is a configured instance of a predefined **action type**. Actions are what a Workspace
actually does.

## Principles

- Action types are **predefined in code**. Managers cannot invent new types, only add instances of
  existing ones.
- A Workspace can have **multiple actions of the same type**. Each instance has its own configuration and
  its own state. Example: the "track list" type targets one specific Letterboxd list; to follow three
  lists, add three actions.
- An action belongs to exactly one Workspace.
- An action has no name of its own: its **title** is derived from its defining setting (the cinema,
  the list, ...; see each type) and falls back to the type's name. Titles are computed for display,
  never stored, and need not be unique. An action can be enabled or disabled without deleting it.
  New actions are enabled.
- Some types have an **identifying setting** (cinema, list). It is chosen when the action is
  created, is required, and cannot be changed afterwards; to follow something else, add another
  action. All other settings are edited later.
- Only Managers add, change and remove actions; all members can see them.
- Actions deliver their output as messages to all [channels](channels.md) of the Workspace.

## Letterboxd users per action

- By default an action uses **all** [Letterboxd users](letterboxd-users.md) of its Workspace.
- Optionally, an action is restricted to a selected **subset** of them. The selection is stored per
  action and may only contain users of the action's Workspace. A Manager cannot save an empty
  selection; "all" is expressed by having no restriction.
- When a Letterboxd user is removed from the Workspace it is removed from every selection. If that
  empties a selection, the action **stays restricted, to nobody** (it has no active users), so
  that removing a user never makes an action cover more users than before. A Manager can select
  users again or switch the action back to all users.
- This control, like **enabled**, is a basic control of **every** action type, independent of the
  type-specific configuration.
- Where an action compares data against users (e.g. watchlists), it matches against exactly the users
  that are active for that action.

## Execution

- Most actions run **on a schedule or in a background worker**; they are not triggered by channel
  input (channels are outbound only).
- Each action instance keeps its own state (for example what was already notified), so that restarts
  and repeated runs do not duplicate messages.
- Scheduling and execution mechanics (task queue, single worker, scheduler) are specified in
  [worker.md](worker.md). Each type defines the interval of its runs there; until a type's trigger is
  specified, it is not scheduled.

## Action types

All types below are **Placeholders** as far as running is concerned: only their configuration is
specified, trigger, state and output messages will be specified before implementation. An action
that stores its configuration without doing anything yet can still be created.

### Cinema program

Compares the cinema program (from Kinoheld) with data of the active Letterboxd users (at first
their watchlists) and reports matches.

Type id: `cinema_program`. One action covers **one cinema**; to watch several cinemas, add one action
per cinema. Title: the cinema's name. **Specified so far: configuration only.** Trigger, state and output
messages are still *Placeholder*; until they are specified the action can be created and configured
but does nothing.

Configuration:

- **Cinema** (identifying): one [Kinoheld cinema](kinoheld-api.md), stored as Kinoheld cinema id.
  It is chosen in the creation dialog with the **cinema selector**. The same cinema may be used
  by several actions. If the output turns out to need combining the cinemas of a Workspace (for
  example a film that plays in two of them), that is an *Open question* of the output
  specification.
  - **One search field.** The text is used twice: as a **name** search over cinema names, and as
    a **place** search (city or postcode). At least 2 characters.
  - Places are **ranked by relevance** (Kinoheld's own order is arbitrary): exact name first, then
    names that start with the text, then names with a word starting with it, then names containing
    it; within a group the larger share of the name that was typed wins. So "Koblenz" finds
    "Koblenz am Rhein" before "Kettig bei Koblenz am Rhein". The first place is the one used for
    the nearby group.
  - Results are listed in two groups: first the cinemas whose **name matches**, then the cinemas
    **near the first matching place**, nearest first with their distance, within a radius of
    15 km by default (selectable: 15, 25, 50, 100). A cinema is not listed twice.
  - A button **"use my location"** takes the browser's location as the place instead; the nearby
    group then shows that location, with or without text in the field, and a button returns to the
    text-based place.
  - Each result shows the cinema's picture (if it has one; see [kinoheld-api.md](kinoheld-api.md)),
    name and city; hovering or tapping the city shows the full address. Picking a result **creates
    one action for that cinema** right away; the selector stays open so several cinemas can be
    picked, and cinemas that already have an action of this Workspace are marked as added.
  - The selector is only available to Managers (it consumes API quota).
- **Compare with**: which data of the active Letterboxd users the program is compared with,
  selected with checkboxes. New actions start with all options; none selected is allowed (the
  action then compares nothing).
  Options so far: **`watchlist`** (the users' watchlists). More are added with their own
  specification.
- Compared against all Letterboxd users active for this action (see above).

### Activity

Type id: `activity`. Announces what the active Letterboxd users do on Letterboxd. Title: the number of
selected activity types ("5 activity types"). **Specified so far:
configuration only.** Trigger, state and output messages are still *Placeholder* (they are
migrated from the predecessor project, which polled each user's own activity every 2 minutes and
remembered the time of the latest announced activity per user); until they are specified the
action can be created and configured but does nothing.

Configuration:

- **Activity types**: which kinds of activity are announced, selected with checkboxes. New
  actions start with all options; none selected is allowed (the action then announces nothing). Only the user's **own** activity is
  considered. Options (the Letterboxd activity type each stands for):
  - **`diary`**: a film was logged in the diary (`DiaryEntryActivity`)
  - **`review`**: a review was published (`ReviewActivity`)
  - **`watchlist`**: a film was added to the watchlist (`WatchlistActivity`)
  - **`like`**: a film was liked (`FilmLikeActivity`)
  - **`rating`**: a film was rated (`FilmRatingActivity`)

  Other Letterboxd activity types (lists, comments, follows, stories, ...) are not offered; they
  are added with their own specification (message format) when needed.

Rank in lists: a [Track list](#track-list) or [Track dynamic list](#track-dynamic-list) action
with **Show rank** enabled adds a line "film is #N in <list>" to the messages of every enabled
Activity action of the same Workspace. Only for the types `diary` and `review`. Exact format is
*Placeholder*.

### Track list

Type id: `track_list`. Follows one specific Letterboxd list and answers "what is the next film I
have not seen?". Title: the list's name. **Specified so far: configuration only.** Trigger, state and output messages are
still *Placeholder* (predecessor: hourly check per user; a message only when the user's next
unwatched film or its position changed); until they are specified the action can be created and
configured but does nothing.

Configuration:

- **List** (identifying): exactly one [Letterboxd list](letterboxd-api.md#lists), chosen in the
  creation dialog with the **list selector**. Follow several lists by adding several actions.
  The selector is only available to Managers (it consumes API quota):
  - **One field.** Either a **link** (`https://boxd.it/<id>`; the path is the list's Letterboxd
    id) which is resolved on submit, or a **name** (at least 2 characters) which is searched as
    you type. Other links (e.g. `letterboxd.com/<user>/list/<slug>/`) cannot be resolved through
    the API and are rejected with a hint to use the share link or the search.
  - Each result shows the list's name, owner and number of films. The manager picks one result;
    it is shown for confirmation before the action is created.
- **Track next unwatched film** (checkbox): announce the next film of the list that an active
  Letterboxd user has not watched yet. New actions: on.
- **Show rank** (checkbox): the film's rank (position) in this list is added to Activity
  messages, if the film is on the list (see [Activity](#activity)). New actions: on.

### Track dynamic list

Type id: `track_dynamic_list`. Title: the order and limit ("Most popular, all time · top 100"). Like
Track list, but for a **dynamic list**: not a list curated on
Letterboxd but the result of a film query, e.g. "all-time most popular". **Specified so far:
configuration only.** Trigger, state and output messages are still *Placeholder*; until they are
specified the action can be created and configured but does nothing.

Configuration:

- **Order** (`sort`): how the films are ordered; the rank of a film is its position in that
  order. Options: `film_name`, `release_latest` (release date, latest first), `release_earliest`,
  `rating_high` (average rating, high to low), `rating_low`, `duration_longest`,
  `duration_shortest`, `popularity` (all time), `popularity_week`, `popularity_month`,
  `popularity_year`. Default `popularity`. Orders that depend on a logged-in member (own ratings,
  "with friends") are not offered: the app only uses public data.
- **Limit**: how many films from the top of the order are considered, 1 to 1000, default 100. A
  film beyond the limit has no rank.
- **Track next unwatched film** and **Show rank**: as for Track list.

These are exactly the parameters of the predecessor project (order and limit); more filters are
added with their own specification.

## Adding an action type

A new type requires, in this order: a spec section here, its configuration schema, then the
implementation. A type must not be implemented before its section describes configuration, trigger,
state and output messages.
