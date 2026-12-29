"""SQLAlchemy models - the database tables.

Every model must be imported here. `Base.metadata` only knows about classes that
have actually been imported, so a missing import means:
  * `create_all()` silently skips the table, and
  * Alembic autogenerate produces a migration that DELETES it.

That failure mode is confusing, so the import list is kept explicit and short.

KANNADA: ಯಾವ model ಅನ್ನು ಇಲ್ಲಿ import ಮಾಡಿಲ್ಲವೋ, ಅದು database ಗೆ ಗೊತ್ತೇ ಆಗುವುದಿಲ್ಲ.
ಆಗ `create_all()` ಆ table ಅನ್ನು ಬಿಟ್ಟುಬಿಡುತ್ತದೆ, ಮತ್ತು Alembic ಅದನ್ನು "ಹೆಚ್ಚುವರಿ"
ಎಂದು ಭಾವಿಸಿ ಅಳಿಸುವ migration ಬರೆಯಬಹುದು.
"""

from app.models.advanced import (
    Alert,
    DrTestRun,
    Incident,
    ResourceMetric,
    SecurityAssessment,
)
from app.models.audit import AuditLog, Report
from app.models.configuration import ConfigurationSnapshot, DriftRecord
from app.models.evidence import Evidence
from app.models.migration import (
    CutoverValidation,
    InfraDependency,
    InfraResource,
    MigrationBackup,
    RollbackAssessment,
)
from app.models.project import MigrationProject
from app.models.project_member import ProjectMember
from app.models.readiness import ReadinessAssessment
from app.models.revoked_token import RevokedToken
from app.models.risk import RemediationTask, Risk
from app.models.user import User
from app.models.verification import Verification, VerificationEvent

__all__ = [
    "Alert",
    "AuditLog",
    "ConfigurationSnapshot",
    "CutoverValidation",
    "DrTestRun",
    "DriftRecord",
    "Evidence",
    "Incident",
    "InfraDependency",
    "InfraResource",
    "MigrationBackup",
    "MigrationProject",
    "ProjectMember",
    "ReadinessAssessment",
    "RemediationTask",
    "Report",
    "ResourceMetric",
    "RevokedToken",
    "Risk",
    "RollbackAssessment",
    "SecurityAssessment",
    "User",
    "Verification",
    "VerificationEvent",
]
