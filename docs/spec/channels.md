# Channels

A **channel** is an outbound destination through which a Workspace communicates. A Workspace can have
several channels.

## Direction

Channels are **outbound only** for now: the Workspace sends messages; users cannot send commands or
replies back through a channel. Inbound interaction is a possible later extension and requires a spec
change.

## Routing

Every message produced by any action of a Workspace is delivered to **all** channels of that Workspace.
There is no per-action or per-message channel selection. (A later extension could add it; not now.)

## Channel types

| Type | Status |
| --- | --- |
| **App feed** | Built in. Initial and only type implemented first |
| Telegram private chat | Planned |
| Telegram group | Planned |
| Mail / mailing list | Planned |

### App feed

- The web app itself is a built-in channel: messages are stored in the database and displayed as a
  **feed** per Workspace.
- Every Workspace has an app feed. It is created together with the Workspace and cannot be removed, so a
  Workspace always has at least one channel and messages never get lost.
- All members (Manager and Viewer) can read the feed.
- Messages are the source of truth for the feed: other channels deliver the same message content,
  and the stored message records what was sent.

## Messages

- An action produces messages; a message belongs to exactly one Workspace and records which action
  produced it and when.
- Delivery to each channel is independent; a failing channel must not prevent delivery to others.
  External channels are served through [task queues](worker.md#messages-and-channels) so that their
  rate limits can be respected.
- Messages older than **90 days** (`MATE_MESSAGE_RETENTION_DAYS`) are deleted by the daily
  housekeeping task.

### Message types

A message is **typed data, not text**. Each message type is defined in code with a fixed schema
(with a schema version). The action that creates it puts in everything a channel needs to present
it (names, links, image URLs, ids): a channel never has to call an external service or look up
other data to render a message, and a stored message stays displayable when its source changes
or disappears.

A message carries no language and no formatting. Presenting it is the job of the
**channel handler**: each channel type has a handler that converts a message into the channel's
native form (the app feed: a frame in the web UI, in the browser's language; Telegram, later: one
or more chat messages with photo, parse mode, ...). A channel type that needs a language will get
a setting for it when it is added.

A message is stored as: id, Workspace, the action that produced it (kept as a reference that is
cleared when the action is deleted), type, schema version, payload (JSON) and time.

Types so far:

- **`next_unwatched`** (from [Next unwatched tracking](actions.md#next-unwatched-tracking)):
  - `user`: the Letterboxd user (id, username, display name, avatar URL)
  - `source`: `kind` (`list` or `dynamic_list`), `name` and `url` (the list; for a dynamic list
    the name is absent and `sort`, `limit` are given instead, plus the `url` of the matching
    Letterboxd films page)
  - `film`: id, name, release year, poster URL, url; absent if the user is *done*
  - `rank`: the film's rank in the source; absent if *done*

- **`activity`** (from the [Activity](actions.md#activity) action):
  - `kind`: `diary`, `review`, `watchlist`, `like` or `rating`; `when`: when it happened on Letterboxd
  - `user`: as above; `pronoun`: the pronoun the user chose on Letterboxd (`subject`, `possessive`,
    English words as the API gives them), if any, for texts like "added to his diary"
  - `film`: id, name, release year, poster URL, url, `directors` (names), and, if known, the
    statistics: `rating` (average), `watches`, `likes`, `reviews` and `histogram` (counts per
    half star, 0.5 to 5)
  - `rating` (the user's stars, 0.5 to 5), `liked`, `rewatch`, `tags`: details of the log entry,
    where they apply and are set
  - `review`: `text` (**plain text**, markup removed) and `spoilers`; only if there is a review
  - `ranks`: list of `{source, rank}` for the lists with *Show rank* (diary and review only)

### Delivery

Writing the message makes it appear in the app feed. For every **external** channel of the
Workspace a delivery task is enqueued in the same transaction, see
[worker.md](worker.md#messages-and-channels). There are no external channels yet; the handler
interface and the fan-out exist and are tested with a fake channel.
