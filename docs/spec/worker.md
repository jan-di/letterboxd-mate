# Worker and task queue

All background work (scheduled action runs, delivery to external [channels](channels.md), housekeeping)
runs as **tasks** in a **single worker**. The queue is a table in Postgres; no extra infrastructure.

## Process model

- The worker is its own process (`mate worker`), deployed as a **second container** of the same
  image, next to the API. The API never executes tasks.
- There is **exactly one** worker. It takes a Postgres **advisory lock** on startup and exits if
  another worker holds it, so an overlapping deploy cannot run tasks twice. The lock lives on a
  dedicated connection; if that connection is lost the worker exits (the container restarts it).
- The worker does not migrate the database. It waits (up to a minute) until the API has brought the
  schema to the current revision, and exits otherwise.
- Inside, the worker runs two concurrent asyncio loops: the **scheduler** (creates tasks) and the
  **executor** (runs them). Tasks run **one at a time**; handlers must be bounded by a timeout
  (`MATE_TASK_TIMEOUT_SECONDS`, default 300).

## Tasks

A task is one row of the `tasks` table. The same table is the queue **and** the history of finished
tasks.

| Field | Meaning |
| --- | --- |
| `queue` | Name of the queue: `default` now; later e.g. `telegram`, `mail` |
| `type` | Handler to run, e.g. `housekeeping.purge_tasks`. Handlers are registered in code |
| `payload` | JSON arguments (ids, never secrets) |
| `status` | `pending`, `running`, `done`, `failed` |
| `run_at` | Not before this time (delays, retry backoff) |
| `attempts`, `max_attempts` | Attempts started so far / allowed (default 3) |
| `dedupe_key` | At most one **open** (`pending` or `running`) task per key; enqueueing a duplicate is a no-op |
| `throttle_key` | Rate-limit group inside the queue, e.g. `telegram:<chat id>` |
| `created_at`, `started_at`, `finished_at`, `error` | Timing and the last error |

Rules:

- **Enqueueing** happens in the caller's transaction (services never commit), so a task exists
  exactly if the change that caused it was committed. Enqueueing sends a Postgres `NOTIFY` that wakes
  the worker.
- **Claiming** uses `SELECT … FOR UPDATE SKIP LOCKED`, oldest `run_at` first.
- **Failure**: an exception (or timeout) records the error. While attempts remain, the task goes back
  to `pending` with exponential backoff (30 s, 60 s, 120 s, … at most 1 h). Afterwards it is `failed`.
  An unknown `type` fails immediately.
- **Crash**: on startup the worker finds tasks still `running` (it is the only worker, so they were
  interrupted). They return to `pending`, or become `failed` if no attempts remain. Handlers must
  therefore be **idempotent**, or record their progress in the same transaction as their effects.
- The attempt is counted when the task is claimed, so a task that crashes the worker cannot loop forever.
- **Retention**: finished tasks (`done`, `failed`) are deleted after **30 days**
  (`MATE_TASK_RETENTION_DAYS`) by the periodic task `housekeeping.purge_tasks`.

## Waking up

The worker sleeps until the earliest of: a `NOTIFY` on the channel `mate_tasks`, the next `run_at` of
a pending task, the end of a throttle window, or 60 s. `NOTIFY` is only a hint to reduce latency
(it is lost while the listener is disconnected); correctness never depends on it.

## Queues and throttling

- All queues are served by the same executor. A queue only groups tasks for display and carries its
  rate-limit configuration, defined in code.
- A queue may define a **minimum interval per `throttle_key`**: after a task with that key was
  started, no other task with the same key of that queue is claimed before the interval has passed.
  Other keys and queues are not delayed. Throttle state is kept in memory; after a worker restart
  at most one extra interval is waited.
- The queue `default` is not throttled. The queue `telegram` allows one delivery per chat
  (`throttle_key` `telegram:<chat id>`) every **3 s**, which respects Telegram's limits (1 message
  per second in a private chat, 20 per minute in a group). The queue for mail is added with that
  channel.

## Scheduler

- Every 15 s the scheduler enqueues the tasks that are due. What is due is derived from the data,
  not from timers held in memory: a periodic job is due when no task with its `dedupe_key` was created
  within its interval, so restarts neither lose nor duplicate runs. (This is why finished tasks are kept
  for far longer than any interval.)
- **Global periodic jobs** are defined in code. So far: `housekeeping.purge_tasks` and
  `housekeeping.purge_messages` ([retention](channels.md#messages)) and
  `housekeeping.purge_activity` (cached member activity older than 7 days), all daily.
- **Action runs**: each [action type](actions.md) defines the task type and the interval of its runs.
  Per **enabled** action of the type, a due run is enqueued with the `dedupe_key`
  `<task type>:<action id>`. Disabled actions are not scheduled. So far:

  | Action type | Task type | Interval |
  | --- | --- | --- |
  | `track_list` | `action.track_list.run` | 1 hour |
  | `track_dynamic_list` | `action.track_dynamic_list.run` | 1 hour |
  | `activity` | `action.activity.run` | 2 minutes |
  | `cinema_program` | `action.cinema_program.run` | 1 hour |

Besides its scheduled runs, an action run task can be queued by hand as a **test run**
([actions.md](actions.md#test-run)): payload `force: true`, a single attempt, `dedupe_key`
`<task type>:<action id>:test`. The run handlers pass the flag on to the run.

## Messages and channels

An action run writes its [messages](channels.md#messages) (this is also what the app feed shows)
and, in the **same transaction**, enqueues one task `channel.deliver` per external channel of the
Set and message, into that channel's queue, with the channel's destination as
`throttle_key`. The payload holds the message id and the channel, never the message content. A
failing external channel therefore never blocks or loses the others (see
[channels.md](channels.md)). A delivery to a channel that was removed meanwhile is dropped.

## Telegram bot

If the bot is configured, the worker long-polls its updates (`getUpdates`), answers `/start` and `/settings` and
completes [pairings](channels.md#pairing-adding-a-channel) with `/pair`. It is the only consumer
of the bot's updates (there is exactly one worker; do not poll the same bot elsewhere). A stop
request ends the long poll at once.

### Bot profile

On every start (once, after the worker has taken its lock) the worker sets the bot's public profile
through the Bot API, so the profile always matches code and configuration and no BotFather steps
are needed:

- the **profile picture** (the app icon, shipped with the backend),
- the **short description** (at most 120 characters; shown on the bot's profile page and in
  share-link previews) and the **description** (at most 512; shown in the empty chat before
  `/start`). The description contains the app's public URL (`MATE_PUBLIC_URL`),
- the **commands** (`/start`, `/settings`, `/pair`, see [channels.md](channels.md#pairing-adding-a-channel)),
- the **default administrator rights**: none, for groups and for channels,
- the **name**: `MATE_TELEGRAM_BOT_NAME`, default `Letterboxd Mate`.

Texts, commands and name are only written if they differ from what Telegram has. Each part is
independent: one that Telegram rejects is logged and does not stop the others or the worker.
The profile is global to the bot, so a development setup must use its own bot, not the production
one.

## Heartbeat

- Every scheduler tick (15 s) the worker writes a **heartbeat**: one row (`worker_heartbeat`) with
  when this worker started, when it last beat and the type of the task it is running right now (if
  any). The beat comes from the scheduler loop, which is independent of the task being executed, so a
  long task does not look like a dead worker.
- The worker counts as **alive** if its last beat is at most **60 s** old, measured by the database
  clock. A worker that is hung, crashed or never started has no fresh beat; a graceful stop does not
  clear the row, it just ages.
- The [admin area](admin.md#tasks) shows the state. `mate worker --check` exits 0 if the worker is
  alive and 1 otherwise, for use as the container health check of the worker (give it a start period
  of about a minute).

## Observability

### Metrics

If `MATE_METRICS_TOKEN` is set, the API serves `GET /metrics` for Prometheus (OpenMetrics when the
`Accept` header asks for it); without the setting there is no such endpoint. Requests need
`Authorization: Bearer <token>` (compared in constant time), otherwise they get 401. The metrics are
the API's own HTTP counters (labelled by route template, never by raw path) plus state read from the
database at scrape time: database reachability, the worker heartbeat (age, start time, alive), tasks by
queue and status, the age of the oldest due pending task, failures in the last hour, and counts of
users, Sets, Letterboxd users, messages, actions and channels. The worker has no port; it is
monitored through its heartbeat and queue, so no data is lost between processes. If the database cannot
be queried, only `mate_db_up 0` is emitted.

Admins see all tasks in the [admin area](admin.md#tasks). The worker logs one line per task start,
finish and failure (type, queue, id, duration; never the payload).
