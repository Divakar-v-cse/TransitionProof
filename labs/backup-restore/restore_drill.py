#!/usr/bin/env python3
"""Restore a backup into a fresh directory and verify the restore (the "restore drill").

Safety rules built into the tool, because a restore is the one operation that can destroy
data when pointed at the wrong place:

* The target must not exist, or must be an empty directory. There is no --force. To restore
  again, choose a new target (or empty one first) - this tool will never overwrite an
  existing file.
* Only files listed in the backup's manifest are copied, so a stray file in the backup
  folder cannot spread.
* After copying, the restored tree is verified exactly like the backup: SHA-256 per file,
  SQLite integrity_check, row counts per table, Alembic revision.

Usage:
    python restore_drill.py --backup <backup-dir> --target <new-or-empty-dir>
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_backup import MANIFEST, verify


def restore(backup: Path, target: Path) -> list[str]:
    if not (backup / MANIFEST).is_file():
        return [f"{backup} is not a backup directory (no {MANIFEST})"]
    if target.exists():
        if not target.is_dir():
            return [f"target exists and is not a directory: {target}"]
        if any(target.iterdir()):
            return [f"refusing to restore into a non-empty directory: {target}"]
    manifest = json.loads((backup / MANIFEST).read_text(encoding="utf-8"))
    target.mkdir(parents=True, exist_ok=True)
    for entry in manifest.get("files", []):
        relative = Path(entry["path"])
        # Defence in depth: a manifest is data, never a path to somewhere outside target.
        if relative.is_absolute() or ".." in relative.parts:
            return [f"unsafe path in manifest: {entry['path']}"]
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(backup / relative, destination)
    shutil.copy2(backup / MANIFEST, target / MANIFEST)
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Restore a backup into a fresh directory")
    parser.add_argument("--backup", required=True, type=Path)
    parser.add_argument("--target", required=True, type=Path)
    args = parser.parse_args(argv)

    problems = restore(args.backup, args.target)
    if problems:
        print("RESTORE REFUSED")
        for problem in problems:
            print(f"  - {problem}")
        return 2

    manifest = json.loads((args.target / MANIFEST).read_text(encoding="utf-8"))
    problems = verify(args.target)
    if problems:
        print("RESTORE VERIFICATION FAILED")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(
        f"RESTORE OK: {len(manifest.get('files', []))} file(s) restored to {args.target.as_posix()}; "
        f"sha256, sqlite integrity and row counts verified"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
