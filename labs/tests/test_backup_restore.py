"""End-to-end tests for the backup / verify / restore drill.

They run the real scripts in subprocesses against a temporary SQLite database and files,
so the evidence is an executed backup and restore, not a mocked one.
"""

from __future__ import annotations

import hashlib
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "labs" / "backup-restore"


def _run(script: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPTS / script), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _make_source(tmp_path: Path) -> Path:
    source = tmp_path / "source"
    (source / "evidence" / "project-1").mkdir(parents=True)
    connection = sqlite3.connect(source / "app.db")
    connection.execute("create table alembic_version (version_num varchar(32) not null)")
    connection.execute("insert into alembic_version values ('94f0ac658d5c')")
    connection.execute("create table projects (id integer primary key, name text not null)")
    connection.executemany("insert into projects (name) values (?)", [("migration-q1",), ("dc-exit",)])
    connection.commit()
    connection.close()
    (source / "evidence" / "project-1" / "vm-info.txt").write_text("kernel 6.8\n", encoding="utf-8")
    (source / "evidence" / "project-1" / "blob.bin").write_bytes(bytes(range(256)) * 8)
    return source


def _digest_tree(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_backup_verify_and_restore_round_trip(tmp_path: Path) -> None:
    source = _make_source(tmp_path)
    before = _digest_tree(source)
    dest = tmp_path / "backups"

    backup = _run("backup.py", "--source", str(source), "--dest", str(dest), "--name", "drill")
    assert backup.returncode == 0, backup.stdout + backup.stderr
    assert "sqlite: {'file': 'app.db', 'integrity': 'ok'" in backup.stdout
    backup_dirs = sorted(dest.glob("backup-*-drill"))
    assert len(backup_dirs) == 1
    backup_dir = backup_dirs[0]
    assert (backup_dir / "manifest.json").is_file()

    # The source is read-only for the tool: byte-for-byte unchanged.
    assert _digest_tree(source) == before

    verify = _run("verify_backup.py", "--backup", str(backup_dir))
    assert verify.returncode == 0, verify.stdout + verify.stderr
    assert "VERIFY OK" in verify.stdout

    target = tmp_path / "restored"
    restore = _run("restore_drill.py", "--backup", str(backup_dir), "--target", str(target))
    assert restore.returncode == 0, restore.stdout + restore.stderr
    assert "RESTORE OK" in restore.stdout
    assert _digest_tree(target)["evidence/project-1/blob.bin"] == before["evidence/project-1/blob.bin"]

    connection = sqlite3.connect(target / "app.db")
    try:
        assert connection.execute("select count(*) from projects").fetchone()[0] == 2
        assert connection.execute("select version_num from alembic_version").fetchone()[0] == (
            "94f0ac658d5c"
        )
    finally:
        connection.close()


def test_restore_refuses_a_non_empty_target_and_changes_nothing(tmp_path: Path) -> None:
    source = _make_source(tmp_path)
    dest = tmp_path / "backups"
    assert _run("backup.py", "--source", str(source), "--dest", str(dest)).returncode == 0
    backup_dir = next(dest.glob("backup-*"))

    target = tmp_path / "occupied"
    target.mkdir()
    precious = target / "live-data.txt"
    precious.write_text("do not touch", encoding="utf-8")

    refused = _run("restore_drill.py", "--backup", str(backup_dir), "--target", str(target))
    assert refused.returncode == 2
    assert "RESTORE REFUSED" in refused.stdout
    assert precious.read_text(encoding="utf-8") == "do not touch"
    assert sorted(path.name for path in target.iterdir()) == ["live-data.txt"]


def test_verify_detects_a_tampered_backup_file(tmp_path: Path) -> None:
    source = _make_source(tmp_path)
    dest = tmp_path / "backups"
    assert _run("backup.py", "--source", str(source), "--dest", str(dest)).returncode == 0
    backup_dir = next(dest.glob("backup-*"))

    # Same length, different content: the size check passes and only SHA-256 can catch it.
    tampered = backup_dir / "evidence" / "project-1" / "vm-info.txt"
    tampered.write_text("kernel 6.9\n", encoding="utf-8")

    verify = _run("verify_backup.py", "--backup", str(backup_dir))
    assert verify.returncode == 1
    assert "VERIFY FAILED" in verify.stdout
    assert "sha256 mismatch: evidence/project-1/vm-info.txt" in verify.stdout


def test_backup_without_database_is_still_valid(tmp_path: Path) -> None:
    source = tmp_path / "files-only"
    (source / "evidence").mkdir(parents=True)
    (source / "evidence" / "note.txt").write_text("no database here\n", encoding="utf-8")
    dest = tmp_path / "backups"

    backup = _run("backup.py", "--source", str(source), "--dest", str(dest), "--name", "files")
    assert backup.returncode == 0, backup.stdout + backup.stderr
    assert "sqlite: None" in backup.stdout
    backup_dir = next(dest.glob("backup-*-files"))
    assert _run("verify_backup.py", "--backup", str(backup_dir)).returncode == 0
