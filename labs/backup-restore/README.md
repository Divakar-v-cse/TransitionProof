# Backup and Restore Lab

A working local backup → verify → restore drill for the application's data, plus the
production equivalents on PostgreSQL and object storage.

| Script | What it does |
|---|---|
| `backup.py` | Snapshots `app.db` with SQLite's online backup API and copies the evidence files; writes `manifest.json` with size + SHA-256 per file, `PRAGMA integrity_check`, per-table row counts and the Alembic revision |
| `verify_backup.py` | Recomputes every hash, runs `integrity_check` again and compares row counts with the manifest. Exit 0 only when everything matches |
| `restore_drill.py` | Restores into a **new or empty** directory (never overwrites), then verifies the restored tree exactly like the backup |

Only the Python standard library is used; the same commands run on Linux, macOS and Windows.
The source directory is opened read-only — the backup never modifies live data.

## Run the drill locally

The app's development data lives in two places: `backend/transitionproof.db` (or whatever
`DATABASE_URL` points at) and the evidence directory (`backend/storage/`). This drill uses a
throwaway copy so no real data is touched.

```bash
# 1. Build a sandbox that looks like the app's data directory
mkdir -p /tmp/tp-drill/source/evidence/p1
python - <<'PY'
import sqlite3
con = sqlite3.connect("/tmp/tp-drill/source/app.db")
con.execute("create table alembic_version (version_num varchar(32) not null)")
con.execute("insert into alembic_version values ('94f0ac658d5c')")
con.execute("create table projects (id integer primary key, name text)")
con.execute("insert into projects (name) values ('migration-q1'), ('dc-exit')")
con.commit(); con.close()
PY
printf 'sample evidence\n' > /tmp/tp-drill/source/evidence/p1/note.txt

cd labs/backup-restore
python backup.py  --source /tmp/tp-drill/source --dest /tmp/tp-drill/backups --name drill
python verify_backup.py --backup /tmp/tp-drill/backups/backup-<timestamp>-drill

# 2. Pretend the server was lost: point the restore at a brand-new directory
python restore_drill.py --backup /tmp/tp-drill/backups/backup-<timestamp>-drill \
                        --target /tmp/tp-drill/restored

# 3. Safety: the same command again must refuse (target is not empty)
python restore_drill.py --backup /tmp/tp-drill/backups/backup-<timestamp>-drill \
                        --target /tmp/tp-drill/restored        # exit 2, "RESTORE REFUSED"

# 4. Tamper detection: change one byte of the backup, verify must fail
printf 'x' >> /tmp/tp-drill/backups/backup-<timestamp>-drill/evidence/p1/note.txt
python verify_backup.py --backup /tmp/tp-drill/backups/backup-<timestamp>-drill   # exit 1
```

Expected output on a healthy run:

```
backup written: /tmp/tp-drill/backups/backup-20261228T101500Z-drill
files: 2  sqlite: {'file': 'app.db', 'integrity': 'ok', 'tables': {'alembic_version': 1, 'projects': 2}, 'revision': '94f0ac658d5c'}
VERIFY OK: 2 file(s), sha256 match, sqlite integrity ok, row counts match
RESTORE OK: 2 file(s) restored to /tmp/tp-drill/restored; sha256, sqlite integrity and row counts verified
RESTORE REFUSED
  - refusing to restore into a non-empty directory: /tmp/tp-drill/restored
```

The automated tests in `labs/tests/test_backup_restore.py` run exactly this sequence in a
temporary directory on every CI run.

## Why these details matter

- **SQLite online backup API** instead of `cp app.db`: a copy taken while a write is in
  progress can be corrupt; the API produces a consistent snapshot.
- **Manifest with hashes and row counts**: "the file exists" is not verification. A
  restore is verified when the data inside it matches.
- **No overwrite, ever**: recovering from an incident is stressful; the tool makes the
  destructive mistake impossible instead of asking for a confirmation flag.
- **`-wal`/`-shm` skipped**: they belong to the live database; the snapshot already
  contains their committed content.

## Scheduling it

Linux (cron, 02:30 daily, keep 14 days by date-named folders):

```cron
30 2 * * * /opt/transitionproof/.venv/bin/python /opt/labs/backup-restore/backup.py --source /var/lib/transitionproof --dest /backup/daily --name nightly >> /var/log/transitionproof-backup.log 2>&1
```

systemd timer: `nightly-backup.service` (Type=oneshot, ExecStart=…backup.py …) +
`nightly-backup.timer` (OnCalendar=*-*-* 02:30:00, Persistent=true), and `OnFailure=`
on the unit so a failure is visible. Windows: Task Scheduler → daily → action
`python.exe backup.py --source ... --dest ...`.

Alert on **absence and failure**, not just presence: the newest backup older than 26 hours,
or the last run's exit code non-zero (INC-005 is exactly this failure).

## Production equivalents (PostgreSQL / Supabase, object storage)

The app in production uses PostgreSQL and S3-compatible storage, not `app.db` files. The
same three steps apply with provider tools:

```bash
# Backup: custom-format dump (compressed, restorable table by table) + checksum
pg_dump "$DATABASE_URL" -Fc -f "backup-$(date +%Y%m%dT%H%M%SZ).dump"
sha256sum backup-*.dump > backup.sha256

# Verify: pg_restore lists the archive's table of contents (proves readable, not empty)
pg_restore --list backup-20261228T023000Z.dump | head

# Restore drill into a scratch database (never the live one)
createdb tp_restore_drill
pg_restore --no-owner --dbname tp_restore_drill backup-20261228T023000Z.dump
psql tp_restore_drill -c "select count(*) from projects;"
```

Evidence objects (local disk in dev, S3/R2 in deployment) are copied with
`aws s3 sync s3://<bucket>/evidence ./evidence-copy` (or `rclone copy` for R2). For the AWS
stack the bucket has versioning on; for the free-tier stack (§ free-tier guide) enable it
or keep periodic copies.

**3-2-1 rule** for anything real: 3 copies, on 2 different media, 1 off-site. A backup that
lives only on the same server as the data is not a backup. And a backup is only proven by a
restore — run the drill on a schedule, not once.

## Limits of this lab

- SQLite + files, not the PostgreSQL deployment; the dump/restore equivalents above are the
  bridge and are standard `pg_dump`/`pg_restore` commands.
- No encryption at rest is applied by these scripts; put backups on encrypted storage or
  pipe through `age`/`gpg` in a real environment.
- No retention deletion is automated here (deliberately: the incident lab shows what a
  broken retention job does); manage retention with date-named folders and a reviewed job.
