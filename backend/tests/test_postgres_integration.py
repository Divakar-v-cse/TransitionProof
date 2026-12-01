"""Integration tests against a real PostgreSQL server.

WHY THIS FILE EXISTS
--------------------
The rest of the suite runs on SQLite. SQLite is a fine unit-test substrate, but it is not
the database this product deploys against, and the differences are exactly the ones that
break in production:

* constraints. SQLite ignores `VARCHAR(255)` lengths and does not enforce foreign keys
  unless `PRAGMA foreign_keys=ON` is set per connection;
* types. `JSON`, `NUMERIC` rounding and timezone-aware timestamps behave differently;
* migrations. Alembic runs in "batch" mode on SQLite (`render_as_batch`), which rewrites
  tables. On PostgreSQL it runs the DDL as written - so a migration that only works
  because batch mode hid a problem passes every SQLite test and fails on deploy.

These tests are opt-in. They run only when `TP_TEST_POSTGRES_URL` is set, so a developer
without Docker still gets the full fast suite, and CI can enable them deliberately.

    $env:TP_TEST_POSTGRES_URL = "postgresql+psycopg://tp_test:tp_test_only_pw@127.0.0.1:55432/tp_test"
    python -m pytest tests/test_postgres_integration.py -v

The database these tests use is created and dropped by the fixture. It is never the
application database: the name is `tp_it_<random>` and `TP_TEST_POSTGRES_URL` must point at
a server where creating databases is acceptable.

KANNADA: ಈ ಪರೀಕ್ಷೆಗಳು ನಿಜವಾದ PostgreSQL ಮೇಲೆ ಓಡುತ್ತವೆ. SQLite ನಲ್ಲಿ ಕಾಣದ ತಪ್ಪುಗಳು
(foreign key, unique, migration DDL) ಇಲ್ಲಿ ಕಾಣುತ್ತವೆ. `TP_TEST_POSTGRES_URL` ಇಲ್ಲದಿದ್ದರೆ
ಇವು skip ಆಗುತ್ತವೆ - ಹಾಗಾಗಿ ಸಾಮಾನ್ಯ test run ವೇಗವಾಗಿಯೇ ಇರುತ್ತದೆ.
"""

from __future__ import annotations

import hashlib
import io
import os
import uuid
from pathlib import Path
from typing import Iterator

import pytest
import sqlalchemy as sa
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.db.session import get_db
from app.main import create_app

PG_URL = os.getenv("TP_TEST_POSTGRES_URL")

pytestmark = pytest.mark.skipif(
    not PG_URL,
    reason="set TP_TEST_POSTGRES_URL to run the PostgreSQL integration tests",
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
PASSWORD = "Str0ng-Passphrase-2026"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
def _admin_url(url: str) -> str:
    """The same server, but the `postgres` maintenance database (CREATE DATABASE needs it)."""
    base, _, _ = url.rpartition("/")
    return f"{base}/postgres"


@pytest.fixture(scope="session")
def pg_database() -> Iterator[str]:
    """Create a throw-away database, migrate it with Alembic, drop it at the end."""
    assert PG_URL is not None
    name = f"tp_it_{uuid.uuid4().hex[:12]}"

    admin = create_engine(_admin_url(PG_URL), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    admin.dispose()

    url = f"{PG_URL.rpartition('/')[0]}/{name}"

    # Alembic reads settings.database_url, which reads DATABASE_URL. A subprocess with a
    # patched environment is the honest way to test the same code path `alembic upgrade`
    # uses in deployment - no hand-rolled create_all sneaking past a broken migration.
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    os.environ["TP_TEST_POSTGRES_MIGRATION_URL"] = url
    try:
        from alembic import command

        from app.core.config import settings as app_settings

        # `migrations/env.py` reads `settings.database_url`, and `settings` is a single
        # long-lived object that already parsed the environment when the app was imported.
        # Setting DATABASE_URL here is not enough - the object must be redirected too, or
        # Alembic quietly migrates the developer's SQLite file and these tests fail with
        # "relation does not exist" against an empty PostgreSQL database.
        previous_url = app_settings.database_url
        previous_env = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = url
        app_settings.database_url = url
        try:
            command.upgrade(config, "head")
        finally:
            app_settings.database_url = previous_url
            if previous_env is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = previous_env
        yield url
    finally:
        os.environ.pop("TP_TEST_POSTGRES_MIGRATION_URL", None)
        admin = create_engine(_admin_url(PG_URL), isolation_level="AUTOCOMMIT")
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture(scope="session")
def pg_engine(pg_database: str) -> Iterator[Engine]:
    engine = create_engine(pg_database, pool_pre_ping=True)
    try:
        yield engine
    finally:
        engine.dispose()

@pytest.fixture()
def clean_db(pg_engine: Engine) -> None:
    """Empty every table except the migration bookkeeping.

    TRUNCATE ... RESTART IDENTITY CASCADE is one statement, so it is fast and it resets
    sequences - important here because several assertions compare row ids across a
    recreate, and a lingering sequence would make those pass for the wrong reason.
    """
    with pg_engine.begin() as connection:
        names = [
            row[0]
            for row in connection.execute(
                text(
                    "select tablename from pg_tables "
                    "where schemaname = 'public' and tablename <> 'alembic_version'"
                )
            )
        ]
        if names:
            targets = ", ".join(f'"{name}"' for name in names)
            connection.execute(text(f"TRUNCATE {targets} RESTART IDENTITY CASCADE"))


@pytest.fixture()
def pg_client(pg_engine: Engine, clean_db: None, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """The real application, wired to PostgreSQL instead of SQLite."""
    monkeypatch.setattr(settings, "auto_create_tables", False)

    application = create_app()
    session_factory = sessionmaker(bind=pg_engine, expire_on_commit=False)

    def _session() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    application.dependency_overrides[get_db] = _session
    with TestClient(application) as test_client:
        yield test_client
    application.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _register(client: TestClient, username: str = "pg.tester") -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "username": username,
            "email": f"{username}@example.com",
            "password": PASSWORD,
            "password_confirm": PASSWORD,
        },
    )
    assert response.status_code == 201, response.text
    login = client.post(
        "/api/v1/auth/login",
        json={"email": f"{username}@example.com", "password": PASSWORD},
    )
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _project_body(name: str = "Postgres parity migration") -> dict[str, str]:
    return {
        "project_name": name,
        "source_environment": "On-Premises Linux Server",
        "target_environment": "AWS EC2",
        "application_name": "pg.example.com",
        "database_type": "PostgreSQL",
    }


def _create_project(client: TestClient, headers: dict[str, str]) -> int:
    response = client.post("/api/v1/projects", json=_project_body(), headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["id"]


# ---------------------------------------------------------------------------
# 1. Connection
# ---------------------------------------------------------------------------
def test_the_engine_really_is_postgresql(pg_engine: Engine) -> None:
    with pg_engine.connect() as connection:
        version = connection.execute(text("select version()")).scalar_one()
        database = connection.execute(text("select current_database()")).scalar_one()

    assert pg_engine.dialect.name == "postgresql"
    assert pg_engine.dialect.driver == "psycopg"
    assert version.startswith("PostgreSQL")
    assert database.startswith("tp_it_"), "the test must never touch the application database"


# ---------------------------------------------------------------------------
# 2. Alembic
# ---------------------------------------------------------------------------
def test_migrations_ran_and_the_database_is_at_the_script_head(pg_engine: Engine) -> None:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    head = ScriptDirectory.from_config(config).get_current_head()

    with pg_engine.connect() as connection:
        applied = connection.execute(text("select version_num from alembic_version")).scalar_one()

    assert applied == head


def test_migrations_created_every_model_table(pg_engine: Engine) -> None:
    with pg_engine.connect() as connection:
        tables = set(
            connection.execute(
                text("select tablename from pg_tables where schemaname = 'public'")
            ).scalars()
        )

    expected = {
        "users",
        "migration_projects",
        "project_members",
        "evidence",
        "verifications",
        "verification_events",
        "configuration_snapshots",
        "drift_records",
        "risks",
        "remediation_tasks",
        "readiness_assessments",
        "audit_logs",
        "reports",
        "revoked_tokens",
    }
    assert expected - tables == set(), f"missing tables: {sorted(expected - tables)}"


# ---------------------------------------------------------------------------
# 3. Constraints - the part SQLite does not prove
# ---------------------------------------------------------------------------
def test_foreign_keys_are_enforced_by_the_database(pg_engine: Engine) -> None:
    with pg_engine.begin() as connection:
        constraints = connection.execute(
            text(
                "select count(*) from pg_constraint "
                "where contype = 'f' and confrelid = 'migration_projects'::regclass"
            )
        ).scalar_one()
    assert constraints >= 8, "child tables lost their foreign key to migration_projects"

    with pytest.raises(IntegrityError):
        with pg_engine.begin() as connection:
            connection.execute(
                text(
                    "insert into project_members (project_id, user_id, created_at) "
                    "values (999999, 999999, now())"
                )
            )


def test_unique_constraints_are_enforced_by_the_database(
    pg_client: TestClient, pg_engine: Engine
) -> None:
    headers = _register(pg_client, "constraint.tester")
    project_id = _create_project(pg_client, headers)
    user_id = pg_client.get("/api/v1/auth/me", headers=headers).json()["id"]

    insert = text(
        "insert into project_members (project_id, user_id, created_at) values (:p, :u, now())"
    )
    with pg_engine.begin() as connection:
        connection.execute(insert, {"p": project_id, "u": user_id})

    with pytest.raises(IntegrityError):
        with pg_engine.begin() as connection:
            connection.execute(insert, {"p": project_id, "u": user_id})


# ---------------------------------------------------------------------------
# 4. Transactions
# ---------------------------------------------------------------------------
def test_an_uncommitted_row_is_not_visible_after_rollback(
    pg_client: TestClient, pg_engine: Engine
) -> None:
    headers = _register(pg_client, "transaction.tester")
    project_id = _create_project(pg_client, headers)

    session = Session(bind=pg_engine)
    try:
        session.execute(
            text(
                "insert into audit_logs (project_id, action, description, timestamp) "
                "values (:p, 'pg.rollback_probe', 'never committed', now())"
            ),
            {"p": project_id},
        )
        session.rollback()
    finally:
        session.close()

    with pg_engine.connect() as connection:
        count = connection.execute(
            text("select count(*) from audit_logs where action = 'pg.rollback_probe'")
        ).scalar_one()
    assert count == 0


# ---------------------------------------------------------------------------
# 5. Project CRUD over HTTP
# ---------------------------------------------------------------------------
def test_project_crud_round_trip(pg_client: TestClient, pg_engine: Engine) -> None:
    headers = _register(pg_client, "crud.tester")

    created = pg_client.post("/api/v1/projects", json=_project_body("CRUD on Postgres"), headers=headers)
    assert created.status_code == 201, created.text
    project_id = created.json()["id"]

    fetched = pg_client.get(f"/api/v1/projects/{project_id}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["project_name"] == "CRUD on Postgres"

    updated = pg_client.put(
        f"/api/v1/projects/{project_id}",
        json={**_project_body("CRUD renamed"), "description": "Edited on PostgreSQL."},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["project_name"] == "CRUD renamed"

    listed = pg_client.get("/api/v1/projects", headers=headers).json()["items"]
    assert [row["id"] for row in listed] == [project_id]

    with pg_engine.connect() as connection:
        stored = connection.execute(
            text("select project_name from migration_projects where id = :id"), {"id": project_id}
        ).scalar_one()
    assert stored == "CRUD renamed"


# ---------------------------------------------------------------------------
# 6. Evidence records
# ---------------------------------------------------------------------------
def test_evidence_upload_stores_the_row_and_the_file(pg_client: TestClient) -> None:
    headers = _register(pg_client, "evidence.tester")
    project_id = _create_project(pg_client, headers)

    payload = b'{"security": {"tls_enabled": true, "public_ingress_allowed": false}}'
    uploaded = pg_client.post(
        f"/api/v1/projects/{project_id}/evidence",
        files={"file": ("security.json", payload, "application/json")},
        data={"category": "security_configuration"},
        headers=headers,
    )
    assert uploaded.status_code == 201, uploaded.text
    body = uploaded.json()

    assert body["checksum"] == hashlib.sha256(payload).hexdigest()
    assert body["file_size"] == len(payload)
    assert body["category"] == "security_configuration"


# ---------------------------------------------------------------------------
# 7. Audit logs
# ---------------------------------------------------------------------------
def test_audit_rows_are_written_and_readable_on_postgres(pg_client: TestClient, pg_engine: Engine) -> None:
    headers = _register(pg_client, "audit.tester")
    project_id = _create_project(pg_client, headers)

    # project.created deliberately carries no payload; upload evidence so there is a
    # populated JSON column to read back. PostgreSQL stores this as `json`, SQLite as TEXT,
    # so the round-trip type is worth asserting.
    uploaded = pg_client.post(
        f"/api/v1/projects/{project_id}/evidence",
        files={"file": ("network.json", b'{"network": {"https_listener_enabled": true}}', "application/json")},
        data={"category": "network_configuration"},
        headers=headers,
    )
    assert uploaded.status_code == 201, uploaded.text

    trail = pg_client.get(f"/api/v1/projects/{project_id}/audit-logs", headers=headers)
    assert trail.status_code == 200, trail.text
    actions = [row["action"] for row in trail.json()["items"]]
    assert "project.created" in actions
    assert "evidence.uploaded" in actions

    with pg_engine.connect() as connection:
        json_payload = connection.execute(
            text("select payload from audit_logs where action = 'evidence.uploaded' limit 1")
        ).scalar_one()
    assert isinstance(json_payload, dict), "the JSON column must round-trip as a mapping"


# ---------------------------------------------------------------------------
# 8. Reports
# ---------------------------------------------------------------------------
def test_report_bytes_and_checksum_survive_the_round_trip(pg_client: TestClient) -> None:
    headers = _register(pg_client, "report.tester")
    project_id = _create_project(pg_client, headers)

    generated = pg_client.post(
        f"/api/v1/projects/{project_id}/reports/generate",
        json={"report_format": "json", "title": "PostgreSQL round trip"},
        headers=headers,
    )
    assert generated.status_code == 201, generated.text
    report = generated.json()

    download = pg_client.get(f"/api/v1/reports/{report['id']}/download", headers=headers)
    assert download.status_code == 200
    assert download.headers["x-report-checksum"] == hashlib.sha256(download.content).hexdigest()
    assert hashlib.sha256(download.content).hexdigest() == report["checksum"]


# ---------------------------------------------------------------------------
# 9. Readiness assessments
# ---------------------------------------------------------------------------
def test_readiness_assessment_is_persisted_with_its_dimensions(
    pg_client: TestClient, pg_engine: Engine
) -> None:
    headers = _register(pg_client, "readiness.tester")
    project_id = _create_project(pg_client, headers)

    response = pg_client.post(
        f"/api/v1/projects/{project_id}/readiness-assessment", json={}, headers=headers
    )
    assert response.status_code == 201, response.text
    body = response.json()

    assert 0 <= body["overall_score"] <= 100
    assert body["dimension_scores"], "an assessment with no dimensions cannot be explained"

    with pg_engine.connect() as connection:
        stored = connection.execute(
            text(
                "select dimension_scores, readiness_level from readiness_assessments "
                "where project_id = :p"
            ),
            {"p": project_id},
        ).one()
    assert isinstance(stored[0], list) and stored[0], "dimension_scores must round-trip as a JSON array"
    assert stored[1] == body["readiness_level"]
