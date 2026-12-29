"""Vocabulary for the Migration Assurance modules (inventory, dependencies, backups,
cutover validation, rollback readiness).

Plain ``str, Enum`` values like the rest of the project: they serialise to JSON as-is and
are stored as VARCHAR (``native_enum=False``) so SQLite and PostgreSQL behave identically.
"""

from __future__ import annotations

from enum import Enum


class ResourceType(str, Enum):
    SERVER = "server"
    VM = "vm"
    APPLICATION = "application"
    DATABASE = "database"
    STORAGE = "storage"
    NETWORK = "network"
    CLOUD_ENVIRONMENT = "cloud_environment"


class EnvironmentClass(str, Enum):
    DEVELOPMENT = "development"
    TESTING = "testing"
    STAGING = "staging"
    PRODUCTION = "production"


class ResourceSide(str, Enum):
    SOURCE = "source"
    TARGET = "target"


class BackupStatus(str, Enum):
    VALID = "valid"
    FAILED = "failed"
    MISSING = "missing"
    UNVERIFIED = "unverified"


class CheckStatus(str, Enum):
    PASSED = "passed"
    WARNING = "warning"
    FAILED = "failed"
    UNVERIFIED = "unverified"


class CutoverPhase(str, Enum):
    PRE_CUTOVER = "pre_cutover"
    POST_CUTOVER = "post_cutover"


class Decision(str, Enum):
    GO = "go"
    GO_WITH_CONDITIONS = "go_with_conditions"
    NO_GO = "no_go"


class PostCutoverOutcome(str, Enum):
    PASSED = "passed"
    PASSED_WITH_WARNINGS = "passed_with_warnings"
    FAILED = "failed"
    UNVERIFIED = "unverified"


class RollbackStatus(str, Enum):
    READY = "ready"
    NOT_READY = "not_ready"


class RiskSeverity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


# Points added per finding of each severity, capped at 100. Deterministic and documented in
# docs/RISK_ENGINE.md - there is no training, no model, no randomness.
SEVERITY_WEIGHT: dict[str, int] = {
    RiskSeverity.LOW.value: 3,
    RiskSeverity.MEDIUM.value: 8,
    RiskSeverity.HIGH.value: 20,
    RiskSeverity.CRITICAL.value: 40,
}

# Resource types that must have a verified backup before cutover.
BACKUP_REQUIRED_TYPES: frozenset[str] = frozenset(
    {
        ResourceType.SERVER.value,
        ResourceType.VM.value,
        ResourceType.DATABASE.value,
        ResourceType.STORAGE.value,
    }
)

# Operating systems that are out of support for a production migration.
UNSUPPORTED_OS_MARKERS: tuple[str, ...] = (
    "centos 6",
    "centos 7",
    "centos 8",
    "windows server 2008",
    "windows server 2012",
    "ubuntu 16",
    "ubuntu 18",
    "rhel 6",
    "rhel 7",
    "red hat enterprise linux 6",
    "red hat enterprise linux 7",
)

VALID_HEALTH_VALUES: frozenset[str] = frozenset({"healthy", "degraded", "down"})
