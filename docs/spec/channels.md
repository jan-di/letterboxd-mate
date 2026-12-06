# Channels

A **channel** is an outbound destination through which a Set communicates. A Set can have
several channels.

## Direction

Channels are **outbound only**: the Set sends messages; users cannot send commands or
replies back through a channel. The one exception is **pairing**: to connect a channel (see
[Telegram](#telegram)) the bot listens for its commands, `/pair` and `/start` (and `/settings`, which only answers). Other inbound interaction is a possible later extension and requires a spec change.

## Routing

Every message produced by any action of a Set is delivered to **all** channels of that Set
that take it. There is no per-action or per-message channel selection. (A later extension could add
it; not now.) Like [actions](actions.md#letterboxd-users-per-action), an external channel has two
basic settings:

- **Enabled** (default yes, except that a Telegram channel starts disabled when it is paired and
  is switched on when the manager saves its settings in the web UI, so that it does not receive
  anything before it was configured). A disabled channel receives nothing; deliveries that were already
  enqueued are dropped. The app feed cannot be disabled.
- **Letterboxd users**: by default the channel takes messages about **all** of the Set's
  [Letterboxd users](letterboxd-users.md); optionally it is restricted to a selected **subset**, and
  then only receives messages whose Letterboxd user (the `user` of the message) is in it. Messages
  without a user only go to unrestricted channels. The rules for the selection are those of
  actions: at least one user when saving, and a selection that is emptied by removing a user stays
  restricted, to nobody.

External channel types that present text also have a **language** setting, see
[Language](#language).

Both are checked when the message is written (when the delivery tasks are enqueued) and `enabled`
once more when the delivery is sent.

## Channel types

| Type | Status |
| --- | --- |
| **App feed** | Built in |
| **Telegram** (private chat or group) | Implemented |
| Mail / mailing list | Planned |

Managers add and remove external channels in the Set settings; all members can see them.
Removing a channel stops further deliveries; already enqueued deliveries to it are dropped. The
feed channel cannot be removed.

### App feed

- The web app itself is a built-in channel: messages are stored in the database and displayed as a
  **feed** per Set.
- Every Set has an app feed. It is created together with the Set and cannot be removed, so a
  Set always has at least one channel and messages never get lost.
- All members (Manager and Viewer) can read the feed.
- Messages are the source of truth for the feed: other channels deliver the same message content,
  and the stored message records what was sent.

## Messages

- An action produces messages; a message belongs to exactly one Set and records which action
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
native form (the app feed: a frame in the web UI, in the browser's language; Telegram: one or
more chat messages with photo, parse mode, ...). A channel type that needs a language has a
setting for it, see [Language](#language).

### Language

A channel type whose messages contain text (Telegram; later mail) has a **language** setting per
channel: `en` (English) or `de` (German). The handler picks the texts of the message from its
catalog for that language; the stored message stays language-free. The app feed is not affected: it
follows the language of the web UI. Managers change it in the channel's settings; all members can
see it. A channel type without text (none so far) has no language setting.

- **Default**: a channel starts in the language of the person who connected it, if known (for
  Telegram: the `language_code` of the user who sent the pairing command; any `de-*` is German),
  otherwise English. Channels that existed before the setting are English. Pairing a chat again
  that already is a channel keeps its language.
- **Scope**: everything the handler sends to the channel: messages, the test message and the
  confirmation of pairing. The bot's answers to a chat that is not connected (`/start`, `/pair`
  without or with a wrong code) use the language of the person who wrote the command, as the chat
  has no language yet.
- **What is translated**: the fixed texts (sentences, headings, names of list orders). Film
  titles, names, review texts and tags are shown as stored. In German the possessive of
  "added to ... diary/watchlist" is derived from the Letterboxd pronoun's subject (he/she), `dem`/`der`
  if none, like in the web app. Numbers and the statistics lines are the same in both languages.
- Adding a language means adding it to the handler's catalog and to the list of languages the
  setting accepts.

A message is stored as: id, Set, the action that produced it (kept as a reference that is
cleared when the action is deleted), type, schema version, payload (JSON), time and the **test
flag**. The flag is set on messages of an action's [test run](actions.md#test-run); it is not part
of the payload. The app feed shows such a message with a *Test* tag, Telegram adds a line
("🧪 Test run: not new activity") above its first chat message and sends all its chat
messages silently (no notification).

Types so far:

- **`next_unwatched`** (from [Next unwatched tracking](actions.md#next-unwatched-tracking)):
  - `user`: the Letterboxd user (id, username, display name, avatar URL)
  - `source`: `kind` (`list` or `dynamic_list`), `name` and `url` (the list; for a dynamic list
    the name is absent and `sort`, `limit` are given instead, plus the `url` of the matching
    Letterboxd films page)
  - `film`: as in `activity` below (id, name, release year, poster URL, url, directors and, if
    known, the statistics); absent if the user is *done*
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
  - `review`: `text` (plain text), `html` (the same text with **safe formatting markup**: bold,
    italic, underline, strikethrough, links to http(s), code, quotes and line breaks; everything
    else is removed and only its text stays; see `markup.py`) and `spoilers` (the whole review);
    only if there is a review. Messages stored before `html` existed only have `text`
  - `ranks`: list of `{source, rank}` for the lists with *Show rank* (diary and review only)

- **`cinema_match`** (from the [Cinema program](actions.md#cinema-program) action): a film on
  a Letterboxd user's watchlist, or a film the user has watched, is playing (again, or in more
  cinemas):
  - `when`: when it was found; `user`: as above
  - `source`: `watchlist` or `watched` (absent in older messages: `watchlist`); `rating`: for
    `watched`, the user's stars (0.5 to 5), if the film was rated
  - `film`: as in `activity` (id, name, release year, poster URL, url, directors, statistics)
  - `cinemas`: one entry per cinema that shows the film, the one with the earliest showtime
    first: `name`, `city`, `url` (the film's page at Kinoheld), `next_show` (the next showtime,
    with the cinema's UTC offset), `show_count` (the film's upcoming showtimes in this cinema;
    absent in older messages), `dates` (the days with showtimes, as dates of the cinema's
    local time, ascending, at most 14) and `new` (this cinema was not part of the previous
    announcement of the film for the user)

### Telegram

A Telegram channel delivers to **one chat**: a private chat with one person, or a group.

- **One bot for the whole application**, configured with `MATE_TELEGRAM_BOT_TOKEN`. Every
  Telegram channel of every Set uses it. Without the token, Telegram channels cannot be
  added and the UI says so.
- A channel stores the chat id (`destination`), the chat type (`private`, `group`, `supergroup`)
  and a title (the group's title, or the person's name) for display.
- The same chat can be a channel of several Sets, but at most once per Set.

#### Pairing (adding a channel)

Telegram bots cannot message a chat before the chat has contacted the bot, and the chat id cannot
be guessed, so a channel is added by **pairing**:

1. The Manager chooses *private chat* or *group*. The app creates a **pairing**: a random,
   single-use code that expires after **15 minutes** (stored hashed, never logged) and is bound to
   the Set.
2. The app shows a link (`https://t.me/<bot>?start=<code>` for a private chat,
   `https://t.me/<bot>?startgroup=<code>` for a group, where Telegram lets the person choose the
   group and adds the bot), the bot's name, and, as a fallback, the command to send manually, with
   step-by-step instructions: `/pair <code>` for a private chat and `/pair@<bot> <code>` for a
   group, where the bot's name makes sure only this bot reacts if the group has other bots.
3. The worker listens to the bot (see [worker.md](worker.md#telegram-bot)). A `/pair <code>`
   message with a valid code identifies the chat. The link's button makes Telegram send
   `/start <code>` instead (that is all a link can do); with a code `/start` pairs like `/pair`.
4. The bot sends a **confirmation message** to that chat ("connected to Set …"). Only if
   that works is the channel created; this proves that messages can be delivered. If it fails
   (for example the bot may not write in the group), the pairing stays open and shows the error.
5. The UI, which polls the pairing, shows the connected chat. The pairing is used up.

The bot's commands:

- **`/pair <code>`** connects the chat as above. A missing, wrong, used or expired code is
  answered with a short explanation.
- **`/start`** (no code) only answers: what the bot is, which Sets this chat is connected to
  (or that it is not connected yet) and that `/pair <code>` connects it. It changes nothing.
- **`/settings`** answers with a link to the settings of each Set this chat is connected to
  ("⚙️ Manage <set name>", see [Link to the set](#link-to-the-set)); if the chat
  is not connected it answers like `/start`. It changes nothing.
- In a group a command without the bot's name reaches every bot there, so the bot only answers
  `/start`, `/settings` and `/pair` without code when it is addressed (`/start@<bot>`); commands addressed to
  another bot are ignored.

All other messages the bot receives are ignored.

#### Test message

Every external channel remembers its **last send attempt**: when it was, whether it worked and,
if not, the error. Deliveries and test messages both count; a failed delivery is recorded even
though its task is retried, and a later success replaces it. The settings show this per channel.

Every external channel has a **test message**: a Manager can have the app send a short message
to the channel at any time, to check that it works. It is sent immediately (not queued), so the
result or the error is shown at once. Test messages are not stored as messages and do not appear
in the feed (so they carry no stored test flag), but they are presented like the messages of an
action's [test run](actions.md#test-run): same *Test* marking (for Telegram the line above the
text) and silent. A channel type's handler provides its test message. Test messages are limited to one
every 5 seconds per channel.

#### Link to the set

The messages that are about the connection itself (not those of the actions) link to the
Set's settings in the web app (`MATE_PUBLIC_URL` + `/sets/<id>/settings`) so that
the chat leads to where it is managed: the **confirmation of pairing** and the **test message** end
with a line "⚙️ Manage <set name>" (German: "⚙️ <set name> verwalten") with the link, and
`/start` links the name of each set the chat is connected to. Messages produced by actions
carry no such link: they would repeat it in every message.

#### Presentation

The Telegram handler converts a message into one or more chat messages (**MarkdownV2**, plus
HTML for reviews). The format is that of the earlier Telegram bot of this project, which was English
only; the texts below are the English ones, German follows the same structure (the exact texts of
both languages are in `messaging/telegram_format.py`). `next_unwatched` names the user and shows
the film like an activity message:

- **Poster**: if the message has a poster, the first chat message is a photo with the text as
  caption (with notification); if sending the photo fails because Telegram cannot load the
  picture, the same text is sent as a text message instead. Without poster it is a text message.
  Follow-up chat messages are sent **silently** (no notification), 1 s apart in a private chat
  and 3 s apart in a group, which respects Telegram's limits.
- **`activity`**: caption
  - first line by kind: `📖 <name> added to <possessive> diary:` (diary), `📝 <name> reviewed:`
    (review), `⌛ <name> added to <possessive> watchlist:` (watchlist), `❤️ <name> liked:` (like),
    `⭐ <name> rated:` followed by the stars (rating); `<possessive>` is the user's Letterboxd
    pronoun, "their" if none;
  - diary and review: a line with the user's stars (`★` per star, `½` for a half), ` ❤️` if
    liked, ` 🔄` if rewatch, ` 📝` if there is a review; then a line with the tags (`#tag …`),
    if any;
  - an empty line, then the film: `[<name>](<url>) \(<year>\)`; the first director (` +N` for
    more); a histogram of the ratings (ten characters of `　▁▂▃▄▅▆▇█`, relative to the highest
    count, in brackets) and the average rating rounded to one decimal; `👁️ <watches> ❤️ <likes>
    🗒️ <reviews>` with numbers abbreviated (`1.2K`, `3.4M`). The statistics lines are left out
    when the statistics are unknown.
  - Then, if there is a review, a **silent HTML message**: `📝 Review:` (with ` 🚨 Spoiler Alert
    🚨` for spoilers, whose text is hidden in a spoiler), followed by the review text **with its formatting** (the safe markup above; code is left out in
    spoilers, which Telegram cannot combine), shortened to
    fit Telegram's limit.
  - Then, if the film has ranks, a **silent message**: `📂 Appears in tracked lists:` with
    `#<rank> <list name>` lines and, for dynamic lists, `🎬 Appears in tracked films:` with
    `#<rank> <order> (Top <limit>)` lines.
- **`next_unwatched`**: the intro names the Letterboxd user, since a Set has several:
  `⏭️ Next for <name> on [<list>](<url>):` (dynamic list: `on [<order>](<url>) \\(Top <limit>\\)`).
  Then the film as in an activity message (same film lines: title with year, first director,
  histogram and average rating, statistics), with `#<rank>` in front of the title, and the film's
  poster. If the user is *done*: `🏁 <name> is done with [<list>](<url>):` and the italic line `No
  more unwatched films found on this list.` (dynamic list: `No more unwatched films found.`),
  without poster. `<order>` is "by " and the order's name in title case, e.g.
  `by Film Popularity This Week`.

- **`cinema_match`**: **two chat messages**. The first is the film like in an activity message,
  with the Letterboxd poster as the photo: the intro `🎟️ A film on <name>'s watchlist is on the
  cinema program:`, for `watched` `🎟️ <name> has watched this film (<stars>) and it is on the cinema
  program again:` (the stars part only if rated; neutral: the first showtime can be far away) followed by the film lines (title with year, first director, histogram
  and average rating, statistics). The second is **silent** and lists the cinemas, one block each:
  `📍 [<cinema>](<kinoheld url>) <city>` (with `🆕` in front if the cinema is new and not all of
  them are), then `▶ <next showtime>` as weekday, day, month and time, with `(today)`,
  `(tomorrow)` or `(in N days)` counted from the message's `when` by the cinema's calendar, then, if the film runs on further days within a week of the first one, ` · also <weekdays>`,
  and last ` (<N> showtimes)`, the film's upcoming showtimes in this cinema.

Both chat messages of `cinema_match` are sent **without link previews** (the Kinoheld links
would otherwise unfold into a large preview).

The code in `messaging/telegram_format.py` is the reference for the exact characters.

### Delivery

Writing the message makes it appear in the app feed. For every **external** channel of the
Set a delivery task is enqueued in the same transaction, see
[worker.md](worker.md#messages-and-channels). Telegram channels are served through the queue
`telegram`. If a chat message fails after the first one of a message was already sent, the rest is
dropped (and logged) instead of retrying the whole message, so that nothing is sent twice.
If Telegram answers with *flood control* ("retry in N seconds"), the handler waits that long (up to
a minute) and sends the same chat message again, at most three times; nothing was sent by the
failed attempt, so nothing is duplicated.
