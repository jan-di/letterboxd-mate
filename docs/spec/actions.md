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
- An action can be enabled or disabled without deleting it.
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

### Cinema program vs. watchlist

Compares the cinema program (from Kinoheld) with the watchlists of the active Letterboxd users and
reports matches.

- Cinema selection (which cinemas / region) is configured **per action**.
- Matched against all Letterboxd users active for this action.

### Track list

Follows one specific Letterboxd list and answers "what is the next film I have not seen?".

- Configured with exactly one list. Follow several lists by adding several actions.

### Diary activity

Notifies about diary activity (new entries) of the active Letterboxd users.

## Adding an action type

A new type requires, in this order: a spec section here, its configuration schema, then the
implementation. A type must not be implemented before its section describes configuration, trigger,
state and output messages.
