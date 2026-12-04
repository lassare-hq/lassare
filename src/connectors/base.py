"""
Base Connector Interface

- Base connector interface (INotificationConnector)
- Required fields for cross-channel content consistency

All notification connectors must implement this interface to ensure:
- Consistent content structure across channels (Slack, Email, etc.)
- Required fields present in all notifications
- Proper timezone and locale formatting
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Any


class NotificationType(str, Enum):
    """Notification type indicators."""

    INITIAL = "initial"
    REMINDER = "reminder"
    ESCALATION = "escalation"


class UrgencyLevel(str, Enum):
    """Urgency level indicators."""

    CRITICAL = "critical"
    STANDARD = "standard"
    EXTENDED = "extended"


@dataclass
class NotificationContent:
    """
    Standardized notification content structure.

    Required fields for content consistency across channels.

    Fields:
        request_id: Unique decision request ID
        company_id: Company ID for multi-tenancy context
        title: Brief title (max 100 chars)
        description: Detailed description (max 500 chars)
        metadata: Key-value pairs for context (max 5 pairs)
        urgency: Urgency level (critical, standard, extended)
        notification_type: Type of notification (initial, reminder, escalation)
        created_at: ISO 8601 timestamp (UTC)
        expires_at: ISO 8601 timestamp when request expires
        company_timezone: IANA timezone for timestamp formatting
        locale: Locale for date/time formatting (e.g., "en-US", "it-IT")
        callback_url: Optional callback URL for agent notifications
        context_payload: Optional additional context
    """

    request_id: str
    company_id: str
    title: str
    description: str
    metadata: dict[str, str]
    urgency: UrgencyLevel
    notification_type: NotificationType
    created_at: str  # ISO 8601
    expires_at: str  # ISO 8601
    company_timezone: str  # IANA timezone (e.g., "Europe/Rome")
    locale: str  # Locale for formatting (e.g., "it-IT")
    callback_url: str | None = None
    context_payload: dict[str, Any] | None = None
    environment: str | None = None  # "staging" or "production" - for environment badge in notifications
    project_name: str | None = None  # Human-readable project name for templates


@dataclass
class NotificationTarget:
    """
    Notification delivery target.

    Supports:
    - Email addresses: email:user@example.com
    - Slack channels: slack:C1234567890
    - Slack users: slack_user:U1234567890
    """

    target_type: str  # "email", "slack_channel", "slack_user"
    target_id: str  # Email address or Slack ID
    display_name: str | None = None


@dataclass
class NotificationResult:
    """
    Result of notification delivery attempt.

    Fields:
        success: Whether delivery succeeded
        message_id: Channel-specific message ID (for updates/deletes)
        error: Error message if failed
        latency_ms: Delivery latency in milliseconds
    """

    success: bool
    message_id: str | None = None
    error: str | None = None
    latency_ms: float = 0.0


class INotificationConnector(ABC):
    """
    Base interface for notification channel connectors.

    All connectors (Slack, Email, etc.) must implement this interface
    to ensure consistent notification content.

    Required Methods:
    - send_notification(): Send notification to channel
    - update_notification(): Update existing notification (e.g., after decision)
    - format_timestamp(): Format timestamp in company timezone with locale
    """

    @abstractmethod
    async def send_notification(
        self, content: NotificationContent, targets: list[NotificationTarget]
    ) -> list[NotificationResult]:
        """
        Send notification to channel.

        Args:
            content: Standardized notification content
            targets: List of delivery targets

        Returns:
            List of delivery results (one per target)

        Raises:
            NotificationError: If delivery fails
        """
        pass

    @abstractmethod
    async def update_notification(
        self,
        message_id: str,
        status: str,  # "approved", "rejected", "expired"
        decided_by: str | None = None,
        decided_at: str | None = None,
        comment: str | None = None,
    ) -> bool:
        """
        Update existing notification after decision.

        Args:
            message_id: Channel-specific message ID from send_notification()
            status: Decision status
            decided_by: User who made decision
            decided_at: ISO 8601 timestamp
            comment: Optional decision comment

        Returns:
            True if update succeeded, False otherwise
        """
        pass

    @abstractmethod
    def format_timestamp(self, iso_timestamp: str, timezone: str, locale: str) -> str:
        """
        Format ISO 8601 timestamp in company timezone with locale conventions.

        Args:
            iso_timestamp: UTC timestamp (e.g., "2025-10-27T14:30:00Z")
            timezone: IANA timezone (e.g., "Europe/Rome", "America/New_York")
            locale: Locale code (e.g., "it-IT", "en-US")

        Returns:
            Formatted timestamp string

        Examples:
            Italy (it-IT): "27/10/2025 14:30 CEST"
            US (en-US): "10/27/2025 2:30 PM EDT"
        """
        pass

    @abstractmethod
    def validate_target(self, target: NotificationTarget) -> bool:
        """
        Validate that target is supported by this connector.

        Args:
            target: Notification target to validate

        Returns:
            True if target is valid for this connector
        """
        pass

    @property
    @abstractmethod
    def channel_name(self) -> str:
        """
        Get connector channel name.

        Returns:
            Channel name (e.g., "slack", "email")
        """
        pass


class NotificationError(Exception):
    """Base exception for notification delivery errors."""

    def __init__(self, message: str, channel: str, target: str | None = None, cause: Exception | None = None):
        """
        Initialize notification error.

        Args:
            message: Error message
            channel: Channel name (e.g., "slack", "email")
            target: Target that failed (email/Slack ID)
            cause: Original exception that caused this error
        """
        super().__init__(message)
        self.channel = channel
        self.target = target
        self.cause = cause


# Utility functions for notification formatting


def get_urgency_indicator(urgency: UrgencyLevel) -> str:
    """
    Get emoji indicator for urgency level.

    Args:
        urgency: Urgency level

    Returns:
        Emoji indicator string
    """
    indicators = {UrgencyLevel.CRITICAL: "🔴", UrgencyLevel.STANDARD: "🟡", UrgencyLevel.EXTENDED: "🟢"}
    return indicators.get(urgency, "🟡")


def get_notification_type_label(notification_type: NotificationType) -> str:
    """
    Get label for notification type.

    Args:
        notification_type: Notification type

    Returns:
        Human-readable label
    """
    labels = {
        NotificationType.INITIAL: "New Request",
        NotificationType.REMINDER: "Reminder",
        NotificationType.ESCALATION: "Escalation",
    }
    return labels.get(notification_type, "Notification")


def get_time_remaining(expires_at: str) -> str | None:
    """
    Calculate human-readable time remaining until expiry.

    Args:
        expires_at: ISO 8601 timestamp

    Returns:
        Human-readable string like "~7 minutes" or None if expired/invalid
    """
    from datetime import UTC, datetime

    from dateutil import parser as date_parser

    try:
        expires_dt = date_parser.isoparse(expires_at)
        if expires_dt.tzinfo is None:
            expires_dt = expires_dt.replace(tzinfo=UTC)

        now = datetime.now(UTC)
        remaining = expires_dt - now

        if remaining.total_seconds() <= 0:
            return None

        minutes = int(remaining.total_seconds() / 60)
        if minutes < 1:
            return "< 1 minute"
        elif minutes == 1:
            return "~1 minute"
        elif minutes < 60:
            return f"~{minutes} minutes"
        else:
            hours = minutes // 60
            if hours == 1:
                return "~1 hour"
            else:
                return f"~{hours} hours"
    except Exception:
        return None
