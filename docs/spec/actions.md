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
- An action has a **name** (1 to 80 characters, chosen by the Manager) and can be enabled or
  disabled without deleting it. New actions are enabled.
- Only Managers add, change and remove actions; all members can see them.
- Actions deliver their output as messages to all [channels](channels.md) of the Workspace.

## Letterboxd users per action

- By default an action uses **all** [Letterboxd users](letterboxd-users.md) of its Workspace.
- Optionally, an action is restricted to a selected **subset** of them. The selection is stored per
  action. An empty selection is not a valid restriction; "all" is the absence of a restriction.
- Where an action compares data against users (e.g. watchlists), it matches against exactly the users
  that are active for that action.

## Execution

- Most actions run **on a schedule or in a background worker**; they are not triggered by channel
  input (channels are outbound only).
- Each action instance keeps its own state (for example what was already notified), so that restarts
  and repeated runs do not duplicate messages.
- Scheduling and worker mechanics are an **open question**, specified when the first action is built.

## Action types

All types below are **Placeholders**: only intent is fixed, exact semantics will be specified before
implementation.

### Cinema program

Compares the cinema program (from Kinoheld) with data of the active Letterboxd users (at first
their watchlists) and reports matches.

Type id: `cinema_program`. **Specified so far: configuration only.** Trigger, state and output
messages are still *Placeholder*; until they are specified the action can be created and configured
but does nothing.

Configuration:

- **Cinemas**: the list of [Kinoheld cinemas](kinoheld-api.md) whose program is relevant, stored as
  Kinoheld cinema ids (a cinema appears at most once per action). The list may be empty (a freshly
  added action has no cinemas yet). Cinemas are chosen with the **cinema selector**:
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
    name and city; hovering or tapping the city shows the full address. The manager picks results
    to add them, and removes cinemas from the list again.
  - The selector is only available to Managers (it consumes API quota).
- **Compare with**: which data of the active Letterboxd users the program is compared with,
  selected with checkboxes. At least one must stay selected; new actions start with all options.
  Options so far: **`watchlist`** (the users' watchlists). More are added with their own
  specification.
- Compared against all Letterboxd users active for this action (see above).

### Track list

Follows one specific Letterboxd list and answers "what is the next film I have not seen?".

- Configured with exactly one list. Follow several lists by adding several actions.

### Diary activity

Notifies about diary activity (new entries) of the active Letterboxd users.

## Adding an action type

A new type requires, in this order: a spec section here, its configuration schema, then the
implementation. A type must not be implemented before its section describes configuration, trigger,
state and output messages.
