"""Print the real schema and a few rows of a SQLite database - a debugging aid.

WHY THIS EXISTS
---------------
Reading the `CREATE TABLE` that the database actually holds is the fastest way to
answer "did my migration apply?". Reading the models answers "what did I intend?";
those are not the same question, and the gap between them is where every migration
bug lives.

Usage (from `backend/`, with the virtual environment active):

    python inspect_db.py                    # the development database
    python inspect_db.py _migration_test.db # a rehearsal copy

Read-only. It never writes, never migrates, never deletes.
"""

from __future__ import annotations

import sqlite3
import sys


def main() -> None:
    path = sys.argv[1] if len(sys.argv) > 1 else "transitionproof.db"
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    cursor = connection.cursor()

    print("FILE:", path)
    tables = sorted(
        row[0]
        for row in cursor.execute("select name from sqlite_master where type='table'")
    )
    print("TABLES:", tables)

    for name in ("migration_projects", "project_members"):
        row = cursor.execute(
            "select sql from sqlite_master where name = ? and type = 'table'", (name,)
        ).fetchone()
        print(f"\n-- {name} --")
        print(row[0] if row else "(table missing)")

    print(
        "\nindexes:",
        sorted(
            row[0]
            for row in cursor.execute(
                "select name from sqlite_master where type='index' and name not like 'sqlite_%'"
            )
        ),
    )
    print(
        "\nprojects:",
        cursor.execute(
            "select id, project_name, status, owner_id from migration_projects"
        ).fetchall(),
    )
    print(
        "members:",
        cursor.execute(
            "select project_id, user_id from project_members"
        ).fetchall(),
    )
    connection.close()


if __name__ == "__main__":
    main()
