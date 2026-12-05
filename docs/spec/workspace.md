# Workspace

A **Workspace** is the central entity of the application. It groups configuration that determines what
the application does on behalf of that Workspace:

- members (app users who may see/manage it)
- [Letterboxd users](letterboxd-users.md)
- [channels](channels.md)
- [actions](actions.md)

A Workspace is self-contained: it owns its Letterboxd users, channels and actions. Nothing is shared
between Workspaces.

## Ownership and membership

- Any app user can create a Workspace. The creator becomes its first Manager.
- A Workspace has one or more members. A member is an app user with a role in that Workspace.
- An app user can be a member of any number of Workspaces.
- A Workspace must always have at least one Manager. The last Manager cannot be removed or demoted, and
  a Workspace cannot be left without one.

### Roles

| Role | Permissions |
| --- | --- |
| **Manager** | Everything a Viewer can do, plus: edit the Workspace (name, etc.), add/remove/change members and their roles, manage Letterboxd users, channels and actions, delete the Workspace |
| **Viewer** | Read-only: see the Workspace, its configuration, and its feed. No changes |

Only the roles above exist for now. Authorization is always checked per Workspace and role; being an
app user grants no access to a Workspace by itself.

## Independence from app users

Members of a Workspace (app users) and the Letterboxd users of a Workspace are unrelated. An app user is not
tied to any Letterboxd account, and removing a member has no effect on the Letterboxd users, channels
or actions of the Workspace.

## Lifecycle

- Deleting a Workspace deletes everything it owns (Letterboxd user links, channels, actions, stored
  messages).
- Deleting an app user removes their memberships. If that would leave a Workspace without a Manager, the
  deletion must be refused until another Manager is assigned or the Workspace is deleted.
