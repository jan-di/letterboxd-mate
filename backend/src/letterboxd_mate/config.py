"""Static settings, read from MATE_* environment variables (and a local .env file)."""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MATE_", env_file=".env", extra="ignore")

    database_url: str
    # Externally visible base URL; used for invite links and the cookie Secure flag.
    public_url: str = "http://localhost:5173"

    session_ttl_days: int = 30
    # Addresses of reverse proxies whose X-Forwarded-For is trusted (uvicorn syntax; "*" = all).
    # Needed for per-IP login throttling behind a proxy; only trust proxies you control.
    forwarded_allow_ips: str = "127.0.0.1"
    invite_ttl_hours: int = 72

    # Login methods (docs/spec/auth.md): enabled independently, both off by default. The app
    # refuses to start unless at least one is enabled.
    password_login: bool = False
    oidc_enabled: bool = False
    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: SecretStr | None = None
    oidc_name: str = "OIDC"  # label of the login button
    oidc_scopes: str = "openid profile email"
    # Open registration: an unknown identity logging in creates an account (no invite needed).
    oidc_registration: bool = False
    # Admin mapping: users whose ID token has `oidc_admin_value` in the claim `oidc_admin_claim`
    # (a string or a list, e.g. groups/roles/entitlements) are admins. Unset: no mapping.
    oidc_admin_claim: str | None = None
    oidc_admin_value: str | None = None

    # Apply pending DB migrations on startup, so code and schema always match.
    auto_migrate: bool = True

    # Background worker (docs/spec/worker.md).
    task_timeout_seconds: int = 300
    task_retention_days: int = 30
    message_retention_days: int = 90

    # Cinema program: how long a film may be missing from a cinema's program before it counts as
    # gone (docs/spec/actions.md#cinema-program-execution). 0 turns the grace period off.
    cinema_removal_grace_hours: int = 24

    # Bearer token for GET /metrics (Prometheus). Unset: the endpoint does not exist.
    metrics_token: SecretStr | None = None

    # Directory with the built frontend. If set and present, the API serves it too.
    static_dir: Path | None = None

    # Integrations (used in later steps).
    telegram_bot_token: SecretStr | None = None
    # The bot's display name, set on Telegram every time the worker starts.
    telegram_bot_name: str = "Letterboxd Mate"
    letterboxd_client_id: str | None = None
    letterboxd_client_secret: SecretStr | None = None

    # Kinoheld needs no credentials (docs/spec/kinoheld-api.md); only the endpoint is configurable.
    kinoheld_url: str = "https://next-live.kinoheld.de/graphql"

    @field_validator("database_url")
    @classmethod
    def _use_asyncpg(cls, v: str) -> str:
        # Accept plain postgres:// / postgresql:// URLs as handed out by most platforms.
        for prefix in ("postgresql://", "postgres://"):
            if v.startswith(prefix):
                return "postgresql+asyncpg://" + v.removeprefix(prefix)
        return v

    @field_validator("metrics_token")
    @classmethod
    def _blank_is_no_token(cls, v: SecretStr | None) -> SecretStr | None:
        # `MATE_METRICS_TOKEN=` in an .env file means: metrics disabled.
        return v if v is not None and v.get_secret_value().strip() else None

    @field_validator("telegram_bot_name")
    @classmethod
    def _blank_is_default(cls, v: str | None) -> str:
        # `MATE_TELEGRAM_BOT_NAME=` in an .env file means: keep the default.
        return (v or "").strip() or "Letterboxd Mate"

    @field_validator("oidc_name", "oidc_scopes")
    @classmethod
    def _blank_is_default_oidc(cls, v: str, info) -> str:
        # `MATE_OIDC_NAME=` in an .env file means: keep the default.
        return (v or "").strip() or cls.model_fields[info.field_name].default

    @field_validator("oidc_admin_claim", "oidc_admin_value")
    @classmethod
    def _blank_is_unset(cls, v: str | None) -> str | None:
        return (v or "").strip() or None

    @model_validator(mode="after")
    def _check_login_methods(self) -> Settings:
        if not (self.password_login or self.oidc_enabled):
            raise ValueError(
                "Enable at least one login method (MATE_PASSWORD_LOGIN, MATE_OIDC_ENABLED)"
            )
        if bool(self.oidc_admin_claim) != bool(self.oidc_admin_value):
            raise ValueError("MATE_OIDC_ADMIN_CLAIM and MATE_OIDC_ADMIN_VALUE must be set together")
        if self.oidc_enabled and not (
            self.oidc_issuer and self.oidc_client_id and self.oidc_client_secret
        ):
            raise ValueError(
                "MATE_OIDC_ENABLED requires MATE_OIDC_ISSUER, MATE_OIDC_CLIENT_ID "
                "and MATE_OIDC_CLIENT_SECRET"
            )
        return self

    @property
    def oidc_redirect_uri(self) -> str:
        return self.public_url.rstrip("/") + "/api/auth/oidc/callback"

    @property
    def cookie_secure(self) -> bool:
        return self.public_url.startswith("https://")

    @property
    def session_cookie_name(self) -> str:
        # The __Host- prefix makes browsers refuse cookies set by subdomains or over plain HTTP.
        # It requires Secure, so it is only used over HTTPS.
        return "__Host-mate_session" if self.cookie_secure else "mate_session"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from the environment
