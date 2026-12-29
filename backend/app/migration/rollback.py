"""Rollback readiness: six checkboxes, one deterministic status."""

from __future__ import annotations

from app.core.migration_enums import RollbackStatus

ROLLBACK_ITEMS: tuple[tuple[str, str], ...] = (
    ("rollback_plan_documented", "Rollback plan documented"),
    ("previous_configuration_available", "Previous configuration available"),
    ("backup_available", "Backup available"),
    ("recovery_procedure_documented", "Recovery procedure documented"),
    ("dependencies_identified", "Required dependencies identified"),
    ("recovery_verified", "Recovery verified in a test"),
)


def _get(payload: object, key: str) -> bool:
    if isinstance(payload, dict):
        return bool(payload.get(key, False))
    return bool(getattr(payload, key, False))


def evaluate_rollback(payload: object) -> dict:
    """Return status, per-item checks and the list of missing item codes."""
    checks = [
        {"code": code, "title": title, "passed": _get(payload, code)}
        for code, title in ROLLBACK_ITEMS
    ]
    missing = [check["code"] for check in checks if not check["passed"]]
    status = RollbackStatus.READY.value if not missing else RollbackStatus.NOT_READY.value
    return {
        "status": status,
        "checks": checks,
        "missing": missing,
        "summary": (
            "All six rollback readiness items are in place."
            if not missing
            else f"{len(missing)} rollback readiness item(s) still open: {', '.join(missing)}."
        ),
    }
