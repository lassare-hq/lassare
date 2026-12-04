"""
Notification Model (In-App Notifications)

Represents in-app notifications displayed in the notification bell.

DynamoDB Schema:
- PK: USER#{user_id}
- SK: NOTIFICATION#{notification_id}
- GSI1PK: COMPANY#{company_id}
- GSI1SK: NOTIFICATION#{notification_id}

"""

from datetime import UTC, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class NotificationType(str, Enum):
    """Type of notification."""

    # Approval related
    APPROVAL_REQUEST = "approval_request"  # New approval request
    APPROVAL_GRANTED = "approval_granted"  # Request approved
    APPROVAL_DENIED = "approval_denied"  # Request denied
    APPROVAL_TIMEOUT = "approval_timeout"  # Request timed out

    # Webhook related
    WEBHOOK_FAILURE = "webhook_failure"  # Webhook delivery failed
    CIRCUIT_BREAKER = "circuit_breaker"  # Circuit breaker tripped

    # Team related
    TEAM_INVITATION = "team_invitation"  # Received invitation
    TEAM_MEMBER_JOINED = "team_member_joined"  # New team member
    TEAM_MEMBER_REMOVED = "team_member_removed"  # Member removed

    # Security related
    SECURITY_ALERT = "security_alert"  # Security event
    NEW_LOGIN = "new_login"  # Login from new device

    # System
    SYSTEM = "system"  # General system notification


class NotificationPriority(str, Enum):
    """Priority level of notification."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


class Notification(BaseModel):
    """
    In-app notification entity.

    Displayed in the notification bell in the header.
    Users can mark as read or dismiss.
    """

    model_config = ConfigDict(populate_by_name=True)

    # Core identifiers
    notification_id: str = Field(..., alias="notificationId", description="Unique notification ID (notif_xxx)")
    user_id: str = Field(..., alias="userId", description="Recipient user ID")
    company_id: str = Field(..., alias="companyId", description="Company ID")

    # Notification content
    type: NotificationType = Field(..., description="Notification type")
    title: str = Field(..., max_length=100, description="Notification title")
    message: str = Field(..., max_length=500, description="Notification message")
    priority: NotificationPriority = Field(default=NotificationPriority.MEDIUM, description="Priority level")

    # Links and actions
    action_url: str | None = Field(
        default=None, alias="actionUrl", description="URL to navigate to when clicking notification"
    )
    action_label: str | None = Field(default=None, alias="actionLabel", description="Label for action button")

    # Metadata
    metadata: dict[str, Any] = Field(default_factory=dict, description="Additional context data")

    # Status
    is_read: bool = Field(default=False, alias="isRead", description="Whether notification has been read")
    read_at: str | None = Field(default=None, alias="readAt", description="When notification was read")
    dismissed: bool = Field(default=False, description="Whether notification has been dismissed")
    dismissed_at: str | None = Field(default=None, alias="dismissedAt", description="When notification was dismissed")

    # Timestamps
    created_at: str = Field(
        default_factory=lambda: datetime.now(UTC).isoformat(),
        alias="createdAt",
        description="Notification creation timestamp",
    )
    expires_at: str | None = Field(default=None, alias="expiresAt", description="When notification expires")

    def to_dynamodb_item(self) -> dict[str, Any]:
        """Convert to DynamoDB item format."""
        return {
            "PK": f"USER#{self.user_id}",
            "SK": f"NOTIFICATION#{self.notification_id}",
            "GSI1PK": f"COMPANY#{self.company_id}",
            "GSI1SK": f"NOTIFICATION#{self.notification_id}",
            "notification_id": self.notification_id,
            "user_id": self.user_id,
            "company_id": self.company_id,
            "type": self.type.value,
            "title": self.title,
            "message": self.message,
            "priority": self.priority.value,
            "action_url": self.action_url,
            "action_label": self.action_label,
            "metadata": self.metadata,
            "is_read": self.is_read,
            "read_at": self.read_at,
            "dismissed": self.dismissed,
            "dismissed_at": self.dismissed_at,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "entity_type": "Notification",
        }

    @classmethod
    def from_dynamodb_item(cls, item: dict[str, Any]) -> "Notification":
        """Create from DynamoDB item."""
        return cls(
            notification_id=item["notification_id"],
            user_id=item["user_id"],
            company_id=item["company_id"],
            type=NotificationType(item["type"]),
            title=item["title"],
            message=item["message"],
            priority=NotificationPriority(item.get("priority", "medium")),
            action_url=item.get("action_url"),
            action_label=item.get("action_label"),
            metadata=item.get("metadata", {}),
            is_read=item.get("is_read", False),
            read_at=item.get("read_at"),
            dismissed=item.get("dismissed", False),
            dismissed_at=item.get("dismissed_at"),
            created_at=item.get("created_at", datetime.now(UTC).isoformat()),
            expires_at=item.get("expires_at"),
        )
