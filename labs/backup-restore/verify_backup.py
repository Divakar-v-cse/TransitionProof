#!/usr/bin/env python3
"""Verify a backup produced by backup.py against its manifest.

Checks, for every file in manifest.json: it exists, its size matches, its SHA-256 matches.
For the SQLite snapshot: PRAGMA integrity_check returns "ok", every table's row count
matches the manifest, and the Alembic revision matches when one was recorded.

A backup that has not been verified is only a copy. Exit code 0 = verified, 1 = problems.

Usage:
    python verify_backup.py --backup <backup-dir>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

MANIFEST = "manifest.json"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify(backup: Path) -> list[str]:
    problems: list[str] = []
    manifest_path = backup / MANIFEST
    if not manifest_path.is_file():
        return [f"missing {MANIFEST} in {backup}"]
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return [f"{MANIFEST} is not valid JSON: {exc}"]

    for entry in manifest.get("files", []):
        path = backup / entry["path"]
        if not path.is_file():
            problems.append(f"missing file: {entry['path']}")
            continue
        if path.stat().st_size != entry["size"]:
            problems.append(f"size changed: {entry['path']}")
        elif sha256_file(path) != entry["sha256"]:
            problems.append(f"sha256 mismatch: {entry['path']}")

    sqlite_info = manifest.get("sqlite")
    if sqlite_info:
        db_path = backup / sqlite_info["file"]
        if not db_path.is_file():
            problems.append(f"missing database: {sqlite_info['file']}")
        else:
            uri = f"{db_path.resolve().as_uri()}?mode=ro"
            try:
                conn = sqlite3.connect(uri, uri=True)
                try:
                    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
                    if integrity != "ok":
                        problems.append(f"sqlite integrity_check returned: {integrity}")
                    for table, expected in sqlite_info.get("tables", {}).items():
                        quoted = table.replace('"', '""')
                        actual = conn.execute(f'SELECT COUNT(*) FROM "{quoted}"').fetchone()[0]
                        if actual != expected:
                            problems.append(f"row count changed in {table}: {actual} != {expected}")
                    revision = sqlite_info.get("revision")
                    if revision is not None:
                        row = conn.execute(
                            "SELECT version_num FROM alembic_version LIMIT 1"
                        ).fetchone()
                        if not row or row[0] != revision:
                            problems.append("alembic revision changed")
                finally:
                    conn.close()
            except sqlite3.DatabaseError as exc:
                problems.append(f"sqlite cannot read {sqlite_info['file']}: {exc}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify a backup against its manifest")
    parser.add_argument("--backup", required=True, type=Path)
    args = parser.parse_args(argv)

    problems = verify(args.backup)
    manifest = json.loads((args.backup / MANIFEST).read_text(encoding="utf-8"))
    if problems:
        print(f"VERIFY FAILED: {len(problems)} problem(s)")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(
        f"VERIFY OK: {len(manifest.get('files', []))} file(s), sha256 match, "
        f"sqlite integrity ok, row counts match"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
