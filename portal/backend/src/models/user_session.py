"""
User Session Model (Session Management)

Tracks user sessions for security and visibility.

DynamoDB Schema:
- PK: USER#{user_id}
- SK: SESSION#{session_id}
- GSI1PK: COMPANY#{company_id}
- GSI1SK: SESSION#{session_id}

"""

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class UserSession(BaseModel):
    """
    User session entity for tracking active sessions.

    Enables users to view their active sessions and revoke them for security.
    Sessions are created on signin and tracked with device/location metadata.
    """

    model_config = ConfigDict(populate_by_name=True)

    # Core identifiers
    session_id: str = Field(..., alias="sessionId", description="Unique session ID (sess_xxx)")
    user_id: str = Field(..., alias="userId", description="Portal user ID")
    company_id: str = Field(..., alias="companyId", description="Company ID")

    # Session metadata
    device_info: str = Field(
        default="Unknown", alias="deviceInfo", description="Device/browser information from User-Agent"
    )
    ip_address: str = Field(default="Unknown", alias="ipAddress", description="IP address of session")
    location: str | None = Field(default=None, description="Approximate location from IP (city, country)")

    # Status
    is_current: bool = Field(default=False, alias="isCurrent", description="Whether this is the current session")
    is_active: bool = Field(default=True, alias="isActive", description="Whether session is still active")
    revoked_at: str | None = Field(default=None, alias="revokedAt", description="When session was revoked")

    # Timestamps
    created_at: str = Field(
        default_factory=lambda: datetime.now(UTC).isoformat(),
        alias="createdAt",
        description="Session creation timestamp",
    )
    last_activity_at: str = Field(
        default_factory=lambda: datetime.now(UTC).isoformat(),
        alias="lastActivityAt",
        description="Last activity timestamp",
    )
    expires_at: str | None = Field(default=None, alias="expiresAt", description="Session expiration timestamp")

    def to_dynamodb_item(self) -> dict[str, Any]:
        """Convert to DynamoDB item format."""
        return {
            "PK": f"USER#{self.user_id}",
            "SK": f"SESSION#{self.session_id}",
            "GSI1PK": f"COMPANY#{self.company_id}",
            "GSI1SK": f"SESSION#{self.session_id}",
            "session_id": self.session_id,
            "user_id": self.user_id,
            "company_id": self.company_id,
            "device_info": self.device_info,
            "ip_address": self.ip_address,
            "location": self.location,
            "is_current": self.is_current,
            "is_active": self.is_active,
            "revoked_at": self.revoked_at,
            "created_at": self.created_at,
            "last_activity_at": self.last_activity_at,
            "expires_at": self.expires_at,
            "entity_type": "UserSession",
        }

    @classmethod
    def from_dynamodb_item(cls, item: dict[str, Any]) -> "UserSession":
        """Create from DynamoDB item."""
        return cls(
            session_id=item["session_id"],
            user_id=item["user_id"],
            company_id=item["company_id"],
            device_info=item.get("device_info", "Unknown"),
            ip_address=item.get("ip_address", "Unknown"),
            location=item.get("location"),
            is_current=item.get("is_current", False),
            is_active=item.get("is_active", True),
            revoked_at=item.get("revoked_at"),
            created_at=item.get("created_at", datetime.now(UTC).isoformat()),
            last_activity_at=item.get("last_activity_at", datetime.now(UTC).isoformat()),
            expires_at=item.get("expires_at"),
        )
