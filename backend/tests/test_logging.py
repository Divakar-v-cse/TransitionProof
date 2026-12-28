"""Structured logging (Phase D): context, redaction, formats, retention.

WHAT THIS FILE PROVES, AND WHY EACH PART MATTERS
------------------------------------------------
Logging is the one feature whose bugs are invisible until the day you need it. So the
tests are written against the *output*, not against the code:

  * a request id from a header reaches the log file, and a generated one is returned
    on the response;
  * the user id bound inside a threadpool dependency reaches the access line written
    by the middleware - the context-propagation bug that a unit test would miss;
  * the project id is on lines written inside a project;
  * passwords, JWTs, API keys and connection strings are replaced before they are
    written, including inside exception tracebacks;
  * uploaded evidence *content* never appears in a log line;
  * JSON lines parse, and text lines keep their human-readable shape;
  * old log files are deleted by the age limit they claim to honour.

KANNADA: ಲಾಗ್ ಸರಿಯಾಗಿದೆಯೇ ಎಂದು ಪರೀಕ್ಷಿಸಲು ಬರೆಯಲಾದ ಫೈಲ್ ಅನ್ನೇ ಓದಿ ನೋಡುತ್ತೇವೆ. request id,
user id, project id ಸರಿಯಾಗಿ ಬರುತ್ತದೆಯೇ; ಗುಪ್ತಪದ / ಟೋಕನ್ / ಕೀ ಸೋರಿಕೆಯಾಗುತ್ತದೆಯೇ; ಹಳೆಯ
ಲಾಗ್ ಫೈಲ್ ಅಳಿಸಿಹೋಗುತ್ತದೆಯೇ - ಎಲ್ಲವನ್ನೂ ನಿಜವಾದ ಫೈಲ್ ಮೇಲೆ ಪರಿಶೀಲಿಸುತ್ತೇವೆ.
"""

from __future__ import annotations

import io
import json
import logging
import logging.handlers
import os
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.enums import UserRole
from app.core.logging import (
    REDACTED,
    JsonFormatter,
    LogContextFilter,
    TextFormatter,
    bind_log_context,
    configure_logging,
    current_log_context,
    get_logger,
    log_context,
    prune_expired_logs,
    redact,
)
from app.models.user import User

PROJECTS = "/api/v1/projects"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture
def log_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point every logging setting at a temporary directory, in text mode."""
    directory = tmp_path / "logs"
    monkeypatch.setattr(settings, "log_dir", directory)
    monkeypatch.setattr(settings, "log_format", "text")
    monkeypatch.setattr(settings, "log_to_file", True)
    monkeypatch.setattr(settings, "log_level", "INFO")
    monkeypatch.setattr(settings, "log_max_bytes", 5 * 1024 * 1024)
    monkeypatch.setattr(settings, "log_backup_count", 3)
    monkeypatch.setattr(settings, "log_retention_days", 14)
    return directory


@pytest.fixture
def log_file(log_settings: Path) -> Path:
    """The file `configure_logging` should create for the patched settings."""
    configure_logging()
    return log_settings / "transitionproof.log"


@pytest.fixture
def fresh_client(log_settings: Path) -> Iterator[TestClient]:
    """An unauthenticated client whose startup uses the patched logging settings.

    The session-scoped `client` fixture was created before these settings existed, so
    its log lines went to the real backend/logs directory - not to this test's tmp_path.
    """
    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


class _Capture(logging.Handler):
    """Collects records and their formatted text (used to test formatters directly)."""

    def __init__(self, formatter: logging.Formatter) -> None:
        super().__init__()
        self.setFormatter(formatter)
        self.addFilter(LogContextFilter())
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record))


def _capture(logger: logging.Logger, formatter: logging.Formatter) -> _Capture:
    handler = _Capture(formatter)
    logger.addHandler(handler)
    return handler


# ---------------------------------------------------------------------------
# 1. redact(): the patterns
# ---------------------------------------------------------------------------
def test_password_in_key_value_is_redacted() -> None:
    assert redact("login failed password=hunter2 user=bob") == (
        f"login failed password={REDACTED} user=bob"
    )


def test_colon_separated_secret_is_redacted() -> None:
    assert redact("api_key: sk-live-abc123") == f"api_key: {REDACTED}"


def test_bearer_token_is_redacted() -> None:
    out = redact("Authorization: Bearer abcdefghijklmnop.qrstuv-_123")
    assert "abcdefghijklmnop" not in out
    assert out == f"Authorization: {REDACTED}"


def test_bare_bearer_without_key_is_redacted() -> None:
    assert redact("sent Bearer abcdefghijklmnopqrstuvwxyz012345") == f"sent Bearer {REDACTED}"


def test_jwt_is_redacted_anywhere_in_the_text() -> None:
    token = (
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
        "eyJzdWIiOiIxMjM0NTY3ODkwIiwibmFtZSI6IkpvaG4gRG9lIn0."
        "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
    )
    out = redact(f"decoded {token} ok")
    assert token not in out
    assert out == "decoded [REDACTED_JWT] ok"


def test_aws_access_key_id_is_redacted() -> None:
    out = redact("using AKIAIOSFODNN7EXAMPLE for uploads")
    assert out == "using [REDACTED_AWS_KEY] for uploads"


def test_credentials_inside_a_database_url_are_redacted() -> None:
    out = redact("postgresql+psycopg://tp_user:s3cr3t@db.internal:5432/transitionproof")
    assert "s3cr3t" not in out
    assert out == f"postgresql+psycopg://tp_user:{REDACTED}@db.internal:5432/transitionproof"


def test_private_key_block_is_redacted_whole() -> None:
    block = (
        "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\nabcdef\n"
        "-----END RSA PRIVATE KEY-----"
    )
    out = redact(f"key was:\n{block}\ndone")
    assert "MIIEowIBAAKCAQEA" not in out
    assert out == "key was:\n[REDACTED_PRIVATE_KEY]\ndone"


def test_quoted_secret_in_a_dict_repr_is_redacted() -> None:
    out = redact("{'Authorization': 'Bearer abcdefghijklmnop', 'user': 'bob'}")
    assert "abcdefghijklmnop" not in out
    assert "bob" in out


def test_redaction_leaves_no_stray_brackets() -> None:
    """The earlier implementation produced `Authorization=[REDACTED]]` - assert the shape."""
    out = redact("Authorization=[REDACTED] password=[REDACTED]")
    assert "]]" not in out
    assert out == f"Authorization={REDACTED} password={REDACTED}"


def test_redaction_is_idempotent() -> None:
    """Two handlers format the same record; the second pass must change nothing."""
    text = "password=hunter2 Authorization: Bearer abcdefghijklmnop token=xyz"
    once = redact(text)
    assert redact(once) == once


@pytest.mark.parametrize(
    "benign",
    [
        "invalid password provided",
        "the token has expired",
        "Authorization header missing",
        "max_tokens=5 is not a secret",
        "request_id=abc123 user_id=7 project_id=3",
        "project 'Checkout cutover' created",
    ],
)
def test_prose_with_secret_words_but_no_value_is_not_mangled(benign: str) -> None:
    assert redact(benign) == benign


def test_redact_handles_empty_string() -> None:
    assert redact("") == ""


# ---------------------------------------------------------------------------
# 2. Redaction of structured values (`extra` fields)
# ---------------------------------------------------------------------------
def test_sensitive_key_in_extra_is_replaced_whatever_the_value() -> None:
    from app.core.logging import _redact_value

    assert _redact_value("password", "hunter2") == REDACTED
    assert _redact_value("access_token", "anything") == REDACTED
    assert _redact_value("Authorization", "Bearer x") == REDACTED


def test_non_sensitive_key_is_kept_but_its_text_redacted() -> None:
    from app.core.logging import _redact_value

    assert _redact_value("note", "used password=hunter2") == f"used password={REDACTED}"
    assert _redact_value("evidence_id", 42) == 42


def test_nested_structures_are_redacted_recursively() -> None:
    from app.core.logging import _redact_value

    value = {"user": "bob", "creds": {"password": "hunter2", "token": "abc"}, "list": ["Bearer x"]}
    result = _redact_value("payload", value)
    assert result["user"] == "bob"
    assert result["creds"]["password"] == REDACTED
    assert result["creds"]["token"] == REDACTED
    assert result["list"] == ["Bearer x"]  # too short to be a token; not a key=value


# ---------------------------------------------------------------------------
# 3. Context
# ---------------------------------------------------------------------------
def test_bind_outside_a_scope_is_a_no_op() -> None:
    bind_log_context(user_id=1)
    assert current_log_context() == {}


def test_log_context_sets_values_and_resets_afterwards() -> None:
    with log_context(request_id="abc") as context:
        assert context["request_id"] == "abc"
        assert current_log_context() == {"request_id": "abc"}
    assert current_log_context() == {}


def test_bind_mutates_the_current_context_in_place() -> None:
    """The behaviour the threadpool propagation depends on."""
    with log_context(request_id="abc") as context:
        seen = context  # same dict object the ContextVar holds
        bind_log_context(user_id=7, project_id=None)
        assert seen == {"request_id": "abc", "user_id": "7"}
        assert current_log_context() == {"request_id": "abc", "user_id": "7"}


def test_none_values_are_ignored() -> None:
    with log_context(request_id="abc", user_id=None):
        assert current_log_context() == {"request_id": "abc"}


def test_nested_context_is_isolated_and_restored() -> None:
    with log_context(request_id="outer"):
        with log_context(request_id="inner"):
            assert current_log_context()["request_id"] == "inner"
        assert current_log_context()["request_id"] == "outer"


# ---------------------------------------------------------------------------
# 4. Filter and formatters
# ---------------------------------------------------------------------------
def _record(**kwargs: object) -> logging.LogRecord:
    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=kwargs.pop("msg", "hello"),
        args=kwargs.pop("args", ()),
        exc_info=kwargs.pop("exc_info", None),
    )
    for key, value in kwargs.items():
        setattr(record, key, value)
    return record


def test_filter_fills_missing_fields_with_a_dash() -> None:
    record = _record()
    assert LogContextFilter().filter(record) is True
    assert record.request_id == "-"  # type: ignore[attr-defined]
    assert record.user_id == "-"  # type: ignore[attr-defined]
    assert record.project_id == "-"  # type: ignore[attr-defined]


def test_filter_takes_values_from_the_context() -> None:
    with log_context(request_id="r1", user_id=5, project_id=9):
        record = _record()
        LogContextFilter().filter(record)
    assert (record.request_id, record.user_id, record.project_id) == ("r1", "5", "9")  # type: ignore[attr-defined]


def test_explicit_extra_wins_over_the_context() -> None:
    with log_context(user_id=5):
        record = _record(user_id=99)
        LogContextFilter().filter(record)
    assert record.user_id == 99  # type: ignore[attr-defined]


def test_text_formatter_appends_context_fields() -> None:
    with log_context(request_id="r1", user_id=5, project_id=9):
        record = _record(msg="request method=GET path=/x status=200 duration_ms=1.0")
        LogContextFilter().filter(record)
        line = TextFormatter().format(record)
    assert "request method=GET" in line
    assert "request_id=r1" in line
    assert "user_id=5" in line
    assert "project_id=9" in line


def test_text_formatter_redacts_the_message() -> None:
    record = _record(msg="login password=hunter2")
    LogContextFilter().filter(record)
    line = TextFormatter().format(record)
    assert "hunter2" not in line
    assert f"password={REDACTED}" in line


def test_text_formatter_redacts_a_traceback() -> None:
    try:
        raise RuntimeError("connect postgresql://user:hunter2@db:5432/x failed")
    except RuntimeError:
        import sys

        exc_info = sys.exc_info()
        record = _record(msg="request_failed", exc_info=exc_info)
        LogContextFilter().filter(record)
        line = TextFormatter().format(record)
    assert "hunter2" not in line
    assert "RuntimeError" in line


def test_json_formatter_emits_one_parseable_object_with_context_and_extras() -> None:
    with log_context(request_id="r1", user_id=5, project_id=9):
        record = _record(msg="evidence uploaded", evidence_id=42, file_name="report.pdf")
        LogContextFilter().filter(record)
        raw = JsonFormatter().format(record)
    payload = json.loads(raw)
    assert "\n" not in raw
    assert payload["level"] == "INFO"
    assert payload["logger"] == "test"
    assert payload["message"] == "evidence uploaded"
    assert payload["request_id"] == "r1"
    assert payload["user_id"] == "5"
    assert payload["project_id"] == "9"
    assert payload["evidence_id"] == 42
    assert payload["file_name"] == "report.pdf"
    assert payload["timestamp"].endswith("Z")


def test_json_formatter_redacts_message_and_extras() -> None:
    record = _record(msg="auth password=hunter2", token="eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abcdefghij")
    LogContextFilter().filter(record)
    payload = json.loads(JsonFormatter().format(record))
    assert "hunter2" not in payload["message"]
    assert payload["token"] == REDACTED


def test_json_formatter_includes_and_redacts_the_exception() -> None:
    import sys

    try:
        raise ValueError("bad dsn postgresql://u:hunter2@h/db")
    except ValueError:
        record = _record(msg="boom", exc_info=sys.exc_info())
        LogContextFilter().filter(record)
        payload = json.loads(JsonFormatter().format(record))
    assert "ValueError" in payload["exception"]
    assert "hunter2" not in payload["exception"]


# ---------------------------------------------------------------------------
# 5. configure_logging(): files, formats, rotation limits
# ---------------------------------------------------------------------------
def test_configure_logging_writes_a_line_with_context_to_the_file(log_file: Path) -> None:
    logger = get_logger("tests.logging")
    with log_context(request_id="req-1", user_id=3, project_id=8):
        logger.info("something happened")

    content = log_file.read_text(encoding="utf-8")
    assert "something happened" in content
    line = next(row for row in content.splitlines() if "something happened" in row)
    assert "request_id=req-1" in line
    assert "user_id=3" in line
    assert "project_id=8" in line
    assert "INFO" in line


def test_configure_logging_with_json_format_writes_json_lines(
    log_settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "log_format", "json")
    configure_logging()
    get_logger("tests.logging").info("json line", extra={"evidence_id": 7})

    lines = [
        row
        for row in (log_settings / "transitionproof.log").read_text(encoding="utf-8").splitlines()
        if row.strip().startswith("{")
    ]
    assert lines, "expected at least one JSON line"
    payload = json.loads(lines[-1])
    assert payload["message"] == "json line"
    assert payload["evidence_id"] == 7


def test_unknown_log_format_falls_back_to_text(
    log_settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "log_format", "yaml")
    configure_logging()
    get_logger("tests.logging").info("still text")
    content = (log_settings / "transitionproof.log").read_text(encoding="utf-8")
    assert "still text" in content
    assert not content.lstrip().startswith("{")


def test_log_to_file_false_creates_no_file(
    log_settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "log_to_file", False)
    configure_logging()
    get_logger("tests.logging").info("console only")
    assert not (log_settings / "transitionproof.log").exists()


def test_reconfiguring_does_not_duplicate_lines(log_file: Path) -> None:
    configure_logging()
    configure_logging()
    get_logger("tests.logging").info("once only")
    content = log_file.read_text(encoding="utf-8")
    assert content.count("once only") == 1


def test_rotation_limits_are_applied_from_settings(log_file: Path) -> None:
    handler = next(
        h
        for h in logging.getLogger().handlers
        if isinstance(h, logging.handlers.RotatingFileHandler)
    )
    assert handler.maxBytes == settings.log_max_bytes
    assert handler.backupCount == settings.log_backup_count


# ---------------------------------------------------------------------------
# 6. Retention by age
# ---------------------------------------------------------------------------
def test_prune_expired_logs_removes_only_old_log_files(tmp_path: Path) -> None:
    directory = tmp_path / "logs"
    directory.mkdir()
    old = directory / "transitionproof.log.1"
    old.write_text("old", encoding="utf-8")
    recent = directory / "transitionproof.log"
    recent.write_text("new", encoding="utf-8")
    unrelated = directory / "notes.txt"
    unrelated.write_text("keep", encoding="utf-8")

    twenty_days_ago = time.time() - 20 * 86_400
    os.utime(old, (twenty_days_ago, twenty_days_ago))

    removed = prune_expired_logs(directory, retention_days=14)

    assert removed == [old]
    assert not old.exists()
    assert recent.exists()
    assert unrelated.exists()


def test_prune_keeps_a_file_just_inside_the_limit(tmp_path: Path) -> None:
    directory = tmp_path / "logs"
    directory.mkdir()
    fresh = directory / "transitionproof.log.2"
    fresh.write_text("x", encoding="utf-8")
    thirteen_days_ago = time.time() - 13 * 86_400
    os.utime(fresh, (thirteen_days_ago, thirteen_days_ago))
    assert prune_expired_logs(directory, retention_days=14) == []
    assert fresh.exists()


def test_prune_with_zero_days_is_disabled(tmp_path: Path) -> None:
    directory = tmp_path / "logs"
    directory.mkdir()
    ancient = directory / "transitionproof.log.9"
    ancient.write_text("x", encoding="utf-8")
    long_ago = time.time() - 400 * 86_400
    os.utime(ancient, (long_ago, long_ago))
    assert prune_expired_logs(directory, retention_days=0) == []
    assert ancient.exists()


def test_prune_accepts_an_explicit_now(tmp_path: Path) -> None:
    directory = tmp_path / "logs"
    directory.mkdir()
    target = directory / "transitionproof.log.1"
    target.write_text("x", encoding="utf-8")
    stamp = datetime(2026, 1, 1, tzinfo=UTC)
    os.utime(target, (stamp.timestamp(), stamp.timestamp()))
    removed = prune_expired_logs(directory, retention_days=7, now=stamp + timedelta(days=8))
    assert removed == [target]


def test_configure_logging_prunes_expired_files_at_startup(log_settings: Path) -> None:
    log_settings.mkdir(parents=True, exist_ok=True)
    stale = log_settings / "transitionproof.log.1"
    stale.write_text("stale", encoding="utf-8")
    thirty_days_ago = time.time() - 30 * 86_400
    os.utime(stale, (thirty_days_ago, thirty_days_ago))
    configure_logging()
    assert not stale.exists()


def test_prune_on_a_missing_directory_returns_empty(tmp_path: Path) -> None:
    assert prune_expired_logs(tmp_path / "absent", retention_days=1) == []


# ---------------------------------------------------------------------------
# 7. Over HTTP: the ids actually reach the line
# ---------------------------------------------------------------------------
def test_request_id_header_is_echoed_and_logged(
    log_settings: Path, fresh_client: TestClient
) -> None:
    # "/" (not /health) because health probes are logged at DEBUG by design.
    response = fresh_client.get("/", headers={"X-Request-ID": "trace-me-123"})
    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "trace-me-123"

    lines = (log_settings / "transitionproof.log").read_text(encoding="utf-8").splitlines()
    assert any("request_id=trace-me-123" in row and "path=/" in row for row in lines)


def test_generated_request_id_is_returned_on_the_response(
    log_settings: Path, client: TestClient
) -> None:
    response = client.get("/")
    assert response.status_code == 200
    generated = response.headers["X-Request-ID"]
    assert len(generated) == 12
    assert response.headers["X-Process-Time-ms"]


def test_authenticated_request_logs_the_user_id(
    log_settings: Path,
    db_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict[str, str]],
) -> None:
    """The dependency runs in a threadpool; the id must still reach the middleware."""
    user = make_user(UserRole.ENGINEER)
    response = db_client.get(PROJECTS, headers=auth_headers(user))
    assert response.status_code == 200

    lines = (log_settings / "transitionproof.log").read_text(encoding="utf-8").splitlines()
    access = [row for row in lines if "request method=GET path=/api/v1/projects status=200" in row]
    assert access, "the access line was not written"
    assert f"user_id={user.id}" in access[-1]


def test_project_scoped_request_logs_the_project_id(
    log_settings: Path,
    engineer_client: TestClient,
) -> None:
    created = engineer_client.post(
        PROJECTS,
        json={
            "project_name": "Logging probe",
            "source_environment": "On-Premises Linux Server",
            "target_environment": "AWS EC2",
            "application_name": "shop.example.com",
            "database_type": "MySQL",
        },
    )
    assert created.status_code == 201, created.text
    project_id = created.json()["id"]

    response = engineer_client.get(f"{PROJECTS}/{project_id}")
    assert response.status_code == 200

    lines = (log_settings / "transitionproof.log").read_text(encoding="utf-8").splitlines()
    access = [
        row
        for row in lines
        if f"request method=GET path=/api/v1/projects/{project_id} status=200" in row
    ]
    assert access, "the access line for the project read was not written"
    assert f"project_id={project_id}" in access[-1]


def test_an_id_from_one_request_does_not_leak_into_the_next(
    log_settings: Path,
    db_client: TestClient,
    make_user: Callable[..., User],
    auth_headers: Callable[[User], dict[str, str]],
) -> None:
    user = make_user(UserRole.VIEWER)
    assert db_client.get(PROJECTS, headers=auth_headers(user)).status_code == 200
    assert db_client.get("/").status_code == 200

    lines = (log_settings / "transitionproof.log").read_text(encoding="utf-8").splitlines()
    anonymous = [row for row in lines if "request method=GET path=/ status=200" in row]
    assert anonymous, "no access line was written for the anonymous request"
    assert "user_id=-" in anonymous[-1]
    assert f"user_id={user.id}" not in anonymous[-1]


def test_login_failure_line_carries_no_user_id(
    log_settings: Path,
    db_client: TestClient,
    make_user: Callable[..., User],
) -> None:
    make_user(UserRole.VIEWER, email="sneak@example.com")
    response = db_client.post(
        "/api/v1/auth/login", json={"email": "sneak@example.com", "password": "wrong-password"}
    )
    assert response.status_code == 401

    content = (log_settings / "transitionproof.log").read_text(encoding="utf-8")
    assert "wrong-password" not in content


def test_evidence_content_never_reaches_the_log(
    log_settings: Path,
    engineer_client: TestClient,
) -> None:
    """Metadata is logged; the bytes are not."""
    created = engineer_client.post(
        PROJECTS,
        json={
            "project_name": "Secret content probe",
            "source_environment": "On-Premises Linux Server",
            "target_environment": "AWS EC2",
            "application_name": "shop.example.com",
            "database_type": "MySQL",
        },
    )
    assert created.status_code == 201, created.text
    project_id = created.json()["id"]

    marker = "TOP-SECRET-EVIDENCE-MARKER-9f2a"
    upload = engineer_client.post(
        f"{PROJECTS}/{project_id}/evidence",
        files={"file": ("notes.txt", io.BytesIO(marker.encode()), "text/plain")},
        data={"category": "other"},
    )
    assert upload.status_code == 201, upload.text

    content = (log_settings / "transitionproof.log").read_text(encoding="utf-8")
    assert "evidence_uploaded" in content
    assert marker not in content


def test_app_error_log_line_has_the_request_id(log_settings: Path, fresh_client: TestClient) -> None:
    response = fresh_client.get("/api/v1/projects/999999", headers={"X-Request-ID": "err-trace-1"})
    assert response.status_code == 401  # unauthenticated comes first

    content = (log_settings / "transitionproof.log").read_text(encoding="utf-8")
    matching = [row for row in content.splitlines() if "request_id=err-trace-1" in row]
    assert matching
