"""CSV import and export for the infrastructure inventory.

Import validates every cell before anything reaches the database: an unknown enum value
or a negative capacity is reported with its row number instead of being silently stored.
"""

from __future__ import annotations

import csv
import io

from app.core.migration_enums import (
    VALID_HEALTH_VALUES,
    EnvironmentClass,
    ResourceSide,
    ResourceType,
)

CSV_COLUMNS: tuple[str, ...] = (
    "name",
    "resource_type",
    "environment",
    "side",
    "os_name",
    "cpu_cores",
    "ram_gb",
    "storage_gb",
    "ip_address",
    "location",
    "encryption_at_rest",
    "network_verified",
    "health_status",
    "notes",
)
REQUIRED_COLUMNS: frozenset[str] = frozenset({"name", "resource_type", "environment", "side"})
MAX_IMPORT_ROWS = 2000

_TRUE = {"true", "1", "yes"}
_FALSE = {"false", "0", "no"}


def _parse_bool(value: str | None, field: str) -> bool | None:
    text = (value or "").strip().lower()
    if text == "":
        return None
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    raise ValueError(f"{field} must be true/false/empty, got {value!r}")


def _parse_number(value: str | None, field: str, *, integer: bool = False) -> float | int | None:
    text = (value or "").strip()
    if text == "":
        return None
    try:
        number = float(text)
    except ValueError as exc:
        raise ValueError(f"{field} must be a number, got {value!r}") from exc
    if number < 0:
        raise ValueError(f"{field} cannot be negative")
    if integer:
        if number != int(number):
            raise ValueError(f"{field} must be a whole number")
        return int(number)
    return number


def _parse_choice(value: str | None, field: str, enum_cls) -> str:
    text = (value or "").strip().lower()
    allowed = {member.value for member in enum_cls}
    if text not in allowed:
        raise ValueError(f"{field} must be one of {sorted(allowed)}, got {value!r}")
    return text


def parse_inventory_csv(text: str) -> list[dict]:
    """Return one validated dict per data row. Raises ValueError with the row number."""
    if not text or not text.strip():
        raise ValueError("CSV content is empty")
    reader = csv.DictReader(io.StringIO(text))
    if reader.fieldnames is None:
        raise ValueError("CSV has no header row")
    headers = [name.strip() for name in reader.fieldnames]
    missing = REQUIRED_COLUMNS - set(headers)
    if missing:
        raise ValueError(f"CSV is missing required column(s): {', '.join(sorted(missing))}")

    rows: list[dict] = []
    for line_number, raw in enumerate(reader, start=2):
        if line_number - 1 > MAX_IMPORT_ROWS:
            raise ValueError(f"CSV has more than {MAX_IMPORT_ROWS} data rows")
        # DictReader uses the header strings as keys; normalise keys once per row.
        record = {(key or "").strip(): value for key, value in raw.items()}
        if not any((value or "").strip() for value in record.values()):
            continue  # blank trailing line
        try:
            name = (record.get("name") or "").strip()
            if not name:
                raise ValueError("name is required")
            row = {
                "name": name[:150],
                "resource_type": _parse_choice(
                    record.get("resource_type"), "resource_type", ResourceType
                ),
                "environment": _parse_choice(
                    record.get("environment"), "environment", EnvironmentClass
                ),
                "side": _parse_choice(record.get("side"), "side", ResourceSide),
                "os_name": (record.get("os_name") or "").strip() or None,
                "cpu_cores": _parse_number(record.get("cpu_cores"), "cpu_cores", integer=True),
                "ram_gb": _parse_number(record.get("ram_gb"), "ram_gb"),
                "storage_gb": _parse_number(record.get("storage_gb"), "storage_gb"),
                "ip_address": (record.get("ip_address") or "").strip() or None,
                "location": (record.get("location") or "").strip() or None,
                "encryption_at_rest": _parse_bool(
                    record.get("encryption_at_rest"), "encryption_at_rest"
                ),
                "network_verified": _parse_bool(record.get("network_verified"), "network_verified"),
                "health_status": None,
                "notes": (record.get("notes") or "").strip() or None,
            }
            health = (record.get("health_status") or "").strip().lower()
            if health and health not in VALID_HEALTH_VALUES:
                raise ValueError(
                    f"health_status must be one of {sorted(VALID_HEALTH_VALUES)}, got {health!r}"
                )
            row["health_status"] = health or None
        except ValueError as exc:
            raise ValueError(f"row {line_number}: {exc}") from exc
        rows.append(row)
    if not rows:
        raise ValueError("CSV contains a header but no data rows")
    return rows


def export_inventory_csv(resources: list) -> str:
    """Serialise inventory rows to CSV (header always present, stable column order)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for resource in resources:
        writer.writerow(
            [
                resource.name,
                _value(resource.resource_type),
                _value(resource.environment),
                _value(resource.side),
                resource.os_name or "",
                "" if resource.cpu_cores is None else resource.cpu_cores,
                "" if resource.ram_gb is None else resource.ram_gb,
                "" if resource.storage_gb is None else resource.storage_gb,
                resource.ip_address or "",
                resource.location or "",
                _bool(resource.encryption_at_rest),
                _bool(resource.network_verified),
                resource.health_status or "",
                resource.notes or "",
            ]
        )
    return buffer.getvalue()


def _value(item: object) -> str:
    return item.value if hasattr(item, "value") else str(item)


def _bool(value: bool | None) -> str:
    if value is None:
        return ""
    return "true" if value else "false"
