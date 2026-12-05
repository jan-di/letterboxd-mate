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
- Further message structure (content format, retention) is an **open question** to be specified
  before the first action is implemented.
