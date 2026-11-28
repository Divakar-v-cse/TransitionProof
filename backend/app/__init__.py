"""TransitionProof backend application package.

Layer overview (see docs/ARCHITECTURE.md):
  api/          HTTP routing only - thin controllers
  schemas/      Pydantic request/response models (API contract)
  models/       SQLAlchemy database tables
  services/     Business logic (projects, evidence, risks, scoring)
  verification/ The verification engine (checks, drift, readiness)
  reports/      PDF/CSV report builders
  storage/      Secure local evidence file storage
  core/         Cross-cutting concerns: config, logging, security
  db/           Engine, session and migrations
"""

__version__ = "0.1.0"
