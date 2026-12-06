# Set

A **Set** is the central entity of the application. It groups configuration that determines what
the application does on behalf of that Set:

- members (app users who may see/manage it)
- [Letterboxd users](letterboxd-users.md)
- [channels](channels.md)
- [actions](actions.md)

A Set is self-contained: it owns its Letterboxd users, channels and actions. Nothing is shared
between Sets.

## Ownership and membership

- Any app user can create a Set. The creator becomes its first Manager.
- A Set has one or more members. A member is an app user with a role in that Set.
- An app user can be a member of any number of Sets.
- A Set must always have at least one Manager. The last Manager cannot be removed or demoted, and
  a Set cannot be left without one.

### Roles

| Role | Permissions |
| --- | --- |
| **Manager** | Everything a Viewer can do, plus: edit the Set (name, etc.), add/remove/change members and their roles, manage Letterboxd users, channels and actions, delete the Set |
| **Viewer** | Read-only: see the Set, its configuration, and its feed. No changes |

Only the roles above exist for now. Authorization is always checked per Set and role; being an
app user grants no access to a Set by itself.

## Independence from app users

Members of a Set (app users) and the Letterboxd users of a Set are unrelated. An app user is not
tied to any Letterboxd account, and removing a member has no effect on the Letterboxd users, channels
or actions of the Set.

## Lifecycle

- Deleting a Set deletes everything it owns (Letterboxd user links, channels, actions, stored
  messages).
- Deleting an app user removes their memberships. If that would leave a Set without a Manager, the
  deletion must be refused until another Manager is assigned or the Set is deleted.
