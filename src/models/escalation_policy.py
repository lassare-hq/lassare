"""
Escalation Policy Models

Escalation policy configuration for CompanySettings and ProjectSettings.

Defines:
- EscalationPolicy: Secondary approver and urgency timing overrides
- UrgencyTimingProfile: Timing configuration for urgency levels
- SecondaryApprover: Validated secondary approver target

Configurable urgency levels and escalation behavior
"""

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class UrgencyLevel(str, Enum):
    """Urgency levels for decision requests."""

    CRITICAL = "critical"  # 2min reminder, 5min escalation, 10min total
    STANDARD = "standard"  # 15min reminder, 1hr escalation, 2.5hr total
    EXTENDED = "extended"  # 1hr reminder, 24hr escalation, 48hr total


class SecondaryApproverType(str, Enum):
    """Secondary approver target types."""

    EMAIL = "email"  # email:admin@company.com
    SLACK_CHANNEL = "slack"  # slack:C1234567890
    SLACK_USER = "slack_user"  # slack_user:U1234567890
    WEBHOOK = "webhook"  # webhook:webhook_abc123 (system approver)


class UrgencyTimingProfile(BaseModel):
    """
    Timing configuration for a specific urgency level.

    Defines reminder_minutes, escalation_minutes, and expiry_minutes
    from initial notification time (T=0).
    """

    model_config = ConfigDict(populate_by_name=True)

    reminder_minutes: int = Field(
        ..., alias="reminderMinutes", description="Minutes until reminder notification (from T=0)"
    )
    escalation_minutes: int = Field(
        ..., alias="escalationMinutes", description="Minutes until escalation to secondary approver (from T=0)"
    )
    expiry_minutes: int = Field(..., alias="expiryMinutes", description="Minutes until request expires (from T=0)")

    @field_validator("reminder_minutes", "escalation_minutes", "expiry_minutes")
    @classmethod
    def validate_positive(cls, v: int) -> int:
        """Ensure timing values are positive."""
        if v <= 0:
            raise ValueError("Timing values must be positive")
        return v

    @field_validator("escalation_minutes")
    @classmethod
    def validate_escalation_after_reminder(cls, v: int, info) -> int:
        """Ensure escalation is after reminder."""
        if "reminder_minutes" in info.data:
            if v <= info.data["reminder_minutes"]:
                raise ValueError("Escalation must occur after reminder")
        return v

    @field_validator("expiry_minutes")
    @classmethod
    def validate_expiry_after_escalation(cls, v: int, info) -> int:
        """Ensure expiry is after escalation."""
        if "escalation_minutes" in info.data:
            if v <= info.data["escalation_minutes"]:
                raise ValueError("Expiry must occur after escalation")
        return v


class SecondaryApprover(BaseModel):
    """
    Secondary approver configuration.

    Format: type:value
    - email:admin@company.com
    - slack:C1234567890 (channel)
    - slack_user:U1234567890 (DM)
    """

    model_config = ConfigDict(populate_by_name=True)

    approver_type: SecondaryApproverType = Field(..., alias="approverType", description="Type of secondary approver")
    approver_value: str = Field(
        ..., alias="approverValue", description="Approver identifier (email, channel ID, or user ID)"
    )

    @field_validator("approver_value")
    @classmethod
    def validate_approver_value(cls, v: str, info) -> str:
        """Validate approver value format based on type."""
        approver_type = info.data.get("approver_type")

        if approver_type == SecondaryApproverType.EMAIL:
            # Basic email validation
            if "@" not in v or "." not in v.split("@")[1]:
                raise ValueError(f"Invalid email format: {v}")

        elif approver_type == SecondaryApproverType.SLACK_CHANNEL:
            # Slack channel IDs start with 'C'
            if not v.startswith("C"):
                raise ValueError(f"Invalid Slack channel ID: {v} (must start with 'C')")

        elif approver_type == SecondaryApproverType.SLACK_USER:
            # Slack user IDs start with 'U'
            if not v.startswith("U"):
                raise ValueError(f"Invalid Slack user ID: {v} (must start with 'U')")

        elif approver_type == SecondaryApproverType.WEBHOOK:
            # Webhook IDs start with 'webhook_'
            if not v.startswith("webhook_"):
                raise ValueError(f"Invalid webhook ID: {v} (must start with 'webhook_')")

        return v

    @classmethod
    def from_string(cls, approver_str: str) -> "SecondaryApprover":
        """
        Parse secondary approver from string format.

        Args:
            approver_str: Format "type:value" (e.g., "email:admin@company.com")

        Returns:
            SecondaryApprover instance

        Raises:
            ValueError: If format is invalid
        """
        if ":" not in approver_str:
            raise ValueError(f"Invalid approver format: {approver_str} (expected 'type:value')")

        type_str, value = approver_str.split(":", 1)

        # Map string type to enum
        type_map = {
            "email": SecondaryApproverType.EMAIL,
            "slack": SecondaryApproverType.SLACK_CHANNEL,
            "slack_user": SecondaryApproverType.SLACK_USER,
            "webhook": SecondaryApproverType.WEBHOOK,
        }

        if type_str not in type_map:
            raise ValueError(f"Invalid approver type: {type_str} (expected: email, slack, slack_user, webhook)")

        return cls(approver_type=type_map[type_str], approver_value=value)

    def to_string(self) -> str:
        """Convert to string format: type:value."""
        return f"{self.approver_type.value}:{self.approver_value}"

    def is_person_type(self) -> bool:
        """
        Check if this is a Person approver type.

        Person types (can receive escalations):
        - email
        - slack_channel
        - slack_user

        System types (cannot receive escalations):
        - webhook

        Returns:
            True if Person type, False if System type
        """
        return self.approver_type != SecondaryApproverType.WEBHOOK

    def is_system_type(self) -> bool:
        """
        Check if this is a System approver type.

        System approvers cannot be escalation targets.

        Returns:
            True if System type (webhook), False otherwise
        """
        return self.approver_type == SecondaryApproverType.WEBHOOK


class EscalationPolicy(BaseModel):
    """
    Escalation policy configuration.

    Defines:
    - secondary_approver: Who to escalate to when primary approvers don't respond
    - urgency_overrides: Custom timing profiles for urgency levels

    Used in CompanySettings and ProjectSettings with precedence:
    1. Request-level fallback_approver (highest)
    2. ProjectSettings.escalation_policy
    3. CompanySettings.escalation_policy
    4. System defaults (lowest)
    """

    model_config = ConfigDict(populate_by_name=True)

    secondary_approver: SecondaryApprover | None = Field(
        default=None, alias="secondaryApprover", description="Default secondary approver for escalations"
    )

    urgency_overrides: dict[UrgencyLevel, UrgencyTimingProfile] | None = Field(
        default=None,
        alias="urgencyOverrides",
        description="Custom timing profiles for urgency levels (overrides system defaults)",
    )

    def get_timing_profile(self, urgency: UrgencyLevel) -> UrgencyTimingProfile | None:
        """
        Get timing profile for urgency level.

        Args:
            urgency: Urgency level

        Returns:
            Custom timing profile if configured, None otherwise (use system default)
        """
        if not self.urgency_overrides:
            return None
        return self.urgency_overrides.get(urgency)


# System default timing profiles
DEFAULT_TIMING_PROFILES: dict[UrgencyLevel, UrgencyTimingProfile] = {
    UrgencyLevel.CRITICAL: UrgencyTimingProfile(reminderMinutes=2, escalationMinutes=5, expiryMinutes=10),
    UrgencyLevel.STANDARD: UrgencyTimingProfile(
        reminderMinutes=15,
        escalationMinutes=60,
        expiryMinutes=150,  # 2.5 hours
    ),
    UrgencyLevel.EXTENDED: UrgencyTimingProfile(
        reminderMinutes=60,
        escalationMinutes=1440,  # 24 hours
        expiryMinutes=2880,  # 48 hours
    ),
}


def get_timing_profile(urgency: UrgencyLevel) -> UrgencyTimingProfile:
    """
    Get system default timing profile for urgency level.

    Args:
        urgency: Urgency level

    Returns:
        Default timing profile
    """
    return DEFAULT_TIMING_PROFILES[urgency]
