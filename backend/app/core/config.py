"""Central application configuration.

WHY THIS FILE EXISTS
--------------------
Every setting the application needs (database URL, secret key, upload limit,
log level) lives in ONE place and is read from environment variables instead
of being written inside the code. This means:

  * the same code runs on your laptop, in Docker, and on AWS;
  * secrets never appear in Git history;
  * changing a value does not require editing Python code.

HOW IT WORKS
------------
`pydantic-settings` reads values in this order (later wins):
  1. the defaults declared on the Settings class below;
  2. a `.env` file in the project root (development convenience);
  3. real operating-system environment variables (Docker, CI, AWS).

If a value cannot be converted to the declared type (for example
MAX_UPLOAD_SIZE_MB=abc), the application fails fast at startup with a clear
error instead of misbehaving later.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/core/config.py  ->  parents[0]=core, [1]=app, [2]=backend
BACKEND_DIR: Path = Path(__file__).resolve().parents[2]
# backend/ -> transitionproof/
PROJECT_ROOT: Path = BACKEND_DIR.parent


class Settings(BaseSettings):
    """Every runtime setting, with a safe development default."""

    model_config = SettingsConfigDict(
        # Try the project-root .env first, then an optional backend/.env.
        env_file=(PROJECT_ROOT / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Application ------------------------------------------------
    app_name: str = "TransitionProof"
    app_version: str = "0.1.0"
    environment: str = "development"
    debug: bool = True
    log_level: str = "INFO"

    # --- API --------------------------------------------------------
    api_v1_prefix: str = "/api/v1"
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )

    # --- Database ---------------------------------------------------
    # SQLite by default. PostgreSQL only requires changing this one value, e.g.
    #   postgresql+psycopg://user:password@localhost:5432/transitionproof
    database_url: str = "sqlite:///./transitionproof.db"

    # Development convenience: create missing tables at startup.
    # MUST be false in production, where `alembic upgrade head` owns the schema.
    auto_create_tables: bool = True

    # Log every SQL statement. Useful while learning, unreadable in real use.
    sql_echo: bool = False

    # --- Security ---------------------------------------------------
    # SIGNING key for JWTs. Anyone who knows it can mint a valid token for any
    # user, so it must be random and must come from the environment.
    # Generate one:  python -c "import secrets; print(secrets.token_urlsafe(48))"
    secret_key: str = "dev-only-insecure-key-change-me"
    access_token_expire_minutes: int = 60

    jwt_algorithm: str = "HS256"
    # `iss` and `aud` are checked on every request: a token minted for another
    # service (or by an attacker reusing your key in a different app) is rejected.
    jwt_issuer: str = "transitionproof"
    jwt_audience: str = "transitionproof-api"

    # --- Evidence file storage --------------------------------------
    storage_dir: Path = Path("./storage")
    max_upload_size_mb: int = 10

    # --- Fail fast on unsafe production settings ---------------------
    @model_validator(mode="after")
    def _reject_unsafe_production_secret(self) -> Settings:
        """Refuse to start in production with a development signing key.

        This is the one configuration mistake that silently destroys the whole
        security model: with the placeholder key, anyone who has read this
        repository can forge a token for any role. Failing at startup is far
        better than running "successfully" but insecurely.
        """
        if not self.is_production:
            return self
        if self.secret_key == "dev-only-insecure-key-change-me":
            raise ValueError(
                "SECRET_KEY is still the development placeholder. "
                "Generate one: python -c \"import secrets; print(secrets.token_urlsafe(48))\""
            )
        if len(self.secret_key) < 32:
            raise ValueError("SECRET_KEY must be at least 32 characters in production")
        return self

    # --- Derived helpers --------------------------------------------
    @property
    def uses_placeholder_secret(self) -> bool:
        """True while the development placeholder is in use (fine locally only)."""
        return self.secret_key == "dev-only-insecure-key-change-me"

    @property
    def is_sqlite(self) -> bool:
        """True when the configured database is SQLite."""
        return self.database_url.startswith("sqlite")

    @property
    def is_production(self) -> bool:
        """True when running in a production environment."""
        return self.environment.lower() == "production"

    @property
    def absolute_storage_dir(self) -> Path:
        """Storage path resolved against backend/, so it never depends on CWD."""
        path = self.storage_dir
        return path if path.is_absolute() else (BACKEND_DIR / path).resolve()

    @property
    def upload_limit_bytes(self) -> int:
        """Upload limit in bytes (used by the Phase 6 file validator)."""
        return self.max_upload_size_mb * 1024 * 1024

    def ensure_directories(self) -> None:
        """Create the folders the application writes to, if they are missing.

        Idempotent: calling it many times is safe.
        """
        self.absolute_storage_dir.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return one shared Settings instance (cached).

    `lru_cache` means the .env file is parsed once per process instead of on
    every request. Tests can call `get_settings.cache_clear()` to reload.
    """
    return Settings()


settings = get_settings()
