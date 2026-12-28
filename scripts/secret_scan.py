#!/usr/bin/env python3
"""Scan the files git tracks for accidentally committed secrets.

WHY THIS SCRIPT EXISTS
----------------------
A credential in a git history is forever: rotating it is the only fix, and you only
learn about it after the bill or the incident. A scanner in CI (and runnable by hand
before every commit) turns that into a failed check on the pull request instead.

WHAT IT LOOKS FOR
-----------------
High-signal shapes only, because a scanner that cries wolf is a scanner people ignore:

  * AWS access key ids (AKIA/ASIA + 16 characters) and secret access keys in an
    ``aws_secret_access_key = ...`` assignment;
  * PEM private key blocks;
  * JSON Web Tokens (three base64url segments starting with ``eyJ``);
  * ``scheme://user:password@host`` connection strings;
  * long ``password`` / ``secret`` / ``token`` / ``api_key`` literal assignments;
  * GitHub personal access tokens (ghp_, github_pat_).

WHERE A FINDING IS NOT A SECRET
-------------------------------
Some files are *supposed* to contain fake credentials:

  * ``tests/``            - fixtures such as ``Str0ng-Passphrase-2026``;
  * ``docs/`` and ``*.md`` - the guides quote example tokens and placeholder ARNs;
  * ``.env.example``       - variable names with empty values;
  * ``.github/workflows/`` - a CI-only SECRET_KEY that says it is not used anywhere real;
  * ``backend/requirements*.txt`` - never holds a key, but checksums look random.

Those paths are skipped by default and listed here rather than in a config file nobody
reads. Anywhere else, a hit is a failure. A line can opt out explicitly with the comment
``secret-scan: ignore`` and a reason - so an opt-out is visible in review.

USAGE
-----
    python scripts/secret_scan.py            # scans tracked files, exit 1 on a finding
    python scripts/secret_scan.py --all      # also prints the skipped paths
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

# Paths whose contents are documentation, fixtures or deliberately fake CI values.
SKIP_PREFIXES = (
    "docs/",
    "tests/",
    "backend/tests/",
    "frontend/tests/",
    "frontend/e2e/",
    ".github/workflows/",
)
SKIP_EXACT = {".env.example", "backend/requirements.txt", "backend/requirements-dev.txt"}

# (name, regex). Every pattern is anchored on something that is only a secret.
PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("aws-access-key-id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    (
        "aws-secret-access-key",
        re.compile(r"(?i)aws_secret_access_key\s*[=:]\s*[\"']?[A-Za-z0-9/+=]{40}[\"']?"),
    ),
    ("private-key-block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    (
        "jwt",
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    ),
    ("url-with-password", re.compile(r"[a-z][a-z0-9+.-]*://[^:/\s@\"']+:[^@\s\"']+@")),
    (
        "literal-secret-assignment",
        re.compile(
            r"(?i)\b(password|secret_key|client_secret|api_key|access_token|auth_token)\b"
            r"\s*[=:]\s*[\"'][^\"'\s]{8,}[\"']"
        ),
    ),
    ("github-token", re.compile(r"\b(?:ghp|gho|github_pat)_[A-Za-z0-9_]{20,}\b")),
]

# An inline comment that opts a line out. The reason after the marker is not parsed, but
# its presence is what a reviewer sees.
IGNORE_MARKER = "secret-scan: ignore"

# Passwords that are obviously placeholders in an example URL:
# `postgresql://user:password@localhost` in a comment is documentation, not a leak.
# Masqueraded before matching so the URL rule does not fire on them.
PLACEHOLDER_URL = re.compile(
    r"(?i)(://[^:/\s@]+:)(password|passwd|pass|pw|secret|changeme|your-password|example|placeholder)(@)"
)

MAX_BYTES = 1_000_000


def tracked_files() -> list[str]:
    """Every path git tracks, POSIX separators, sorted."""
    output = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
    ).stdout
    return sorted(path for path in output.decode("utf-8").split("\0") if path)


def is_skipped(path: str) -> bool:
    return path in SKIP_EXACT or path.startswith(SKIP_PREFIXES) or path.endswith(".md")


def scan_text(path: str, text: str) -> list[str]:
    findings: list[str] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if IGNORE_MARKER in line:
            continue
        candidate = PLACEHOLDER_URL.sub(r"\1\3", line)  # drop the placeholder password entirely
        for name, pattern in PATTERNS:
            if pattern.search(candidate):
                findings.append(f"{path}:{number}: {name}")
    return findings


def scan() -> tuple[list[str], list[str]]:
    """Return (findings, skipped paths)."""
    findings: list[str] = []
    skipped: list[str] = []
    for path in tracked_files():
        if is_skipped(path):
            skipped.append(path)
            continue
        file_path = REPO_ROOT / path
        try:
            data = file_path.read_bytes()
        except OSError as error:  # a deleted-but-tracked file
            findings.append(f"{path}: unreadable ({error.__class__.__name__})")
            continue
        if len(data) > MAX_BYTES or b"\0" in data[:8000]:
            continue  # binary or huge: not a place for a pasted key
        findings.extend(scan_text(path, data.decode("utf-8", errors="replace")))
    return findings, skipped


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--all", action="store_true", help="also list the skipped paths")
    args = parser.parse_args()

    findings, skipped = scan()
    if args.all:
        for path in skipped:
            print(f"skipped (documentation or fixtures): {path}")

    if findings:
        print("Potential secrets found:")
        for finding in findings:
            print(f"  {finding}")
        print(
            "\nIf a line is a genuine false positive, add the comment "
            f"`{IGNORE_MARKER}` with a reason, or move the fixture under tests/."
        )
        return 1

    print(f"Secret scan clean: {len(tracked_files())} tracked files checked, {len(skipped)} skipped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
