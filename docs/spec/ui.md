# Web UI

The structure, behaviour and look of the web app (the SPA). Business rules live in the other specs;
this document only says how they are presented.

## Principles

- **Responsive, one feature set**: usable on phone and desktop, and every feature is available on
  both. Layout adapts, functionality does not. Mobile first; no feature may be desktop-only.
- **Dark mode only** for now. No light theme and no theme switch. (Light mode: possible later
  extension, requires a spec change.)
- **Film feeling**: the visual identity should evoke cinema and film enthusiasts (see
  [Visual identity](#visual-identity)).
- **Multi-language**: German (`de`) and English (`en`), see [Languages](#languages).
- **Accessible basics**: keyboard operable, visible focus, sufficient contrast, touch targets of at
  least 44 px, no information conveyed by color alone.
- **In-app controls, not native popups**: confirmation questions, dropdowns/comboboxes and similar
  pop-up controls are built in React (modal `<dialog>` elements and custom components styled like
  the rest of the app), never with the browser's or OS's own pop-ups (`window.confirm`, `alert`,
  `prompt`, native `<select>` dropdowns). They must still be keyboard operable and accessible.
  The only exception is the browser's own prompt when closing or reloading the tab with unsaved
  changes, which cannot be replaced.

## Always visible: who is logged in

On every screen after login, a persistent header shows the **app name** and the **logged-in user**
(username). The user element opens a menu with: language, profile, log out. For [admins](admin.md) the header
also holds the entry button to the admin area (see below). On mobile the header is compact but still
shows the username.

## Screens

| Screen | Route | Who | Content |
| --- | --- | --- | --- |
| Login / Register | `/login`, `/register` | anonymous | Offer the enabled [login methods](auth.md) (password form, OIDC button); registration via invite link only |
| Profile | `/profile` | app user | Manage own login methods: password and OIDC connections, see [auth.md](auth.md#profile) |
| Dashboard | `/` | app user | The Sets of the user, each with a preview of its feed; create a Set |
| Set | `/sets/:id` | member | The Set's feed (the [app feed](channels.md#app-feed)) |
| Set settings | `/sets/:id/settings` | member (Viewer: read-only) | Name, Letterboxd users, actions, channels, members |
| Admin area | `/admin` | admin | See [Admin area](#admin-area) |

### Login redirect

When an anonymous visitor opens a page that needs a login, the app remembers the URL and returns to it
after a successful login (by any method, including the OIDC round trip). Only paths inside the app are
accepted as target. If the user may not see that page, the usual rules of that page apply (e.g. back to
the Dashboard).

### Dashboard

- Shows every Set the user is a member of as a **card**: name, the user's role, and the latest
  feed messages of that Set. A card opens the Set.
- Offers creating a new Set. An empty state explains what a Set is.
- Feed entries are rendered per [message type](channels.md#message-types); without messages the
  feed shows an empty state. The Dashboard card shows the latest 3 messages.

### Set and settings

- The Set screen shows the feed, newest first, 30 entries at a time with a "load more"
  button. A link/button leads to the settings.
- **`next_unwatched` frame**: a line naming the Letterboxd user (avatar, display name) and the
  list (linked; for a dynamic list the order and limit, e.g. "Most popular, all time · top 100"),
  then the **standard film block**, the same as in the `activity` frame: the poster, "`#<rank>`
  <film> (<year>)" linking to the film, the first director, and the film's statistics (average
  with histogram, watches, likes, reviews) where known. For a user who is *done* there is no film
  block; the frame says the user has seen every film of the list. Messages stored before
  directors and statistics were part of the message show the block without them. Texts come
  from the language catalogs; the message itself holds no text.
- **`cinema_match` frame**: a line naming the Letterboxd user and saying that the film is now
  playing (for `watched`: that the user has watched it, with their rating, and it is back), then the standard film block with statistics, then the cinemas: each with its name
  (linked to Kinoheld) and city, a "new" tag where applicable, the next showtime (day and time,
  with "today", "tomorrow" or "in N days"), the number of showtimes and the weekdays it runs on.
- **`activity` frame**: a label for the kind (diary, review, watchlist, like, rating), the poster,
  the sentence ("<user> added to <their> diary"; the possessive comes from the user's Letterboxd
  pronoun, in German derived from its subject he/she, "their" otherwise),
  the film (linked, with year and the first director), the user's details of the log (stars, like,
  rewatch, tags), the film's statistics (average, watches, likes, reviews), the ranks in
  tracked lists ("#3 in <list>") and the user. A review is shown below with its formatting (bold,
  italic, links, ...), folded away behind a button if it has spoilers, so it stays hidden until
  clicked.
- Settings consist of sections, in this order: general (rename), Letterboxd users (with the add
  assistant, see [letterboxd-users.md](letterboxd-users.md)), **actions**, **channels**, members, and last the
  danger zone (Manager only: remove all [test messages](actions.md#test-run) of the Set, which
  does not touch other messages; delete Set).
- Viewers see the same sections without any controls that change something.
- Destructive operations (delete Set, remove member) ask for confirmation.

### Editing and unsaved changes

Settings are edited as a **draft** and saved together, instead of every field having its own
save button.

- Editable fields (Set name, member roles, and everything inside an action block: enabled,
  compare with, activity types, ...) change only the draft. The page is then **dirty**.
- While dirty, a bar sticks to the bottom of the screen with two buttons: **Save changes**
  (persists all drafts of the page) and **Reset changes** (throws them all away).
- If saving partly fails, what was saved is clean again, the rest stays dirty, and the bar shows
  the error.
- **Leaving with unsaved changes asks first**: closing or reloading the tab uses the browser's own
  prompt, and navigating inside the app (links, back button, logging out) asks for confirmation.
- **Adding** an action or a Letterboxd user, and **removing** a Letterboxd user, are part of the
  draft too: a new action appears as a block with the settings a new action starts with, a new
  Letterboxd user is marked *New*, a removed one is struck through with an *Undo* button. Nothing
  is created, deleted or run until the page is saved; *Reset changes* discards them. On saving,
  actions and channels are saved before Letterboxd users are removed (which also changes their
  selections). A new action or user can only be used in selections after it was saved.
- A **channel** has to exist on the server to be paired, so connecting one stays immediate, but it
  starts **disabled**; the block shows it as enabled in the draft, and it only receives messages
  once the page is saved.
- **Members** are part of the draft too: adding a member (by username), changing a role and removing
  a member. Rules are checked on the draft: while the Set would be left **without a Manager**, the
  bar lists the problem and **Save changes is disabled** (Reset stays available). A username that
  does not exist is only found out when saving; that member then stays in the draft with the error.
  Saving adds and promotes first and demotes and removes later, with the user's own changes last
  (afterwards they may lose access).
- **Deleting an action and removing a channel** are draft too: the block is marked *Removed* with an
  *Undo* button and is deleted when the page is saved.
- Only operations that are not settings stay **immediate**: sending a test message, and deleting
  the whole Set (which asks for confirmation).

### Actions as building blocks

- The actions of a Set are shown as **blocks stacked vertically**, one block per action
  instance (see [actions.md](actions.md)).
- A block is **collapsed by default** and shows: action type, its derived **title** (see
  [actions.md](actions.md)), a short summary and a state tag (Disabled, or OK / Failed from the action's [last run](actions.md#status); "Enabled" while it has not run). The expanded block shows the time and error of the last run. Expanding a block
  (accordion; several may be open) reveals all its settings, including enabled toggle, Letterboxd
  user restriction and type-specific configuration.
- Blocks are ordered by type (Activity, Track list, Track dynamic list, Cinema program), within a
  type by title; equal titles keep the order of creation.
- Managers add an action by choosing a predefined type. For types with an identifying setting the
  next step is the selector; the action is created by picking. Other types are added
  to the draft immediately (and created when the page is saved). Reorder is not required. Managers can remove an action and, for a saved action without unsaved changes, start a
[test run](actions.md#test-run) with the *Test* button of its block (the block then says that the
run was queued, or why it was refused, e.g. because a run is already queued or running). Messages
of test runs carry a *Test* tag in the feed. Viewers can expand blocks
  but not change anything.
- **Basic controls**, the same in every block, in one row (wrapping on narrow screens): the
  **enabled** switch and the **Users** control, a dropdown with "All" (default) and
  "Selected". With "Selected" a Manager ticks users from the Set's Letterboxd
  users below the row. A Manager cannot untick the last one (to go back to all, switch the
  dropdown); a selection that became empty by removing users stays empty until changed. A
  restricted block shows the selected users in its header as overlapping profile pictures (at
  most 3, then a "+N" circle).
- **Dropdowns** use the browser's customizable select (`appearance: base-select`) styled with the
  app's colours, not the system's look; browsers without support fall back to the system select.
- **Cinema selector** (type `cinema_program`, see [actions.md](actions.md)): a modal with a single
  search field and a "use my location" button. Results are two groups (name matches, then nearby);
  one tap adds one action for that cinema to the draft (created when the page is saved), and the
  modal stays open so several can be added.
  The block shows its cinema (picture, name, address) read-only.
- **List selector** (type `track_list`): the modal has one field: a pasted `boxd.it` link is
  resolved on submit, other text is searched as you type; a pick is confirmed, then the action is
  added to the draft. The block shows its list (name, owner, number of films) read-only.
- **Activity types** (type `activity`): checkbox section, one checkbox per option; any
  option, also the last one, can be unchecked.
- **Dynamic list settings** (type `track_dynamic_list`): a select for the order and a number
  field for the limit.
- **Track next unwatched film** and **Show rank** (types `track_list`, `track_dynamic_list`):
  two checkboxes in the block.
- **Compare with** (type `cinema_program`): a checkbox section in the block, one checkbox per
  option; any option, also the last one, can be unchecked. While `watched` is checked, a
  **minimum rating** select follows (no minimum, or 0.5 to 5 stars).

### Channels

- Below the actions, a section lists the Set's **external channels** (the feed is not
  listed) as **expandable blocks like the actions** (collapsed by default, accordion, same look):
  the header shows the type, the title (chat name), the chat type and a state tag ("Disabled", or OK, failed, none yet from the channel's
  [last send attempt](channels.md#test-message)) and, if restricted, the selected users as
  overlapping pictures like action blocks; the expanded block
  starts with the same **basic controls as an action block** (enabled switch, Users dropdown with
  the list of users below) and the **Language** dropdown for the messages (German, English; see
  [channels.md](channels.md#language)), edited as a draft and saved with the bar like actions;
  then shows when
  the last message was sent and its result (with the error) and holds,
  for Managers, the **test message** button (its result is shown in the block) and the remove
  button. Managers add channels with the assistant. Testing is immediate, removing is part of the draft; enabled, language and users are part of the draft, and a channel that was
  just connected starts disabled until the draft is saved.
- **Add assistant** (a modal): step 1, choose the channel type (Telegram so far); step 2, for
  Telegram choose *private chat* or *group*. Step 3 shows the numbered instructions for the
  choice, the link to open (button), the bot's name and the fallback command (`/pair …`) with a copy button, and a status
  "waiting for the message from Telegram…" with the remaining time. When the chat is connected
  the modal shows its name and that a confirmation message was sent, and offers *Done*. If the
  bot could not write to the chat, the error is shown and the assistant keeps waiting; if the code
  expired it offers to start again. Without a configured bot the section says that Telegram is not
  set up and offers nothing to add.

### Admin area

- Completely **separate** from the regular app: own route tree under `/admin`, own header/navigation
  with a clearly different marker (so it is obvious one is in the admin area), and a button to go
  back to the app.
- Entered only through an explicit **button in the header**, shown to admins only. It is not part of
  the regular navigation of Sets.
- Content: see [admin.md](admin.md).
- **Navigation is a menu, not part of the header** (the header is too narrow for it): a sidebar on
  wide screens (from 860 px), on narrow screens a button showing the current section that unfolds
  the same list. The active entry is highlighted. Entries, in this order: **Tasks** (group "Tasks": the task queue; `/admin/tasks`), **Users** (group "Users": user list and invite creation; `/admin/users`), then the **cache kinds** (grouped under
  "Cache"; routes `/admin/cache/<kind>`). Every entry sits under a group heading. `/admin` redirects to Tasks.
  New admin sections are added as menu entries.
- Choosing between the entries of a page (cache kinds, ...) is done by the menu, never by
  button-style tabs inside the page.

## Languages

- Supported: `de`, `en`.
- **Detection**: on first visit the language is taken from the browser's preferred languages
  (`navigator.languages`, first supported match, any `de-*` counts as `de`); fallback `en`.
- **Override**: the user can switch language in the user menu; the choice is stored in the browser
  (local storage) and wins over detection. It is not stored on the server.
- **No hard-coded text**: all UI text comes from per-language message catalogs. A missing key falls
  back to `en`. Both catalogs must contain the same keys.
- Dates, times and numbers are formatted for the active language.
- The `<html lang>` attribute reflects the active language.
- **Open question**: API error messages (`detail`) are currently English. They need to become
  language independent (error codes translated by the SPA) before the UI can be fully German.

## Visual identity

Chosen direction: **Projection** (film strip, projection booth). Dark only, same components on mobile
and desktop.

- **Palette**: near-black ground `#0a0a0b`, raised surfaces `#151517` / `#202024`, borders `#303036`,
  text cream `#f1e9d8`, muted text `#a8a090`. Accent is **burgundy** `#9b1b30` for filled buttons and
  avatars; `#e0384f` / `#ff8c9b` for accent text and outlines on dark (these pass contrast, the
  burgundy itself is for fills with white text only). The header has a 3 px burgundy bottom edge.
- **Type**: headings in **Bebas Neue** (uppercase look, generous letter-spacing), body and UI in
  **DM Sans**. Body text at least 15 px; inputs 16 px (no zoom on iOS).
- **Motifs**:
  - **Film strip**: feed entries are *frames* on a strip with sprocket holes along the top and bottom
    edge; each frame shows its kind label, text, time and a frame number (`№ 07`). On narrow screens
    the frames stack in one column.
  - **Clapperboard stripe**: action blocks carry a thin diagonal black/cream stripe on top.
  - Corners are tight (3 to 6 px), not pill-shaped, except the user chip.
- **Components**: primary button burgundy with white text; secondary button outlined; destructive
  actions are visually distinct and confirmed; toggle on = `#e0384f`; role shown as an uppercase tag.
- **Motion**: minimal (accordion chevron, hover/focus transitions). Respect
  `prefers-reduced-motion`.
- Reference mockups: the "Projection" boards of the design canvas "letterboxd-mate UI design options".
