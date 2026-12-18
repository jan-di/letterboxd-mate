# Actions

An **action** is a configured instance of a predefined **action type**. Actions are what a Set
actually does.

## Principles

- Action types are **predefined in code**. Managers cannot invent new types, only add instances of
  existing ones.
- A Set can have **multiple actions of the same type**. Each instance has its own configuration and
  its own state. Example: the "track list" type targets one specific Letterboxd list; to follow three
  lists, add three actions.
- An action belongs to exactly one Set.
- An action has no name of its own: its **title** is derived from its defining setting (the cinema,
  the list, ...; see each type) and falls back to the type's name. Titles are computed for display,
  never stored, and need not be unique. An action can be enabled or disabled without deleting it.
  New actions are enabled.
- Some types have an **identifying setting** (cinema, list). It is chosen when the action is
  created, is required, and cannot be changed afterwards; to follow something else, add another
  action. All other settings are edited later.
- Only Managers add, change and remove actions; all members can see them.
- Actions deliver their output as messages to all [channels](channels.md) of the Set.

## Status

Every action remembers its **last run**: when it was, whether it worked and, if not, the error.
A run works if it could handle all its users; it fails if Letterboxd could not be reached (the
task is retried, and the failure is recorded for each attempt) or if data could not be read
(for example the list no longer exists, or a user is private; the error names the user). A later
successful run replaces it. A failure is only shown in the status and written to the worker's log;
it is **not** sent to the channels, whose recipients cannot act on it. Failures that are not
Letterboxd's own errors show a generic error: details stay in the worker's log. Runs that do nothing (disabled action, no users, *Track next
unwatched film* off) record nothing. The UI shows it in the block like the
[last send attempt of a channel](channels.md#test-message).

## Test run

A Manager can start a **test run** of a saved action (button *Test* in its block; not for a new
or edited action, the test uses the **saved** configuration). It is a run as in
[Execution](#execution) with **force**: the action announces again what it would announce,
whatever its state says, so the output can be seen on demand.

- The messages of a test run are marked as **test messages** (`test` flag of the
  [message](channels.md#messages)): the app feed and the channels show them as such, so nobody
  mistakes them for new activity.
- A test run is refused if the action would do nothing anyway (disabled, or its type's switches
  select nothing: *Track next unwatched film* off, no *Compare with*, no activity types), and
  **while a run of the same action is queued or running** (scheduled, triggered or test).
- A Manager can remove all test messages of the Set in one go (danger zone of the settings).
- It is queued like any run (task of the type's run task with `force`, one attempt only, no
  retry) and its outcome is recorded as the action's [last run](#status).
- Force means, per type:
  - **Next unwatched tracking**: every active user's current next unwatched film (or *done*) is
    announced, even if film and rank are unchanged.
  - **Activity**: the activity of the selected types of the **last 7 days** is announced, oldest
    first (it is fetched if the cache does not reach back that far), instead of what is newer
    than the state; this includes users the action has not seen yet (no baseline).
  - **Cinema program**: every current match is announced (watchlist, and watched
    matches that qualify), with all its cinemas marked as new. The turn of a test run covers
    **only the cinema of the tested action** (not the whole Set, see
    [Cinema program execution](#cinema-program-execution)), so a test shows what this action
    alone finds.
- A test run does not change what later runs announce: the state is moved as a normal run would
  move it (activity: to the newest activity), so what a test run announced is not announced
  again as new.

## Letterboxd users per action

- By default an action uses **all** [Letterboxd users](letterboxd-users.md) of its Set.
- Optionally, an action is restricted to a selected **subset** of them. The selection is stored per
  action and may only contain users of the action's Set. A Manager cannot save an empty
  selection; "all" is expressed by having no restriction.
- When a Letterboxd user is removed from the Set it is removed from every selection. If that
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

[Activity](#activity), [Track list](#track-list), [Track dynamic list](#track-dynamic-list) and
[Cinema program](#cinema-program) are fully specified and run.

### Cinema program

Compares the cinema program (from Kinoheld) with data of the active Letterboxd users (their
watchlists and their watched films) and announces when a film they want to see, or might want to
see again, starts playing.

Type id: `cinema_program`. One action covers **one cinema**; to watch several cinemas, add one action
per cinema. Title: the cinema's name. Trigger, state and output: see
[Execution](#cinema-program-execution).

Configuration:

- **Cinema** (identifying): one [Kinoheld cinema](kinoheld-api.md), stored as Kinoheld cinema id.
  It is chosen in the creation dialog with the **cinema selector**. The same cinema may be used
  by several actions. The cinemas of a Set are combined in the output, see
  [Execution](#cinema-program-execution).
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
    name and city; hovering or tapping the city shows the full address. Picking a result **adds
    one action for that cinema** to the draft (created when the Set's settings are saved); the selector stays open so several cinemas can be
    picked, and cinemas that already have an action of this Set are marked as added.
  - The selector is only available to Managers (it consumes API quota).
- **Compare with**: which data of the active Letterboxd users the program is compared with,
  selected with checkboxes. New actions start with `watchlist` only (the other options are opt-in,
  because they can announce many films at once); none selected is allowed (the action then
  compares nothing).
  Options so far: **`watchlist`** (the users' watchlists) and **`watched`** (the films the users
  have watched, to see a favourite again in the cinema, e.g. for an anniversary). More are added
  with their own specification.
- **Minimum rating** (applies to `watched`): optional, 0.5 to 5 stars in steps of half a star.
  Empty (the default) means every watched film counts; with a value, only films the user rated
  with at least that many stars count (a watched film without rating does not). It is only
  shown and used while `watched` is selected.
- Compared against all Letterboxd users active for this action (see above).

#### Cinema program: Execution

- **Trigger**: once per hour for every enabled action (task type `action.cinema_program.run`, see
  [worker.md](worker.md#scheduler)). The run is cheap when nothing changed, because everything it
  reads is cached ([caching.md](caching.md)). If *Compare with* is empty, or the action has no
  active users, a run does nothing.
- **Program**: the films of the cinema with their showtimes, from Kinoheld. A showtime in the
  past does not count. A film that has no upcoming showtime is not shown.
- **Matching**: a Kinoheld film carries no Letterboxd id, so each film of the program is
  **matched** to a Letterboxd film, see [kinoheld-api.md](kinoheld-api.md#matching-films-to-letterboxd).
  Films without a match are ignored. A match never changes and is cached for good.
- **Watchlist**: the film ids on the watchlist of each active Letterboxd user, cached and kept up
  to date, see [caching.md](caching.md). A film is a **watchlist match** for a user if it is on the
  user's watchlist and is shown in a cinema the user is active for.
- **Watched**: the films each active Letterboxd user has watched, with the user's rating (cached,
  see [caching.md](caching.md)). A film is a **watched match** for a user if the user has watched
  it, its rating satisfies the *minimum rating* (if set), and it is shown in a cinema the user is
  active for. Letterboxd does not tell when a film was watched, so "watched in the cinema" is
  derived from the state, see below.
- **A turn covers the Set.** A run does not look at its own cinema only but at **all enabled
  Cinema program actions of the Set** (that compare with anything), each for its own active
  users and options. The options *Compare with* and *minimum rating* of an action only apply to
  the cinema of that action: a film is a match for a user and cinema if some covering action of
  that cinema has the option and the film qualifies for it. A film that turns up in several cinemas of the Set at the same time therefore produces
  **one** message listing all of them, whichever action runs first; the runs of the other actions
  find nothing new. Cinemas whose program cannot be read are left out of the turn (the run of their
  own action reports the failure); nothing is concluded about them. Exception: a
  [test run](#test-run) covers only its own action (and so its own cinema).
- **State**: per Set, Letterboxd user, film and **source** (`watchlist` or `watched`), the
  **cinemas the film was last announced for** (watchlist) or **last seen in** (watched, see
  below). Watchlist, in a turn, for each user and film, with *C* the cinemas that show it now and
  *S* the state:
  - *C* contains a cinema that is not in *S* → **announce** (the film is shown in a new cinema,
    again after a gap, or for the first time); the message lists all of *C* and marks the new ones;
  - otherwise nothing is announced; this includes a film that stopped playing in some cinema, or
    that is not shown anywhere anymore, or that left the watchlist;
  - then the state becomes *C*. The state of a film that is shown nowhere is removed, so it is
    announced again if it comes back. The state of a cinema that the turn did not cover (its
    program could not be read, its action is disabled or the user is not active for it) is kept
    as it was.
  
  - **Removal grace period**: a cinema that stops showing a film stays in the state (as if the
    film still played there) for the grace period, **24 hours** by default
    (`MATE_CINEMA_REMOVAL_GRACE_HOURS`, 0 = off). A film that is missing from a program only
    briefly (Kinoheld sometimes drops it for a run or two) is therefore not announced again when
    it is back; only a removal that lasts longer than the grace period counts. The cinema is
    kept in the state with the time it was first missing; it leaves the state when the grace
    period has passed, and the time is forgotten when the film shows up again. This applies to
    both sources.

  The state is saved in the same transaction as the messages, so a repeated run neither loses nor
  duplicates them. The first run announces what is on right now (there is no baseline: the result
  is the short list of watchlist films that play, not the whole history).

  **Watched** is announced differently, because a film you watch while it is in the cinema must
  not be announced right afterwards. Its state is *every* film of the program that is matched
  to a Letterboxd film (not only those that qualify), per user: the cinemas that showed it in
  the last turn that covered them. In a turn, with *C* and *S* as above:
  - the film is a watched match, and *S* is empty (it was shown nowhere in the last turns: it
    starts playing, or comes back after it had left all cinemas) → **announce**;
  - otherwise nothing is announced. In particular: a film that is already playing when the user
    watches it (or rates it, or lowers the minimum) stays silent until it has left all cinemas
    and starts again; a further cinema for a film that is already playing is not announced.
  - then the state becomes *C* (covered cinemas only, like for the watchlist); it is removed
    when *C* is empty.

  The first run therefore announces watched films that play right now (no baseline), including
  one the user watched yesterday in the cinema; Letterboxd gives no way to tell.

  **Both sources**: if a film is a match for a user through the watchlist and through watched in
  the same turn, **one** message is produced (as a watchlist match); both states are updated.
- **Output**: one [`cinema_match` message](channels.md#message-types) per user and film. Like
  other messages it carries the Letterboxd film with its statistics (cached; without them if they
  cannot be fetched) and, per cinema, the next showtime, the days it runs and a link to Kinoheld.
  It says whether it is a watchlist or a watched match (with the user's rating, if any).
- **Failure**: a user whose data cannot be read (not found, private) is skipped and logged;
  if Letterboxd or Kinoheld cannot be reached the run fails and is retried by the task queue.
  Kinoheld's errors are shown like Letterboxd's in the [status](#status).

### Activity

Type id: `activity`. Announces what the active Letterboxd users do on Letterboxd. Title: the number of
selected activity types ("5 activity types"). Trigger, state and output: see below.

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

Execution:

- **Trigger**: every 2 minutes per enabled action (task type `action.activity.run`, see
  [worker.md](worker.md#scheduler)).
- **Activity**: the user's **own** activity of the selected types, as Letterboxd reports it, with
  its creation time. All activity of a user is fetched and cached globally, once, however many
  actions and Sets want it (see [caching.md](caching.md#shared-fetching)).
- **State**: per action and Letterboxd user, the creation time of the newest activity that was
  handled. A run announces every activity of a selected type that is newer, oldest first, and
  then moves the state to the newest activity **of any type** (so unselected types are not looked
  at again). Activity types that are not offered above are ignored.
- **First run (baseline)**: an action that has not seen a user yet announces **nothing** for that
  user; it records the user's newest activity as the starting point. (The predecessor announced a
  user's whole history; adding a user to an action must not flood the feed.) Activity that
  happens after the action was created is announced; selecting more types later does not announce
  the past.
- **Output**: one [`activity` message](channels.md#message-types) per announced activity. Per
  message the run also fetches the film's statistics (cached, see [caching.md](caching.md)); if
  they cannot be fetched the message is written without them.
- **Failure**: like [Next unwatched tracking](#next-unwatched-tracking): a user who cannot be read
  is skipped and logged, any other Letterboxd error fails the run (retried; nothing is lost
  because the state only moves together with the messages).

Rank in lists: a [Track list](#track-list) or [Track dynamic list](#track-dynamic-list) action
with **Show rank** enabled adds the film's rank in its list to the `activity` messages of every
enabled Activity action of the same Set, if the film is on that list. Only for the types
`diary` and `review`. Only **enabled** track actions count. A message carries one rank per
source (two actions on the same source count once). The ranking is the cached ranking of
[Next unwatched tracking](#next-unwatched-tracking) (fetched if not cached yet).

### Track list

Type id: `track_list`. Follows one specific Letterboxd list and answers "what is the next film I
have not seen?". Title: the list's name. Trigger, state and output: see
[Next unwatched tracking](#next-unwatched-tracking).

Configuration:

- **List** (identifying): exactly one [Letterboxd list](letterboxd-api.md#lists), chosen in the
  creation dialog with the **list selector**. Follow several lists by adding several actions.
  The selector is only available to Managers (it consumes API quota):
  - **One field.** Either a **link** (`https://boxd.it/<id>`; the path is the list's Letterboxd
    id) which is resolved on submit, or a **name** (at least 2 characters) which is searched as
    you type. A `letterboxd.com/<user>/list/<slug>/` link is resolved through the API search
    ([details](letterboxd-api.md#lists)); other links are rejected with a hint.
  - Each result shows the list's name, owner and number of films. The manager picks one result;
    it is shown for confirmation before the action is created.
- **Track next unwatched film** (checkbox): announce the next film of the list that an active
  Letterboxd user has not watched yet. New actions: on.
- **Show rank** (checkbox): the film's rank (position) in this list is added to Activity
  messages, if the film is on the list (see [Activity](#activity)). New actions: on.

### Track dynamic list

Type id: `track_dynamic_list`. Title: the order and limit ("Most popular, all time · top 100"). Like
Track list, but for a **dynamic list**: not a list curated on
Letterboxd but the result of a film query, e.g. "all-time most popular". Trigger, state and
output: see [Next unwatched tracking](#next-unwatched-tracking).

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

### Next unwatched tracking

Shared by [Track list](#track-list) and [Track dynamic list](#track-dynamic-list). Both are
the same thing over a different **source**: a source is an ordered sequence of films. For a list
it is the list's entries in the list's order; for a dynamic list it is the first *limit* films of
the chosen order.

- **Trigger**: once per hour for every enabled action (task types `action.track_list.run` and
  `action.track_dynamic_list.run`, see [worker.md](worker.md#scheduler)). A newly created action
  runs on the next scheduler tick. If **Track next unwatched film** is off, a run does nothing.
- **Next unwatched film** of a Letterboxd user: the first film of the source the user has not
  watched. Its **rank** is its 1-based position in the source. If the user has watched every film
  of the source (for a dynamic list: every film within the limit), there is no next film and no
  rank: the user is *done*.
- **Per run**, for each Letterboxd user active for the action (see above): determine the next
  unwatched film and rank. The next unwatched film is always asked from Letterboxd (never from a
  long-lived cache, so a change is seen in the next run), but see
  [shared fetching](caching.md#shared-fetching) below: actions of any Set that need the same
  answer at about the same time share one request.
- **State**: per action and Letterboxd user, the film and the rank last announced (or *done*).
  A message is produced when there is no state yet (the first run announces the current state for
  every user), or when the film **or the rank** differs from the state. The state is saved in
  the same transaction as the message, so a repeated run neither loses nor duplicates it.
- **Watched film**: when an [Activity](#activity) run sees that a user watched a film (a `diary`
  entry or the film marked as watched, whatever the action's selected types) which is the film
  last announced as that user's next unwatched film of a track action, that action is evaluated
  again right away (a task is queued, the shared answer for the user and source is discarded)
  instead of at the next hourly run. This applies to the track actions of **every Set** the user
  is in, not only the Set of the Activity action that saw it; the user needs an enabled Activity
  action in at least one Set for it to be noticed.
- **Output**: one [`next_unwatched` message](channels.md#message-types) per changed user.
- **Failure**: a Letterboxd user whose data cannot be read (not found, private) is skipped and
  logged; the other users are still handled. If Letterboxd is not reachable the run fails and is
  retried by the task queue.
- **Rank in lists** (the *Show rank* option) is not part of this; it belongs to the Activity
  action.

## Adding an action type

A new type requires, in this order: a spec section here, its configuration schema, then the
implementation. A type must not be implemented before its section describes configuration, trigger,
state and output messages.
