"""Two-session concurrency tests against a real PostgreSQL server (Phase A).

WHY THESE TESTS EXIST
---------------------
SQLite serialises writers: it takes a database-wide lock on the first write, so two
sessions can never actually interleave. Every "concurrent" problem therefore passes on
SQLite by construction and appears only in production:

  * a reader seeing an uncommitted row (it cannot, but that is worth proving);
  * two writers updating the same row at once (who wins, and does anybody lose data?);
  * a duplicate upload racing itself (the pre-check cannot stop it; only the UNIQUE
    constraint can);
  * `SELECT ... FOR UPDATE` behaving as a real row lock;
  * two transactions taking locks in a different order and deadlocking.

Each test opens **separate sessions on separate connections** from the same engine and
uses `threading.Barrier` so the two sides genuinely overlap instead of running one
after the other.

HOW TO RUN
----------
    $env:TP_TEST_POSTGRES_URL = "postgresql+psycopg://postgres:@127.0.0.1:5432/postgres"
    python -m pytest tests/test_postgres_concurrency.py -v

Skipped, like the integration suite, when the variable is unset. The throw-away
database is created and dropped by the fixture (`tp_it_<random>`); nothing here ever
touches an application database.

KANNADA: SQLite ಒಂದೇ ಸಮಯದಲ್ಲಿ ಒಂದೇ ಬರಹಗಾರನನ್ನು ಬಿಡುತ್ತದೆ - ಹಾಗಾಗಿ ಎರಡು session ಗಳು ನಿಜವಾಗಿ
ಅಡ್ಡಹಾಯುವುದೇ ಇಲ್ಲ. ಆದ್ದರಿಂದ "ಒಂದೇ ಸಮಯದಲ್ಲಿ ಎರಡು ಬರಹ" ತಪ್ಪುಗಳು SQLite ನಲ್ಲಿ ಕಾಣುವುದಿಲ್ಲ.
ಇಲ್ಲಿ ನಿಜವಾದ PostgreSQL ಮೇಲೆ ಎರಡು ಪ್ರತ್ಯೇಕ connection ಗಳನ್ನು ಒಂದೇ ಕ್ಷಣಕ್ಕೆ ಓಡಿಸಿ ಪರೀಕ್ಷಿಸುತ್ತೇವೆ:
commit ಆಗದ ಬದಲಾವಣೆ ಕಾಣುತ್ತದೆಯೇ, ಒಂದೇ row ಗೆ ಎರಡು update, ನಕಲಿ upload ಓಟ, row lock, deadlock.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.core.enums import EvidenceCategory, ProjectStatus, UserRole
from app.core.security import hash_password
from app.models.evidence import Evidence
from app.models.project import MigrationProject
from app.models.user import User
from app.schemas.project import ProjectCreate, ProjectUpdate
from app.services import projects as project_service

PG_URL_MISSING = pytest.mark.skipif(
    not os.environ.get("TP_TEST_POSTGRES_URL"),
    reason="set TP_TEST_POSTGRES_URL to run the PostgreSQL concurrency tests",
)
pytestmark = PG_URL_MISSING

PASSWORD = "Str0ng-Passphrase-2026"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _session(engine: Engine) -> Session:
    """A session with its own connection - the important part of these tests."""
    return Session(bind=engine, expire_on_commit=False)


def _seed(engine: Engine) -> tuple[int, int]:
    """One engineer and one project. Returns (user_id, project_id)."""
    with _session(engine) as session:
        user = User(
            username="race.tester",
            email="race.tester@example.com",
            password_hash=hash_password(PASSWORD),
            role=UserRole.ENGINEER,
            is_active=True,
        )
        session.add(user)
        session.commit()
        session.refresh(user)

        project = MigrationProject(
            project_name="Concurrency probe",
            source_environment="On-Premises Linux Server",
            target_environment="AWS EC2",
            application_name="race.example.com",
            database_type="PostgreSQL",
            status=ProjectStatus.IN_PROGRESS,
            owner_id=user.id,
        )
        session.add(project)
        session.commit()
        session.refresh(project)
        return user.id, project.id


def _run_two(targets: list[Callable[[], Any]], timeout: float = 20.0) -> list[Any]:
    """Run two callables on two threads; return their results or their exceptions.

    Each callable is expected to catch nothing: an exception is a result here, because
    half of these tests are about *which* side fails.
    """
    results: list[Any] = [None, None]

    def _wrap(index: int, target: Callable[[], Any]) -> None:
        try:
            results[index] = target()
        except BaseException as exc:  # noqa: BLE001 - the exception is the measurement
            results[index] = exc

    threads = [threading.Thread(target=_wrap, args=(i, t)) for i, t in enumerate(targets)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout)
    assert not any(thread.is_alive() for thread in threads), "a worker did not finish in time"
    return results


def _evidence(project_id: int, user_id: int, *, key: str, checksum: str) -> Evidence:
    return Evidence(
        project_id=project_id,
        uploaded_by=user_id,
        file_name="report.csv",
        storage_key=key,
        file_type="text/csv",
        file_size=10,
        category=EvidenceCategory.OTHER,
        checksum=checksum,
    )


# ---------------------------------------------------------------------------
# 1. Isolation: an uncommitted write is invisible
# ---------------------------------------------------------------------------
def test_uncommitted_update_is_invisible_to_another_session(pg_engine: Engine, clean_db: None) -> None:
    _, project_id = _seed(pg_engine)

    writer = _session(pg_engine)
    reader = _session(pg_engine)
    try:
        project = writer.get(MigrationProject, project_id)
        assert project is not None
        project.project_name = "Renamed but not committed"
        writer.flush()

        seen = reader.execute(
            text("select project_name from migration_projects where id = :id"), {"id": project_id}
        ).scalar_one()
        assert seen == "Concurrency probe", "READ COMMITTED must not show an uncommitted row"

        writer.commit()
        reader.expire_all()
        seen_after = reader.execute(
            text("select project_name from migration_projects where id = :id"), {"id": project_id}
        ).scalar_one()
        assert seen_after == "Renamed but not committed"
    finally:
        writer.close()
        reader.close()


def test_uncommitted_insert_does_not_inflate_another_sessions_count(
    pg_engine: Engine, clean_db: None
) -> None:
    user_id, _ = _seed(pg_engine)

    writer = _session(pg_engine)
    reader = _session(pg_engine)
    try:
        writer.add(
            MigrationProject(
                project_name="Phantom project",
                source_environment="On-Premises Linux Server",
                target_environment="AWS EC2",
                database_type="PostgreSQL",
                owner_id=user_id,
            )
        )
        writer.flush()

        count = reader.execute(text("select count(*) from migration_projects")).scalar_one()
        assert count == 1

        writer.rollback()
        count_after = reader.execute(text("select count(*) from migration_projects")).scalar_one()
        assert count_after == 1
    finally:
        writer.close()
        reader.close()


# ---------------------------------------------------------------------------
# 2. Simultaneous updates to the same row
# ---------------------------------------------------------------------------
def test_simultaneous_updates_to_the_same_project_both_commit(
    pg_engine: Engine, clean_db: None
) -> None:
    """Two engineers edit the same project at the same instant.

    PostgreSQL makes the second UPDATE wait for the first to commit, then applies it on
    top. Neither request errors; the row ends with one of the two names and is never
    left torn or missing. (Last-writer-wins is the documented behaviour - there is no
    optimistic locking column - and this test pins it down rather than pretending
    otherwise.)
    """
    user_id, project_id = _seed(pg_engine)
    barrier = threading.Barrier(2)
    names = ["Renamed by thread A", "Renamed by thread B"]

    def _update(new_name: str) -> str:
        with _session(pg_engine) as session:
            actor = session.get(User, user_id)
            assert actor is not None
            barrier.wait(timeout=10)
            updated = project_service.update_project(
                session, project_id, ProjectUpdate(project_name=new_name), actor
            )
            return updated.project_name

    results = _run_two([lambda: _update(names[0]), lambda: _update(names[1])])

    assert not [r for r in results if isinstance(r, BaseException)], results
    assert set(results) <= set(names)

    with _session(pg_engine) as session:
        rows = session.execute(
            select(MigrationProject.project_name).where(MigrationProject.id == project_id)
        ).scalars().all()
    assert len(rows) == 1
    assert rows[0] in names


def test_simultaneous_updates_of_different_fields_keep_both_when_serialised(
    pg_engine: Engine, clean_db: None
) -> None:
    """Sequential updates of different fields leave both changes in place.

    This is the honest contrast to the test above: when the two edits do not overlap in
    time, neither overwrites the other. It documents what the API guarantees and what it
    does not - it has no ETag/If-Match, so a true concurrent edit of the *same* field
    is last-writer-wins.
    """
    user_id, project_id = _seed(pg_engine)

    with _session(pg_engine) as session:
        actor = session.get(User, user_id)
        assert actor is not None
        project_service.update_project(
            session, project_id, ProjectUpdate(description="set by first writer"), actor
        )
    with _session(pg_engine) as session:
        actor = session.get(User, user_id)
        assert actor is not None
        project_service.update_project(
            session, project_id, ProjectUpdate(application_name="race2.example.com"), actor
        )

    with _session(pg_engine) as session:
        project = session.get(MigrationProject, project_id)
        assert project is not None
        assert project.description == "set by first writer"
        assert project.application_name == "race2.example.com"


# ---------------------------------------------------------------------------
# 3. Row locking
# ---------------------------------------------------------------------------
def test_select_for_update_nowait_fails_while_another_session_holds_the_lock(
    pg_engine: Engine, clean_db: None
) -> None:
    _, project_id = _seed(pg_engine)

    holder = _session(pg_engine)
    contender = _session(pg_engine)
    try:
        holder.execute(
            text("select id from migration_projects where id = :id for update"), {"id": project_id}
        ).scalar_one()

        with pytest.raises(DBAPIError) as caught:
            contender.execute(
                text("select id from migration_projects where id = :id for update nowait"),
                {"id": project_id},
            ).scalar_one()
        assert "could not obtain lock" in str(caught.value).lower() or "lock" in str(caught.value).lower()

        holder.commit()

        # Once released, the same statement succeeds.
        contender.rollback()
        locked = contender.execute(
            text("select id from migration_projects where id = :id for update nowait"),
            {"id": project_id},
        ).scalar_one()
        assert locked == project_id
        contender.commit()
    finally:
        holder.close()
        contender.close()


def test_select_for_update_blocks_until_the_holder_commits(pg_engine: Engine, clean_db: None) -> None:
    _, project_id = _seed(pg_engine)

    holder = _session(pg_engine)
    holder.execute(
        text("select id from migration_projects where id = :id for update"), {"id": project_id}
    )
    holder.execute(
        text("update migration_projects set description = :d where id = :id"),
        {"d": "committed while the other side waited", "id": project_id},
    )

    started = threading.Event()
    finished = threading.Event()
    observed: dict[str, Any] = {}

    def _waiter() -> None:
        with _session(pg_engine) as session:
            started.set()
            row = session.execute(
                text(
                    "select description from migration_projects where id = :id for update"
                ),
                {"id": project_id},
            ).scalar_one()
            observed["description"] = row
            finished.set()

    thread = threading.Thread(target=_waiter)
    thread.start()
    assert started.wait(timeout=5)
    time.sleep(0.4)
    assert not finished.is_set(), "the waiter must still be blocked while the lock is held"

    holder.commit()
    thread.join(timeout=10)
    assert not thread.is_alive()

    assert observed["description"] == "committed while the other side waited"
    holder.close()


# ---------------------------------------------------------------------------
# 4. Duplicate operations and race conditions
# ---------------------------------------------------------------------------
def test_duplicate_evidence_race_leaves_exactly_one_row(pg_engine: Engine, clean_db: None) -> None:
    """Two identical uploads arrive at the same instant.

    The service's pre-check (`select existing_id`) cannot stop this: both sides read
    "no existing row" before either commits. The UNIQUE(project_id, checksum) constraint
    is what actually enforces it, and the loser gets an IntegrityError - never a
    duplicate row.
    """
    user_id, project_id = _seed(pg_engine)
    barrier = threading.Barrier(2)
    checksum = "a" * 64

    def _insert(key: str) -> str:
        with _session(pg_engine) as session:
            barrier.wait(timeout=10)
            session.add(_evidence(project_id, user_id, key=key, checksum=checksum))
            session.commit()
            return key

    results = _run_two(
        [
            lambda: _insert("evidence/1/first.csv"),
            lambda: _insert("evidence/1/second.csv"),
        ]
    )

    successes = [r for r in results if isinstance(r, str)]
    failures = [r for r in results if isinstance(r, IntegrityError)]
    assert len(successes) == 1, results
    assert len(failures) == 1, results

    with _session(pg_engine) as session:
        count = session.execute(
            text("select count(*) from evidence where project_id = :p and checksum = :c"),
            {"p": project_id, "c": checksum},
        ).scalar_one()
    assert count == 1


def test_duplicate_storage_key_is_rejected_even_for_different_bytes(
    pg_engine: Engine, clean_db: None
) -> None:
    """`storage_key` is UNIQUE on its own: one object can back only one row."""
    user_id, project_id = _seed(pg_engine)

    with _session(pg_engine) as session:
        session.add(
            _evidence(project_id, user_id, key="evidence/1/shared.csv", checksum="b" * 64)
        )
        session.commit()

    with _session(pg_engine) as session:
        session.add(
            _evidence(project_id, user_id, key="evidence/1/shared.csv", checksum="c" * 64)
        )
        with pytest.raises(IntegrityError):
            session.commit()


def test_duplicate_project_name_race_creates_one_project(pg_engine: Engine, clean_db: None) -> None:
    """Two people create a project with the same name at once: one 409, one row."""
    user_id, _ = _seed(pg_engine)
    barrier = threading.Barrier(2)

    def _create() -> int:
        with _session(pg_engine) as session:
            actor = session.get(User, user_id)
            assert actor is not None
            barrier.wait(timeout=10)
            payload = ProjectCreate(
                project_name="Same name race",
                source_environment="On-Premises Linux Server",
                target_environment="AWS EC2",
                application_name="race3.example.com",
                database_type="PostgreSQL",
            )
            return project_service.create_project(session, payload, actor).id

    results = _run_two([_create, _create])

    created = [r for r in results if isinstance(r, int)]
    conflicts = [r for r in results if type(r).__name__ == "ConflictError"]
    assert len(created) == 1, results
    assert len(conflicts) == 1, results

    with _session(pg_engine) as session:
        count = session.execute(
            text("select count(*) from migration_projects where project_name = 'Same name race'")
        ).scalar_one()
    assert count == 1


# ---------------------------------------------------------------------------
# 5. Rollback, and locks in two different orders
# ---------------------------------------------------------------------------
def test_rollback_in_one_session_discards_only_its_own_work(pg_engine: Engine, clean_db: None) -> None:
    """Two sessions write at the same time; one rolls back, one commits.

    The failing session inserts a NEW row rather than updating the row the other session
    updates. That is not a detail: an UPDATE holds a row lock until commit, so the
    second session would simply wait - the test would measure lock contention instead of
    rollback isolation (the first version of this test hung for exactly that reason).
    """
    user_id, project_id = _seed(pg_engine)

    failing = _session(pg_engine)
    try:
        failing.add(
            MigrationProject(
                project_name="Rolled back project",
                source_environment="On-Premises Linux Server",
                target_environment="AWS EC2",
                database_type="PostgreSQL",
                owner_id=user_id,
            )
        )
        failing.flush()

        with _session(pg_engine) as other:
            other_project = other.get(MigrationProject, project_id)
            assert other_project is not None
            other_project.description = "this must survive"
            other.commit()

        failing.rollback()
    finally:
        failing.close()

    with _session(pg_engine) as session:
        final = session.execute(
            text("select description from migration_projects where id = :id"), {"id": project_id}
        ).scalar_one()
        rolled_back = session.execute(
            text("select count(*) from migration_projects where project_name = 'Rolled back project'")
        ).scalar_one()

    assert final == "this must survive"
    assert rolled_back == 0


def test_lock_still_available_after_a_rolled_back_holder(pg_engine: Engine, clean_db: None) -> None:
    _, project_id = _seed(pg_engine)

    with _session(pg_engine) as first:
        first.execute(
            text("select id from migration_projects where id = :id for update"), {"id": project_id}
        )
        first.rollback()  # releases the lock

    with _session(pg_engine) as second:
        locked = second.execute(
            text("select id from migration_projects where id = :id for update nowait"),
            {"id": project_id},
        ).scalar_one()
        assert locked == project_id
        second.rollback()


def test_two_sessions_locking_rows_in_the_same_order_do_not_deadlock(
    pg_engine: Engine, clean_db: None
) -> None:
    """The rule this codebase follows: always touch rows in a stable order."""
    user_id, first_id = _seed(pg_engine)
    with _session(pg_engine) as session:
        second = MigrationProject(
            project_name="Second lock target",
            source_environment="On-Premises Linux Server",
            target_environment="AWS EC2",
            database_type="PostgreSQL",
            owner_id=user_id,
        )
        session.add(second)
        session.commit()
        second_id = second.id

    barrier = threading.Barrier(2)

    def _lock_both() -> str:
        with _session(pg_engine) as session:
            # Both sides start together, then take the two locks in the same order.
            # (Waiting at the barrier *after* the first lock would make the second
            # thread block on that lock and never reach the barrier - a deadlock the
            # test created itself.)
            barrier.wait(timeout=10)
            session.execute(
                text("select id from migration_projects where id = :id for update"), {"id": first_id}
            )
            session.execute(
                text("select id from migration_projects where id = :id for update"), {"id": second_id}
            )
            session.commit()
            return "ok"

    results = _run_two([_lock_both, _lock_both])
    assert results == ["ok", "ok"], results


def test_locks_taken_in_opposite_order_raise_a_deadlock_error(
    pg_engine: Engine, clean_db: None
) -> None:
    """Proof that PostgreSQL *is* detecting deadlocks here.

    Without this, the previous test could pass for the wrong reason (no real locking).
    One transaction is chosen as the deadlock victim and receives an error; the other
    completes once the victim's transaction is rolled back.
    """
    user_id, first_id = _seed(pg_engine)
    with _session(pg_engine) as session:
        second = MigrationProject(
            project_name="Deadlock target",
            source_environment="On-Premises Linux Server",
            target_environment="AWS EC2",
            database_type="PostgreSQL",
            owner_id=user_id,
        )
        session.add(second)
        session.commit()
        second_id = second.id

    a_locked_first = threading.Event()
    b_locked_second = threading.Event()

    def _worker(first: int, second: int, signal: threading.Event, wait_for: threading.Event) -> str:
        with _session(pg_engine) as session:
            try:
                session.execute(
                    text("select id from migration_projects where id = :id for update"),
                    {"id": first},
                )
                signal.set()
                wait_for.wait(timeout=10)
                session.execute(
                    text("select id from migration_projects where id = :id for update"),
                    {"id": second},
                )
                session.commit()
                return "committed"
            except DBAPIError as exc:
                session.rollback()
                return f"deadlock:{exc.__class__.__name__}"

    results = _run_two(
        [
            lambda: _worker(first_id, second_id, a_locked_first, b_locked_second),
            lambda: _worker(second_id, first_id, b_locked_second, a_locked_first),
        ],
        timeout=30.0,
    )

    statuses = sorted(str(r) for r in results)
    assert any(status.startswith("deadlock:") for status in statuses), statuses
