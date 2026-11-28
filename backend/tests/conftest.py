"""Shared pytest fixtures.

WHY THERE IS A FRESH DATABASE PER TEST
--------------------------------------
The textbook technique is "one transaction, rolled back after each test"
(SAVEPOINT). With SQLite it silently leaks: the pysqlite driver starts
transactions lazily, so a SAVEPOINT can be released outside a real transaction and
the rows are committed to the file. The first version of this file did exactly that
and 11 tests failed with duplicate-name conflicts from *other* tests.

The reliable, easy-to-explain alternative: give every test its own database file in
a temporary folder, created from the models and thrown away afterwards.

  * isolation is guaranteed by the filesystem, not by driver subtleties;
  * the developer's real database is never touched;
  * a full schema build costs a few milliseconds, which 50 tests can afford.

`with TestClient(app)` matters: entering the context manager runs lifespan
(startup + shutdown), so tests exercise the same startup path as production.

KANNADA: ಪ್ರತಿ test ಗೆ ಪ್ರತ್ಯೇಕ ಹೊಸ database ಫೈಲ್. Test ಮುಗಿದ ಮೇಲೆ ಆ ಫೈಲ್
ಬಿಸಾಡುತ್ತೇವೆ. ಹೀಗೆ ಮಾಡಿದರೆ ಒಂದು test ಇನ್ನೊಂದಕ್ಕೆ ಎಂದಿಗೂ ಕಿರುಕುಳ ಕೊಡುವುದಿಲ್ಲ,
ಮತ್ತು ನಿಜವಾದ database ಸುರಕ್ಷಿತ.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

import app.models  # noqa: F401  - registers tables on Base.metadata
from app.core.config import settings
from app.core.enums import UserRole
from app.core.security import create_access_token, hash_password
from app.db.base import Base
from app.db.session import get_db
from app.main import create_app
from app.models.user import User

# Used by every test that needs a real, verifiable password.
TEST_PASSWORD = "Str0ng-Passphrase-2026"


@pytest.fixture(scope="session")
def client() -> Iterator[TestClient]:
    """Client for the normal application, used by read-only tests."""
    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture
def test_engine(tmp_path: Path) -> Iterator[Engine]:
    """A brand-new SQLite database for a single test."""
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test_transitionproof.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def db_session(test_engine: Engine) -> Iterator[Session]:
    """A session on the test database. Closed even if the test fails."""
    session = Session(bind=test_engine, expire_on_commit=False)
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def db_client(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """HTTP client whose endpoints use the test session instead of the real engine.

    `AUTO_CREATE_TABLES` is switched off so the app's lifespan does not create
    tables in the developer's real database during a test run.
    """
    monkeypatch.setattr(settings, "auto_create_tables", False)

    application = create_app()
    application.dependency_overrides[get_db] = lambda: db_session

    with TestClient(application) as test_client:
        yield test_client

    application.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Storage isolation (Phase 6)
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def isolated_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point file storage at a temporary folder for EVERY test.

    Autouse, because the failure mode without it is silent: a test that uploads a file
    would write into `backend/storage/` - the developer's real evidence folder - and
    leave files behind that no test cleans up. Isolating the filesystem is the same
    idea as giving every test its own SQLite file.

    Returns the root, so a test can assert what is (or is not) on disk.
    """
    storage_root = tmp_path / "storage"
    monkeypatch.setattr(settings, "storage_dir", storage_root)
    # Create it: the health probe asserts the storage directory is writable, and a
    # missing directory is - correctly - reported as degraded. Creating it here keeps
    # the probe tests measuring the probe, not this fixture.
    storage_root.mkdir(parents=True, exist_ok=True)
    return storage_root


# ---------------------------------------------------------------------------
# Authentication fixtures (Phase 4)
# ---------------------------------------------------------------------------
@pytest.fixture
def make_user(db_session: Session) -> Callable[..., User]:
    """Factory for users with a real Argon2 hash, so login tests can succeed.

    Passwords are hashed by the same function the API uses - a test that faked the
    hash would not prove the real verification path works.
    """
    counter = itertools.count(1)

    def _make(
        role: UserRole = UserRole.VIEWER,
        *,
        is_active: bool = True,
        password: str = TEST_PASSWORD,
        username: str | None = None,
        email: str | None = None,
    ) -> User:
        index = next(counter)
        user = User(
            username=username or f"user{index}",
            email=email or f"user{index}@example.com",
            password_hash=hash_password(password),
            role=role,
            is_active=is_active,
        )
        db_session.add(user)
        db_session.commit()
        db_session.refresh(user)
        return user

    return _make


@pytest.fixture
def auth_headers() -> Callable[[User], dict[str, str]]:
    """Build an Authorization header for a user, exactly as login would."""

    def _headers(user: User) -> dict[str, str]:
        issued = create_access_token(subject=user.id, role=user.role.value)
        return {"Authorization": f"Bearer {issued.token}"}

    return _headers


@pytest.fixture
def admin_client(
    db_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict[str, str]],
) -> TestClient:
    """Client whose requests default to an authenticated ADMIN."""
    db_client.headers.update(auth_headers(make_user(UserRole.ADMIN)))
    return db_client


@pytest.fixture
def engineer_client(
    db_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict[str, str]],
) -> TestClient:
    db_client.headers.update(auth_headers(make_user(UserRole.ENGINEER)))
    return db_client


@pytest.fixture
def viewer_client(
    db_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict[str, str]],
) -> TestClient:
    db_client.headers.update(auth_headers(make_user(UserRole.VIEWER)))
    return db_client
