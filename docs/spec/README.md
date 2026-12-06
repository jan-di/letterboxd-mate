# Specification

These documents are **binding**. Implementation must follow them. If the implementation needs to
deviate, change the spec first (in the same change), never silently diverge.

Specs are written ahead of the implementation and are built up incrementally. A spec may therefore
describe things that do not exist in the code yet. Parts marked **Placeholder** are intentionally
undefined; their semantics will be added before implementation. Parts marked **Open question** must
be resolved in the spec before they are implemented.

## Index

| Document | Content |
| --- | --- |
| [auth.md](auth.md) | Login methods (password, OIDC), connections, profile |
| [set.md](set.md) | The central concept: a Set, its ownership and roles |
| [letterboxd-users.md](letterboxd-users.md) | Letterboxd users tracked by a Set |
| [channels.md](channels.md) | How a Set communicates (outbound) |
| [actions.md](actions.md) | Actions: what a Set does, and the predefined action types |
| [worker.md](worker.md) | The background worker, the task queue and the scheduler |
| [integrations.md](integrations.md) | Rules for external services and our own API clients |
| [caching.md](caching.md) | How external data is cached in the database |
| [ui.md](ui.md) | The web UI: screens, responsiveness, languages, visual identity |
| [admin.md](admin.md) | The admin area: read-only cache and task browser |
| [letterboxd-api.md](letterboxd-api.md) | The Letterboxd API client |
| [kinoheld-api.md](kinoheld-api.md) | The Kinoheld GraphQL API client |

## Terminology

- **App user**: a person with a login to this web app. Invite-only. Manages Sets.
- **Set**: a named bundle of configuration that does things: it has members, Letterboxd users,
  channels and actions. All business logic runs inside a Set.
- **Member**: an app user bound to a Set with a role (Manager or Viewer).
- **Letterboxd user**: a Letterboxd account observed by a Set. Unrelated to app users.
- **Channel**: an outbound destination for messages of a Set.
- **Action**: an instance of a predefined action type, configured within a Set.

## Key principle

App users only **set up and manage** Sets. The actual business logic and all Letterboxd data
handling happen in the Sets. App users and Letterboxd users are entirely independent concepts and
are never linked.
