#!/usr/bin/env python3
"""TransitionProof Infrastructure Lab - consistent local backup of application data.

What it protects
----------------
A source directory that holds the application's SQLite database (``app.db``) and the
uploaded evidence directory (``evidence/``, or anything else beside the database).

Guarantees
----------
* The source is opened read-only. Nothing in it is modified.
* ``app.db`` is copied with SQLite's online backup API, so a write in progress cannot
  produce a torn copy (a plain file copy can).
* Every archived file is recorded in ``manifest.json`` with its size and SHA-256, and the
  database is checked with ``PRAGMA integrity_check`` plus a row count per table.
* An existing backup directory is never overwritten. The destination name carries a UTC
  timestamp; a collision is an error, not a silent merge.

Usage:
    python backup.py --source <app-data-dir> --dest <backup-root> [--name manual]

Only the Python standard library is used, so it runs the same on Linux, macOS and Windows.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

MANIFEST = "manifest.json"
DB_NAME = "app.db"
# SQLite side files are part of the live database, not independent files to copy.
SKIP_NAMES = {DB_NAME, f"{DB_NAME}-wal", f"{DB_NAME}-shm", f"{DB_NAME}-journal"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def snapshot_sqlite(source_db: Path, target_db: Path) -> dict[str, object]:
    """Copy a live SQLite database atomically and describe what was copied."""
    uri = f"{source_db.resolve().as_uri()}?mode=ro"
    source = sqlite3.connect(uri, uri=True)
    try:
        target = sqlite3.connect(target_db)
        try:
            source.backup(target)
            integrity = target.execute("PRAGMA integrity_check").fetchone()[0]
            names = [
                row[0]
                for row in target.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' "
                    "AND name NOT LIKE 'sqlite_%' ORDER BY name"
                )
            ]
            tables: dict[str, int] = {}
            for name in names:
                quoted = name.replace('"', '""')
                tables[name] = target.execute(f'SELECT COUNT(*) FROM "{quoted}"').fetchone()[0]
            revision = None
            if "alembic_version" in tables:
                row = target.execute("SELECT version_num FROM alembic_version LIMIT 1").fetchone()
                revision = row[0] if row else None
        finally:
            target.close()
    finally:
        source.close()
    return {"integrity": integrity, "tables": tables, "revision": revision}


def create_backup(source: Path, dest: Path, name: str) -> Path:
    if not source.is_dir():
        raise SystemExit(f"source directory not found: {source}")
    dest.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = dest / f"backup-{stamp}-{name}"
    if target.exists():
        raise SystemExit(f"refusing to overwrite an existing backup: {target}")
    target.mkdir(parents=False)

    entries: list[dict[str, object]] = []
    for path in sorted(source.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(source)
        if len(relative.parts) == 1 and relative.name in SKIP_NAMES:
            continue
        out = target / relative
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, out)
        entries.append({"path": relative.as_posix(), "size": out.stat().st_size,
                        "sha256": sha256_file(out)})

    sqlite_info: dict[str, object] | None = None
    source_db = source / DB_NAME
    if source_db.is_file():
        # snapshot_sqlite reports what it wrote (integrity, row counts, revision) - the
        # values a restore has to reproduce, so they go into the manifest as-is.
        snapshot = snapshot_sqlite(source_db, target / DB_NAME)
        out_db = target / DB_NAME
        entries.append({"path": DB_NAME, "size": out_db.stat().st_size,
                        "sha256": sha256_file(out_db)})
        sqlite_info = {"file": DB_NAME, **snapshot}

    manifest = {
        "format": 1,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "name": name,
        "source": source.name,
        "files": entries,
        "sqlite": sqlite_info,
    }
    (target / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Back up TransitionProof application data")
    parser.add_argument("--source", required=True, type=Path, help="directory with app.db/evidence")
    parser.add_argument("--dest", required=True, type=Path, help="directory that holds backups")
    parser.add_argument("--name", default="manual", help="label placed in the backup folder name")
    args = parser.parse_args(argv)

    target = create_backup(args.source, args.dest, args.name)
    manifest = json.loads((target / MANIFEST).read_text(encoding="utf-8"))
    readable = target.as_posix()
    print(f"backup written: {readable}")
    print(f"files: {len(manifest['files'])}  sqlite: {manifest['sqlite']}")
    print(f"next: python verify_backup.py --backup {readable}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
