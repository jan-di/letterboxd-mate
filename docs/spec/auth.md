# Authentication

How app users prove who they are. Authorization (what a user may do) is per Workspace and role, see
[workspace.md](workspace.md), and for admins [admin.md](admin.md).

## Principles

- Registration stays **invite-only**: an account is only created by redeeming an
  [invite](#invites) (or by the operator via the CLI). A login method never creates an account on its
  own.
- There are two **login methods**: **password** (username + password) and **OIDC** (single sign-on
  with an external OpenID Connect provider).
- Each method is **enabled or disabled independently** by the operator via configuration. At least one
  must be enabled.
- One app user can have **any combination** of methods: a password, one or more OIDC connections, or
  both. All of them log in to the same account.
- Logging in never links accounts implicitly: an OIDC identity is bound to an app user only through an
  invite (new account) or by the logged-in user themselves on the [profile](#profile) page. In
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
| **login** | Login screen | Known identity: logs in. Unknown identity: error "no account is connected", with a hint to use an invite or to connect it on the profile page. |
| **register** | Register screen (valid invite) | Creates the app user (without a password), binds the identity, redeems the invite, logs in. Username: the provider's `preferred_username` (else the local part of `email`, else `user`), normalized to the username rules, with a number appended if taken. |
| **connect** | Profile page (logged in) | Binds the identity to the current user. Error if it belongs to another user. |

Inactive users cannot log in by any method.

## Invites

Redeeming an invite creates an app user either with a chosen username and password (password login
enabled) or through OIDC (enabled). The Register screen offers whichever methods are enabled.

## Profile

The profile page (`/profile`, see [ui.md](ui.md)) lets a user manage their own login methods:

- **Password**: set (if none yet) or change it, if password login is enabled. Changing it requires the
  current password (when there is one) and signs out all *other* sessions.
- **Connections**: the OIDC identities of the user (provider name, when it was connected), with a
  button to connect another one and to remove each one.

## Throttling

Password login is throttled as before. Starting an OIDC flow is throttled per IP. Invalid invites are
counted as before, for both methods.
