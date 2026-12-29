"""Admin-triggered seeding of the SIMULATED demonstration scenarios.

WHY THIS IS A SERVICE AND NOT ONLY A SCRIPT
--------------------------------------------
`scripts/seed_migration_demo.py` needs a shell on the server. A deployed instance (for
example on a free hosting plan without shell access) cannot run it, which leaves a new
deployment with an empty dashboard. This service calls the very same scenario builders
that the script uses - no duplicated data definitions - so an administrator can load the
five labelled demonstration scenarios over HTTPS.

Every record the scenarios create is fictional: the project name starts with
"[SIMULATED] " and each row carries ``is_simulated=True``. The script's own rule still
applies: only projects whose name starts with "[SIMULATED]" are replaced.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

from sqlalchemy.orm import Session

from app.models.user import User

SEEDER_PATH = Path(__file__).resolve().parents[2] / "scripts" / "seed_migration_demo.py"

SCENARIO_FUNCTIONS: tuple[str, ...] = (
    "scenario_1_successful",
    "scenario_2_missing_backup",
    "scenario_3_configuration_drift",
    "scenario_4_dependency_failure",
    "scenario_5_data_integrity_failure",
)

_loaded: ModuleType | None = None


def _load_seeder() -> ModuleType:
    """Import the script by path (it lives in scripts/, not in the app package)."""
    global _loaded
    if _loaded is None:
        spec = importlib.util.spec_from_file_location("transitionproof_demo_seeder", SEEDER_PATH)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Demo seeder not found at {SEEDER_PATH}.")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _loaded = module
    return _loaded


def seed_demo_scenarios(db: Session, owner: User) -> dict:
    """(Re)create the five SIMULATED scenarios owned by `owner`. Idempotent."""
    seeder = _load_seeder()
    created: list[dict] = []
    try:
        for name in SCENARIO_FUNCTIONS:
            result = getattr(seeder, name)(db, owner)
            project = result["project"]
            pre = result.get("pre") or {}
            post = result.get("post") or {}
            created.append(
                {
                    "project_id": project.id,
                    "project_name": project.project_name,
                    "pre_cutover_outcome": pre.get("outcome"),
                    "post_cutover_outcome": post.get("outcome"),
                }
            )
        # The scenarios only flush; the endpoint's session is rolled back at request end
        # unless the work is committed here (found on the deployed instance: the response
        # listed five projects that did not exist afterwards).
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {
        "created": created,
        "count": len(created),
        "simulated": True,
        "note": (
            "SIMULATED fictional demonstration data. Project names start with '[SIMULATED]' "
            "and every record is flagged is_simulated. Nothing here describes a real environment."
        ),
    }
