"""Request and response schemas for evidence.

WHAT IS DELIBERATELY ABSENT FROM `EvidenceRead`
-----------------------------------------------
`storage_key`. It is the one field that would let a client reason about the disk layout
(`evidence/12/9f3c...pdf`), and it is useless to them: downloads go through
`/evidence/{id}/download`, which re-checks permission every time. A response schema is
a whitelist, so the pointer simply never leaves the server.

Also absent: any `path`, `directory`, `url` or `bucket` field. The API answers "what is
this file?" and "here are its bytes", never "where is it stored".

KANNADA: `storage_key` ಅನ್ನು API ಎಂದಿಗೂ ಹಿಂತಿರುಗಿಸುವುದಿಲ್ಲ. ಡೌನ್‌ಲೋಡ್
`/evidence/{id}/download` ಮೂಲಕ ಮಾತ್ರ - ಪ್ರತಿ ಸಲ ಅನುಮತಿ ಪರಿಶೀಲನೆ ನಡೆಯುತ್ತದೆ.
"""

from __future__ import annotations

from datetime import datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.enums import EvidenceCategory


class EvidenceRead(BaseModel):
    """Metadata for one stored file. Never includes the storage location."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    file_name: str = Field(examples=["source-inventory.csv"])
    file_type: str = Field(description="MIME type we determined, not the one claimed.")
    file_size: int = Field(ge=0, description="Bytes on disk.")
    category: EvidenceCategory
    description: str | None = None
    checksum: str = Field(description="SHA-256 hex digest of the stored bytes.")
    uploaded_by: int
    uploaded_by_username: str | None = Field(
        default=None, description="Convenience for the UI; equals uploaded_by's username."
    )
    created_at: datetime
    updated_at: datetime


class EvidenceUpdate(BaseModel):
    """Body of PUT /api/v1/evidence/{id} - only what a human may correct.

    `extra="forbid"` is the security-relevant part: an attempt to send
    `checksum`, `storage_key`, `uploaded_by`, `project_id` or `file_size` is a 422
    rather than a silently ignored field. The response schema whitelists what leaves;
    this input schema blacklists what may enter.

    A file's identity (its bytes, its hash, who uploaded it) is immutable by design.
    Editing those fields would let someone detach evidence from its provenance while
    keeping the audit trail looking clean.
    """

    model_config = ConfigDict(extra="forbid")

    category: EvidenceCategory | None = None
    description: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _at_least_one_change(self) -> Self:
        """An empty PUT is almost always a client bug; saying so is kinder than 200."""
        if not self.model_fields_set:
            raise ValueError("send at least one of: category, description")
        return self


class EvidenceList(BaseModel):
    """Response body for GET /api/v1/projects/{id}/evidence."""

    items: list[EvidenceRead]
    total: int = Field(ge=0, description="Files matching the filter, ignoring paging.")
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


def evidence_to_read(evidence) -> EvidenceRead:
    """Build the response model from an ORM row (adds the uploader's username)."""
    read = EvidenceRead.model_validate(evidence)
    read.uploaded_by_username = getattr(evidence.uploader, "username", None)
    return read
