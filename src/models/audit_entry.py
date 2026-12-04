import uuid
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class AuditEntry(BaseModel):
    """
    Immutable audit entry for decision lifecycle events.

    Added project_id for project-level filtering.
    Spec Reference: spec.md line 232 - audit logging should include project_id.
    """

    model_config = ConfigDict(populate_by_name=True)

    event_id: str = Field(default_factory=lambda: f"evt_{uuid.uuid4().hex[:16]}", alias="eventId")
    request_id: str = Field(..., alias="requestId")
    company_id: str = Field(..., alias="companyId")
    project_id: str | None = Field(default=None, alias="projectId")  # project-level filtering
    actor: str
    event_type: str = Field(..., alias="eventType")
    details: dict[str, Any]
    timestamp: str
    is_privileged_view: bool = Field(default=False, alias="isPrivilegedView")
