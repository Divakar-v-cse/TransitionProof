"""Request and response models for audit history and reports (Phase 12)."""

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ReportFormat(str, Enum):
    PDF = "pdf"
    CSV = "csv"
    JSON = "json"


class AuditLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int | None
    username: str | None
    project_id: int | None
    action: str
    entity_type: str | None
    entity_id: int | None
    description: str | None
    payload: dict[str, Any] | None
    timestamp: datetime


class AuditLogList(BaseModel):
    items: list[AuditLogRead]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


class ReportGenerate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    report_format: ReportFormat = Field(
        default=ReportFormat.PDF,
        description="pdf renders a paginated document; csv is one row per finding; json is the raw snapshot.",
    )
    title: str | None = Field(default=None, max_length=200)


class ReportRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    title: str
    report_format: ReportFormat
    file_name: str
    checksum: str
    size_bytes: int
    generated_by: int | None
    generated_by_username: str | None
    created_at: datetime


class ReportList(BaseModel):
    items: list[ReportRead]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)
