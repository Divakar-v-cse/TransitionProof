# Workbook - Exercises 1, 2, 3 (safe practice)

**Rule for this whole workbook:** every file you edit gets a backup copied *before*
the edit, and every exercise ends with a restore command plus a check that the
restore worked. Nothing is deleted permanently.

---

## 0. The safety pattern (learn this once, use it everywhere)

### A. Backup before editing

```powershell
cd "C:\Users\divakar v\AccioWork\2026-11-28-11-45-36-186-eb7dc846\transitionproof\backend"
Copy-Item .\app\core\config.py .\app\core\config.py.bak
```

`Copy-Item` makes a copy; the original stays untouched. `.bak` is ignored by
`.gitignore`? No - it is not, so delete it after the exercise (step C). That is
intentional: you should see it in `git status` and learn to clean up.

### B. Edit, run, observe

```powershell
python check_setup.py
```

### C. Restore and verify

```powershell
Copy-Item .\app\core\config.py.bak .\app\core\config.py -Force
Remove-Item .\app\core\config.py.bak
python check_setup.py
```

`-Force` overwrites the edited file with your backup. The last command must print
`Environment is ready for Phase 2.` again - that proves the restore worked.

### D. The Git alternative (stronger, use it from Phase 2 onward)

```powershell
git status                     # see what you changed
git diff                       # see the exact lines
git restore .\app\core\config.py
```

`git restore` throws away your edits and returns the committed version. It only
works after you have committed the file once. Before any risky experiment, commit:

```powershell
git add -A; git commit -m "checkpoint before exercise"
```

### E. If you get lost

```powershell
Get-ChildItem .\app\core\           # see what files exist, including .bak
Get-Content .\app\core\config.py -TotalCount 5
```

Worst case: every file in this project is reproducible from the Phase 1
instructions, so nothing can be permanently lost.

---

## Exercise 1 - Add a new setting (touches 2 real files)

**Goal:** understand that one attribute in `Settings` = one environment variable.

**Files touched:** `backend/app/core/config.py` and `.env.example`.
Backup **both** first:

```powershell
Copy-Item .\app\core\config.py .\app\core\config.py.bak
Copy-Item ..\.env.example ..\.env.example.bak
```

### Step 1 - add the field

Open `backend\app\core\config.py`, find the block:

```python
    # --- Evidence file storage --------------------------------------
    storage_dir: Path = Path("./storage")
    max_upload_size_mb: int = 10
```

Add one line below it:

```python
    evidence_retention_days: int = 365
```

### Step 2 - document it in the template

Open `.env.example`, find `MAX_UPLOAD_SIZE_MB=10`, and add below it:

```
EVIDENCE_RETENTION_DAYS=365
```

### Step 3 - prove it loads

Run this from the `backend` folder (with `.venv` active):

```powershell
python -c "from app.core.config import settings; print(settings.evidence_retention_days)"
```

Expected: `365`

### Step 4 - see "fail fast" with your own eyes

```powershell
$env:EVIDENCE_RETENTION_DAYS = "abc"
python -c "from app.core.config import settings; print(settings.evidence_retention_days)"
Remove-Item Env:\EVIDENCE_RETENTION_DAYS
```

Expected: a Pydantic validation error saying the value is not a valid integer, and
mentioning `evidence_retention_days`. That is the whole point: a bad setting stops
the app at startup instead of breaking a user's upload at 3 a.m.

### Step 5 - restore

```powershell
Copy-Item .\app\core\config.py.bak .\app\core\config.py -Force
Copy-Item ..\.env.example.bak ..\.env.example -Force
Remove-Item .\app\core\config.py.bak, ..\.env.example.bak
python check_setup.py
```

Must end with `Environment is ready for Phase 2.`

---

## Exercise 2 - Why path resolution matters (no real file is edited)

**Goal:** see that a relative path depends on where you run the command from, and
an absolute path does not.

**Files touched:** none. You create one new throwaway file.

### Step 1 - create the experiment

Create `backend\experiment_paths.py` with exactly this content:

```python
"""Throwaway experiment - delete when finished."""
from pathlib import Path

from app.core.config import BACKEND_DIR, settings

print("current working directory :", Path.cwd())
print("naive relative path       :", (settings.storage_dir).resolve())
print("resolved against backend  :", settings.absolute_storage_dir)
print("same?"                    , Path.cwd() == BACKEND_DIR)
```

### Step 2 - run it from `backend/`

```powershell
cd "C:\Users\divakar v\AccioWork\2026-11-28-11-45-36-186-eb7dc846\transitionproof\backend"
.\.venv\Scripts\python.exe experiment_paths.py
```

Observe `same? True`: here the relative path and the resolved path agree.

### Step 3 - run it from the project root

```powershell
cd ..
.\backend\.venv\Scripts\python.exe backend\experiment_paths.py
```

Now `same? False`, and look at the second line: the *naive* relative path moved,
but the *resolved* path did not. That is why `absolute_storage_dir` exists.

### Step 4 - clean up (this is a file you created, so deleting it is safe)

```powershell
Remove-Item .\backend\experiment_paths.py
```

---

## Exercise 3 - Prove logging works (no real file is edited)

**Goal:** see one log line in three places: console, file, and a different level.

**Files touched:** none. One throwaway file plus the log file the app writes anyway.

### Step 1 - create the experiment

Create `backend\experiment_logging.py`:

```python
"""Throwaway experiment - delete when finished."""
from app.core.logging import configure_logging, get_logger

configure_logging()
log = get_logger("experiment")

log.info("info line - normal operation")
log.warning("warning line - something to watch")
log.error("error line - something failed")
print("done: check backend/logs/transitionproof.log")
```

### Step 2 - run it

```powershell
cd backend
.\.venv\Scripts\python.exe experiment_logging.py
```

Expected on screen: three lines in the format
`2026-11-28 12:00:00 | INFO     | experiment | info line - normal operation`

### Step 3 - confirm the file

```powershell
Get-Content .\logs\transitionproof.log -Tail 3
```

Same three lines are in the file. Now change the level and see what disappears:

```powershell
$env:LOG_LEVEL = "ERROR"
.\.venv\Scripts\python.exe experiment_logging.py
Remove-Item Env:\LOG_LEVEL
```

Expected: only the error line is printed, because `INFO` and `WARNING` are below
the `ERROR` threshold. That is filtering by severity.

### Step 4 - clean up

```powershell
Remove-Item .\experiment_logging.py
```

The log file stays - it is git-ignored and useful.

---

## Summary of what you can now explain

1. One attribute in `Settings` = one environment variable, typed and validated.
2. A relative path follows your terminal; an anchored path does not.
3. Log levels filter output, and the same line goes to console and file.
4. Backup, edit, test, restore - and `git restore` as the stronger version.
