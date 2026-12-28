"""Phase 1 self-check: prove the backend environment is correctly set up.

WHY THIS FILE EXISTS
--------------------
Before writing FastAPI code you want a single command that answers:
"Is Python installed, are my dependencies installed, did my .env load, and can
the app create the folders it needs?" If this script is green, Phase 2 will
not fail for environment reasons.

RUN (from the backend/ folder, with the virtual environment active):

    python check_setup.py

Exit code 0 = everything is fine. Exit code 1 = at least one problem.

This script is a development tool. It is NOT part of the API and is never
imported by application code.
"""

from __future__ import annotations

import platform
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

# Make `import app...` work when this file is run directly from backend/.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.core.config import BACKEND_DIR, PROJECT_ROOT, settings

# (pip package name, import name) pairs required for Phase 1 to be complete.
REQUIRED_PACKAGES: tuple[tuple[str, str], ...] = (
    ("fastapi", "fastapi"),
    ("uvicorn", "uvicorn"),
    ("SQLAlchemy", "sqlalchemy"),
    ("pydantic", "pydantic"),
    ("pydantic-settings", "pydantic_settings"),
    ("python-multipart", "multipart"),
    ("argon2-cffi", "argon2"),
    ("email-validator", "email_validator"),
    ("PyJWT", "jwt"),
)


def _mask(value: str, keep: int = 4) -> str:
    """Hide most of a secret so it can be printed safely."""
    if len(value) <= keep:
        return "*" * len(value)
    return value[:keep] + "*" * (len(value) - keep)


def check_python() -> tuple[bool, str]:
    ok = sys.version_info >= (3, 11)
    return ok, f"Python {platform.python_version()} ({platform.machine()})"


def check_packages() -> list[tuple[bool, str]]:
    rows: list[tuple[bool, str]] = []
    for package, module in REQUIRED_PACKAGES:
        try:
            __import__(module)
            rows.append((True, f"{package} {version(package)}"))
        except ImportError:
            rows.append((False, f"{package} MISSING - run: pip install -r requirements-dev.txt"))
        except PackageNotFoundError:
            rows.append((True, f"{package} importable (version unknown)"))
    return rows


def check_settings() -> list[tuple[bool, str]]:
    env_file = PROJECT_ROOT / ".env"
    rows = [
        (
            env_file.exists(),
            f".env file {'found' if env_file.exists() else 'MISSING - run: Copy-Item .env.example .env'}",
        ),
        (True, f"APP_NAME={settings.app_name}"),
        (True, f"ENVIRONMENT={settings.environment} DEBUG={settings.debug}"),
        (True, f"DATABASE_URL={settings.database_url}"),
        (settings.is_sqlite, "Database driver: SQLite (local development)"),
        (True, f"SECRET_KEY set to {_mask(settings.secret_key)}"),
        (
            settings.secret_key != "dev-only-insecure-key-change-me",
            "SECRET_KEY is a real random value"
            if settings.secret_key != "dev-only-insecure-key-change-me"
            else "SECRET_KEY is still the placeholder (fine locally, must change for deployment)",
        ),
        (True, f"MAX_UPLOAD_SIZE_MB={settings.max_upload_size_mb} ({settings.upload_limit_bytes} bytes)"),
    ]
    return rows


def check_storage() -> tuple[bool, str]:
    try:
        settings.ensure_directories()
        target = settings.absolute_storage_dir
        probe = target / ".write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True, f"Storage directory writable: {target}"
    except OSError as exc:
        return False, f"Storage directory NOT writable: {exc}"


def main() -> int:
    print()
    print("TransitionProof - Phase 1 environment check")
    print("=" * 68)
    print(f"Backend folder : {BACKEND_DIR}")
    print(f"Project root   : {PROJECT_ROOT}")
    print("-" * 68)

    results: list[tuple[bool, str]] = [check_python()]
    results.extend(check_packages())
    results.extend(check_settings())
    results.append(check_storage())

    width = max(len(label) for _, label in results)
    for ok, label in results:
        status = "PASS" if ok else "FAIL"
        print(f"[{status}] {label:<{width}}")

    failures = sum(1 for ok, _ in results if not ok)
    # A missing .env and a placeholder secret are warnings, not blockers,
    # because both defaults still allow local development.
    #
    # The `.env` row has to be excluded explicitly: its label contains "MISSING",
    # which is the word the blocker rule below looks for. Without this exclusion a
    # clean CI checkout - which has no .env by design, only environment variables -
    # reported a blocking problem and the job failed on the very check meant to pass.
    warning_prefixes = (".env file ", "SECRET_KEY is still the placeholder")
    blocking = [
        ok
        for ok, label in results
        if not ok
        and not label.startswith(warning_prefixes)
        and ("MISSING" in label or "NOT writable" in label or "Python" in label)
    ]

    print("-" * 68)
    if blocking:
        print(f"{len(blocking)} blocking problem(s) found. Fix them before Phase 2.")
        return 1

    print(f"No blocking problems. {failures} warning(s). Environment is ready for Phase 2.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

