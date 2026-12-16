import secrets
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Local development key file (gitignored). Used only when SECRET_KEY is not set
# outside production, so sessions survive restarts without a key in the code.
_DEV_SECRET_FILE = Path(__file__).resolve().parents[2] / ".secret_key"


def _dev_secret_key() -> str:
    try:
        key = _DEV_SECRET_FILE.read_text(encoding="utf-8").strip()
        if len(key) >= 32:
            return key
    except OSError:
        pass
    key = secrets.token_urlsafe(48)
    try:
        _DEV_SECRET_FILE.write_text(key, encoding="utf-8")
    except OSError:
        pass  # Read-only filesystem: the key lasts for this process only.
    return key


class Settings(BaseSettings):
    PROJECT_NAME: str = "Ayurgreen Spices & Herbals - Inventory System"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"

    # "development" or "production". Production refuses unsafe defaults.
    ENVIRONMENT: str = "development"

    # Defaults to SQLite async for test/standalone, supports PostgreSQL via env
    DATABASE_URL: str = "sqlite+aiosqlite:///./ayurgreen_inventory.db"

    # JWT & Security. SECRET_KEY must come from the environment in production.
    SECRET_KEY: str = ""
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 12  # 12 hours

    # Comma-separated list of browser origins allowed to call the API with cookies.
    CORS_ORIGINS: str = "http://127.0.0.1:8001,http://localhost:8001"
    # Send login cookies only over HTTPS. Defaults to on in production.
    COOKIE_SECURE: bool | None = None
    # Show the interactive API docs (/docs, /redoc). Defaults to off in production.
    ENABLE_API_DOCS: bool | None = None

    # Failed logins allowed per username/IP inside the window before blocking.
    LOGIN_MAX_FAILURES: int = 5
    LOGIN_LOCKOUT_SECONDS: int = 15 * 60

    TIMEZONE: str = "Asia/Kolkata"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.strip().lower() == "production"

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def cookie_secure(self) -> bool:
        return self.is_production if self.COOKIE_SECURE is None else self.COOKIE_SECURE

    @property
    def api_docs_enabled(self) -> bool:
        return (not self.is_production) if self.ENABLE_API_DOCS is None else self.ENABLE_API_DOCS

    @model_validator(mode="after")
    def _check_secret_key(self):
        if not self.SECRET_KEY:
            if self.is_production:
                raise ValueError("SECRET_KEY must be set in the environment when ENVIRONMENT=production.")
            self.SECRET_KEY = _dev_secret_key()
        elif len(self.SECRET_KEY) < 32:
            raise ValueError("SECRET_KEY must be at least 32 characters long.")
        if self.is_production and "*" in self.cors_origins:
            raise ValueError("CORS_ORIGINS cannot be '*' in production.")
        return self


settings = Settings()
