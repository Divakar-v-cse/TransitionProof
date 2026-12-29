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

    # --- Logging ----------------------------------------------------
    # DEBUG / INFO / WARNING / ERROR / CRITICAL. Unknown values fall back to INFO.
    log_level: str = "INFO"
    # "text" for a terminal, "json" for CloudWatch / any log shipper.
    log_format: str = "text"
    # Where rotating log files live. Relative paths resolve against backend/.
    log_dir: Path = Path("./logs")
    # False = console only (useful in containers that ship stdout).
    log_to_file: bool = True
    # Size-based rotation: 5 MB per file, 5 old files kept -> ~30 MB ceiling.
    log_max_bytes: int = 5 * 1024 * 1024
    log_backup_count: int = 5
    # Age-based retention: log files older than this are deleted at startup.
    # 0 disables the age limit (the size ceiling still applies).
    log_retention_days: int = 14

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
    # "local" = files under STORAGE_DIR (the default, and the only backend the
    # project has ever shipped with). "s3" = any S3-compatible object store:
    # AWS S3, MinIO, LocalStack. Switching backends copies NOTHING: a row whose
    # bytes are on disk stays downloadable from disk only while the backend is
    # "local" - migrating existing evidence is a deliberate, separate operation.
    storage_backend: str = "local"
    storage_dir: Path = Path("./storage")
    max_upload_size_mb: int = 10

    # --- S3-compatible object storage (read only when STORAGE_BACKEND=s3) ----
    # No credentials live here. boto3 resolves AWS_ACCESS_KEY_ID /
    # AWS_SECRET_ACCESS_KEY, an ~/.aws profile, or an instance/task role from its
    # own standard chain - so no key ever appears in this repository, in a log line
    # or in the OpenAPI document.
    s3_bucket: str = ""
    # Key prefix. Every object key becomes <prefix>/<project_id>/<uuid><ext>.
    s3_prefix: str = "evidence"
    s3_region: str = "ap-south-1"
    # Set for MinIO / LocalStack (e.g. http://localhost:4566). Empty = real AWS.
    s3_endpoint_url: str | None = None
    # "auto" (virtual-hosted for AWS) or "path" (what MinIO usually needs).
    s3_addressing_style: str = "auto"
    # Optional SSE-KMS key. Empty = the bucket's own default encryption applies.
    s3_kms_key_id: str | None = None

    # --- Local AI assistant (optional, zero-cost) ---------------------
    # The AI layer is advisory only. It talks to a local Ollama server when one is
    # reachable and falls back to a deterministic rules engine otherwise, so the
    # application stays fully functional without a model or any paid AI API.
    #   AI_PROVIDER=auto    prefer Ollama, fall back to rules when unreachable
    #   AI_PROVIDER=ollama  same, but the response says why the fallback happened
    #   AI_PROVIDER=rules   never contact a model (fastest, fully deterministic)
    ai_enabled: bool = True
    ai_provider: str = "auto"
    # Ollama's default local address. Nothing leaves the machine.
    ai_ollama_url: str = "http://127.0.0.1:11434"
    # Any model the local Ollama has pulled, e.g. llama3.2:3b, llama3.1:8b, qwen2.5:3b.
    ai_model: str = "llama3.2:3b"
    ai_timeout_seconds: float = 30.0
    # How many knowledge chunks retrieval may hand to the model / answer builder.
    ai_top_k: int = 6
    # How many previous messages of a conversation are sent back for context.
    ai_max_history_messages: int = 10
    # Dimension of the deterministic local hashing embedding (no model download).
    ai_embedding_dim: int = 384

    @model_validator(mode="after")
    def _normalise_database_url(self) -> Settings:
        """Accept the URL forms free hosts hand out.

        Render, Supabase and Heroku-style providers issue `postgresql://` (or the legacy
        `postgres://`) URLs. SQLAlchemy maps those to psycopg2, which this project does not
        install - it uses psycopg 3 (`postgresql+psycopg://`). Rewriting the scheme at
        startup means a pasted provider URL just works instead of failing with
        "ModuleNotFoundError: No module named 'psycopg2'" on the deployed service.
        """
        url = self.database_url.strip()
        for prefix in ("postgres://", "postgresql://", "postgresql+psycopg2://"):
            if url.startswith(prefix):
                self.database_url = "postgresql+psycopg://" + url[len(prefix):]
                break
        return self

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

    @model_validator(mode="after")
    def _validate_storage_backend(self) -> Settings:
        """Reject an unknown backend, or an S3 backend with no bucket, at startup.

        A typo like STORAGE_BACKEND=S4 would otherwise fall through to the filesystem
        backend and the operator would believe their evidence is in S3. Failing at
        startup is the only honest option.
        """
        backend = self.storage_backend.strip().lower()
        if backend not in {"local", "s3"}:
            raise ValueError(
                f"STORAGE_BACKEND={self.storage_backend!r} is not supported. Use 'local' or 's3'."
            )
        if backend == "s3" and not self.s3_bucket.strip():
            raise ValueError("STORAGE_BACKEND=s3 requires S3_BUCKET to be set.")
        return self

    @model_validator(mode="after")
    def _validate_ai_settings(self) -> Settings:
        """Reject an unknown AI provider or an unusable embedding size at startup."""
        provider = self.ai_provider.strip().lower()
        if provider not in {"auto", "ollama", "rules"}:
            raise ValueError(
                f"AI_PROVIDER={self.ai_provider!r} is not supported. Use 'auto', 'ollama' or 'rules'."
            )
        if self.ai_embedding_dim < 16 or self.ai_embedding_dim > 4096:
            raise ValueError("AI_EMBEDDING_DIM must be between 16 and 4096.")
        if self.ai_top_k < 1 or self.ai_top_k > 20:
            raise ValueError("AI_TOP_K must be between 1 and 20.")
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
    def absolute_log_dir(self) -> Path:
        """Log directory resolved against backend/, so it never depends on CWD."""
        path = self.log_dir
        return path if path.is_absolute() else (BACKEND_DIR / path).resolve()

    @property
    def uses_s3(self) -> bool:
        """True when evidence bytes live in an S3-compatible bucket."""
        return self.storage_backend.strip().lower() == "s3"

    @property
    def upload_limit_bytes(self) -> int:
        """Upload limit in bytes (used by the Phase 6 file validator)."""
        return self.max_upload_size_mb * 1024 * 1024

    def ensure_directories(self) -> None:
        """Create the folders the application writes to, if they are missing.

        Idempotent: calling it many times is safe. Only the local backend has a
        folder to create - with S3 the bytes live in a bucket, and creating an
        empty `storage/` directory would suggest evidence is being written there.
        """
        if not self.uses_s3:
            self.absolute_storage_dir.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return one shared Settings instance (cached).

    `lru_cache` means the .env file is parsed once per process instead of on
    every request. Tests can call `get_settings.cache_clear()` to reload.
    """
    return Settings()


settings = get_settings()
