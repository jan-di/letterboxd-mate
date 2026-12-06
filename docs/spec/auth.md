# Authentication

How app users prove who they are. Authorization (what a user may do) is per Set and role, see
[set.md](set.md), and for admins [admin.md](admin.md).

## Principles

- Registration is **invite-only**: an account is only created by redeeming an
  [invite](#invites) (or by the operator via the CLI). A login method never creates an account on its
  own. The one exception is the operator opt-in **open OIDC registration**
  (`MATE_OIDC_REGISTRATION`, off by default, see [Open registration](#open-registration)).
- There are two **login methods**: **password** (username + password) and **OIDC** (single sign-on
  with an external OpenID Connect provider).
- Each method is **enabled or disabled independently** by the operator via configuration. At least one
  must be enabled.
- One app user can have **any combination** of methods: a password, one or more OIDC connections, or
  both. All of them log in to the same account.
- Logging in never links accounts implicitly: an OIDC identity is bound to an app user only through an
  invite or open registration (new account) or by the logged-in user themselves on the [profile](#profile) page. In
  particular, e-mail addresses are never used to match an identity to an account.

## Configuration

Via `MATE_*` environment variables (see `backend/.env.example`):

| Setting | Meaning |
| --- | --- |
| `MATE_PASSWORD_LOGIN` | `true` / `false` (default): password login and password registration |
| `MATE_OIDC_ENABLED` | `true` / `false` (default): OIDC login, registration and connections |
| `MATE_OIDC_ISSUER` | Issuer URL of the provider (its `/.well-known/openid-configuration` is used) |
| `MATE_OIDC_CLIENT_ID`, `MATE_OIDC_CLIENT_SECRET` | The client registered at the provider |
| `MATE_OIDC_NAME` | Label of the login button (default `OIDC`) |
| `MATE_OIDC_SCOPES` | Scopes to request (default `openid profile email`) |
| `MATE_OIDC_REGISTRATION` | `true` / `false` (default): [open registration](#open-registration) |
| `MATE_OIDC_ADMIN_CLAIM`, `MATE_OIDC_ADMIN_VALUE` | [Admin mapping](#admin-mapping); both or neither |

The redirect URI to register at the provider is `<MATE_PUBLIC_URL>/api/auth/oidc/callback`.
Both methods are **disabled by default**. The app refuses to start unless at least one is enabled, or if OIDC is enabled without issuer, client id
and client secret.

Disabling a method only stops it from being *used*; stored passwords and connections are kept and work
again when it is re-enabled.

## Identities

An **OIDC identity** is the pair (issuer, `sub` claim) as given by the provider; it belongs to exactly
one app user, and an app user may have several. Only the issuer and `sub` are used for matching, the
other claims are used once, to suggest a username for a new account.

An app user **always keeps at least one usable login method**: a connection can only be removed, and
a password only be changed, in ways that leave a method that is currently enabled.
Users without a password (created through OIDC) have no password until they set one on the profile page
(only possible while password login is enabled).

## Flows

OIDC uses the authorization code flow with PKCE, `state` and `nonce`; the ID token's signature,
issuer, audience, expiry and nonce are verified. The flow belongs to the browser that started it
(bound by a short-lived cookie) and expires after 10 minutes. Every flow ends with a redirect back to
the SPA, to the page the user originally wanted (see [ui.md](ui.md)).

| Purpose | Started from | On success |
| --- | --- | --- |
| **login** | Login screen | Known identity: logs in. Unknown identity: with [open registration](#open-registration) a new user is created and logged in, otherwise the error "no account is connected", with a hint to use an invite or to connect it on the profile page. |
| **register** | Register screen (valid invite) | Creates the app user (without a password), binds the identity, redeems the invite, logs in. Username: the provider's `preferred_username` (else the local part of `email`, else `user`), normalized to the username rules, with a number appended if taken. |
| **connect** | Profile page (logged in) | Binds the identity to the current user. Error if it belongs to another user. |

Inactive users cannot log in by any method.

## Invites

Redeeming an invite creates an app user either with a chosen username and password (password login
enabled) or through OIDC (enabled). The Register screen offers whichever methods are enabled.

An invite creates a **normal user by default**. An invite can be created as an **admin invite**
(`mate invite create --admin`, or the option in the [admin area](admin.md#users-and-invites)); the user
who redeems it becomes an admin. This holds for both registration methods.

## Open registration

With `MATE_OIDC_REGISTRATION=true`, an OIDC login with an unknown identity creates a new app user (without
a password; username derived as for the *register* flow) and logs in, no invite needed. It is **off by
default**; then unknown identities are refused. The new user is a normal user unless the
[admin mapping](#admin-mapping) says otherwise. Anyone the provider lets in can register, so only enable
it if the provider itself restricts who may sign in to this client. Password registration still needs an invite.

## Admin mapping

With `MATE_OIDC_ADMIN_CLAIM` (name of an ID token claim, e.g. `groups`, `roles`, `entitlements`) and
`MATE_OIDC_ADMIN_VALUE` set, the provider decides who is an admin: the claim may be a string or a list,
and the user is an admin if it equals / contains the value.

- On every OIDC **login**, the admin flag is set to the result: granted when the value is present,
  **revoked** when it is not. Admin rights given by other means (CLI, invite) are overridden for users
  who log in through OIDC, so use either the mapping or those, not both.
- On OIDC **registration** (invite or open) the mapping can only grant: an admin invite stays an admin.
- Password logins do not change the flag. Without the two settings nothing is mapped.
- The claim must be present in the ID token: request the matching scope (e.g. add `groups` to
  `MATE_OIDC_SCOPES`) and, if needed, configure the provider to include it.

## Profile

The profile page (`/profile`, see [ui.md](ui.md)) lets a user manage their own login methods:

- **Password**: set (if none yet) or change it, if password login is enabled. Changing it requires the
  current password (when there is one) and signs out all *other* sessions.
- **Connections**: the OIDC identities of the user (provider name, when it was connected), with a
  button to connect another one and to remove each one.

## Throttling

Password login is throttled as before. Starting an OIDC flow is throttled per IP. Invalid invites are
counted as before, for both methods.
