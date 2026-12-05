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

## Always visible: who is logged in

On every screen after login, a persistent header shows the **app name** and the **logged-in user**
(username). The user element opens a menu with: language, log out. For [admins](admin.md) the header
also holds the entry button to the admin area (see below). On mobile the header is compact but still
shows the username.

## Screens

| Screen | Route | Who | Content |
| --- | --- | --- | --- |
| Login / Register | `/login`, `/register` | anonymous | As today (registration via invite link only) |
| Dashboard | `/` | app user | The Workspaces of the user, each with a preview of its feed; create a Workspace |
| Workspace | `/workspaces/:id` | member | The Workspace's feed (the [app feed](channels.md#app-feed)) |
| Workspace settings | `/workspaces/:id/settings` | member (Viewer: read-only) | Name, members, Letterboxd users, actions |
| Admin area | `/admin` | admin | See [Admin area](#admin-area) |

### Dashboard

- Shows every Workspace the user is a member of as a **card**: name, the user's role, and the latest
  feed messages of that Workspace. A card opens the Workspace.
- Offers creating a new Workspace. An empty state explains what a Workspace is.
- Message content and layout of feed entries depend on the message format, which is an **open
  question** in [channels.md](channels.md); until then feed areas show an empty state.

### Workspace and settings

- The Workspace screen shows the feed. A link/button leads to the settings.
- Settings consist of sections: general (rename, delete: Manager only), members, Letterboxd users
  (with the add assistant, see [letterboxd-users.md](letterboxd-users.md)), and **actions**.
- Viewers see the same sections without any controls that change something.
- Destructive operations (delete Workspace, remove member) ask for confirmation.

### Actions as building blocks

- The actions of a Workspace are shown as **blocks stacked vertically**, one block per action
  instance (see [actions.md](actions.md)).
- A block is **collapsed by default** and shows: action type, a name/summary, enabled/disabled state.
  Expanding a block (accordion; several may be open) reveals all its settings, including enabled
  toggle, Letterboxd user restriction and type-specific configuration.
- Managers can add an action (choose from the predefined types), reorder is not required, remove an
  action. Viewers can expand blocks but not change anything.

### Admin area

- Completely **separate** from the regular app: own route tree under `/admin`, own header/navigation
  with a clearly different marker (so it is obvious one is in the admin area), and a button to go
  back to the app.
- Entered only through an explicit **button in the header**, shown to admins only. It is not part of
  the regular navigation of Workspaces.
- Content: see [admin.md](admin.md).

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
