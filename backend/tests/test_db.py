"""Database-level tests: connection, schema, constraints, session cleanup."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.enums import ProjectStatus, UserRole
from app.db import session as session_module
from app.models.project import MigrationProject
from app.models.user import User


def test_engine_connects(test_engine: Engine) -> None:
    """The engine can open a connection and execute SQL."""
    with test_engine.connect() as connection:
        assert connection.execute(text("SELECT 1")).scalar_one() == 1


def test_expected_tables_exist(test_engine: Engine) -> None:
    tables = set(inspect(test_engine).get_table_names())

    assert {"migration_projects", "users", "revoked_tokens", "project_members"} <= tables


def test_project_table_has_the_documented_columns(test_engine: Engine) -> None:
    columns = {c["name"] for c in inspect(test_engine).get_columns("migration_projects")}

    assert {
        "id",
        "project_name",
        "description",
        "source_environment",
        "target_environment",
        "cloud_provider",
        "application_name",
        "database_type",
        "migration_date",
        "status",
        "owner_id",
        "created_at",
        "updated_at",
    } <= columns


def test_project_members_table_has_its_access_grant_columns(test_engine: Engine) -> None:
    columns = {c["name"] for c in inspect(test_engine).get_columns("project_members")}

    assert {"id", "project_id", "user_id", "added_by_id", "created_at"} <= columns


def test_project_members_rejects_the_same_user_twice(db_session: Session, make_user) -> None:
    """The unique pair is the guarantee; the service pre-check is only a nicer message."""
    from app.models.project_member import ProjectMember

    owner = make_user(UserRole.ENGINEER)
    member = make_user(UserRole.ENGINEER)
    project = MigrationProject(
        project_name="Access grant check",
        source_environment="on-prem",
        target_environment="aws",
        database_type="mysql",
        owner_id=owner.id,
    )
    db_session.add(project)
    db_session.commit()

    db_session.add(ProjectMember(project_id=project.id, user_id=member.id))
    db_session.commit()

    db_session.add(ProjectMember(project_id=project.id, user_id=member.id))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_users_table_never_has_a_plaintext_password_column(test_engine: Engine) -> None:
    """A structural guarantee, not a code-review promise."""
    columns = {c["name"] for c in inspect(test_engine).get_columns("users")}

    assert "password_hash" in columns
    assert "password" not in columns


def test_primary_keys_are_defined(test_engine: Engine) -> None:
    inspector = inspect(test_engine)

    assert inspector.get_pk_constraint("migration_projects")["constrained_columns"] == ["id"]
    assert inspector.get_pk_constraint("users")["constrained_columns"] == ["id"]


def test_project_name_is_unique(db_session: Session, make_user) -> None:
    """The unique index must reject a duplicate name at the database level.

    The API also checks this (409), but the constraint is the real guarantee -
    application checks can be bypassed by a script.
    """
    owner = make_user(UserRole.ENGINEER)
    db_session.add(
        MigrationProject(
            project_name="Payments cutover",
            source_environment="on-prem",
            target_environment="aws",
            database_type="mysql",
            owner_id=owner.id,
        )
    )
    db_session.commit()

    db_session.add(
        MigrationProject(
            project_name="Payments cutover",
            source_environment="on-prem",
            target_environment="aws",
            database_type="mysql",
            owner_id=owner.id,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()

    db_session.rollback()


def test_defaults_are_applied(db_session: Session, make_user) -> None:
    owner = make_user(UserRole.ENGINEER)
    project = MigrationProject(
        project_name="Default check",
        source_environment="on-prem",
        target_environment="aws",
        database_type="postgresql",
        owner_id=owner.id,
    )
    db_session.add(project)
    db_session.commit()
    db_session.refresh(project)

    assert project.status is ProjectStatus.DRAFT
    assert project.cloud_provider == "aws"
    assert project.created_at is not None
    assert project.created_at.tzinfo is not None, "timestamps must stay timezone-aware"


def test_project_without_an_owner_is_rejected(db_session: Session) -> None:
    """Ownership is a structural requirement, not a convention."""
    db_session.add(
        MigrationProject(
            project_name="Orphan project",
            source_environment="on-prem",
            target_environment="aws",
            database_type="mysql",
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_foreign_keys_are_enforced_on_sqlite(db_session: Session, make_user) -> None:
    """SQLite ignores FOREIGN KEY clauses unless `PRAGMA foreign_keys=ON` is set.

    `app/db/session.py` sets it on every connection, so a bogus `owner_id` fails
    here exactly as it would in PostgreSQL - a difference between environments that
    would otherwise hide bugs until deployment.
    """
    owner = make_user(UserRole.ENGINEER)
    db_session.add(
        MigrationProject(
            project_name="Ghost owner",
            source_environment="on-prem",
            target_environment="aws",
            database_type="mysql",
            owner_id=owner.id + 9999,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_user_defaults_to_viewer_role(db_session: Session) -> None:
    user = User(
        username="priya",
        email="priya@example.com",
        password_hash="$2b$12$fakehashforstructuretest",
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    assert user.role is UserRole.VIEWER
    assert "fakehash" not in repr(user), "repr must never print the hash"


def test_session_dependency_returns_its_connection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """`get_db` must always give the connection back, even if the caller forgets.

    This is the "sessions are properly closed" guarantee, asserted through the
    pool's checkout counter rather than by trusting the `finally` keyword.
    """
    engine = create_engine(f"sqlite:///{tmp_path / 'pool.db'}")
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(session_module, "SessionLocal", testing_session)

    generator = session_module.get_db()
    db = next(generator)
    db.execute(text("SELECT 1"))  # forces a real checkout from the pool
    assert engine.pool.checkedout() == 1

    generator.close()  # runs the finally block inside get_db
    assert engine.pool.checkedout() == 0

    engine.dispose()

def test_commit_persists_and_rollback_discards(db_session: Session, make_user) -> None:
    """The two halves of a transaction, demonstrated on real rows."""
    owner = make_user(UserRole.ENGINEER)
    kept = MigrationProject(
        project_name="Committed project",
        source_environment="on-prem",
        target_environment="aws",
        database_type="mysql",
        owner_id=owner.id,
    )
    db_session.add(kept)
    db_session.commit()

    discarded = MigrationProject(
        project_name="Rolled back project",
        source_environment="on-prem",
        target_environment="aws",
        database_type="mysql",
        owner_id=owner.id,
    )
    db_session.add(discarded)
    db_session.rollback()

    names = {p.project_name for p in db_session.query(MigrationProject).all()}
    assert names == {"Committed project"}
