"""Static settings, read from MATE_* environment variables (and a local .env file)."""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr, field_validator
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

    # Apply pending DB migrations on startup, so code and schema always match.
    auto_migrate: bool = True

    # Background worker (docs/spec/worker.md).
    task_timeout_seconds: int = 300
    task_retention_days: int = 30
    message_retention_days: int = 90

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

    @field_validator("telegram_bot_name")
    @classmethod
    def _blank_is_default(cls, v: str | None) -> str:
        # `MATE_TELEGRAM_BOT_NAME=` in an .env file means: keep the default.
        return (v or "").strip() or "Letterboxd Mate"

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
