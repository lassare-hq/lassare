"""
Approver Domain Model

Represents an approver in the company-level Approver Directory.
Approvers must be verified before they can be assigned to approval policies.

DynamoDB Schema:
- PK: COMPANY#{company_id}
- SK: APPROVER#{approver_id}
- GSI4PK: APPROVER#STATUS#{status} (for querying by status across company)
- GSI4SK: COMPANY#{company_id}#{approver_id}

Implements: Approver Directory model
"""

from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ApproverType(str, Enum):
    """
    Approver type classification.

    - PERSON: Traditional approver - notified via email/Slack, approves directly
    - SYSTEM: External system integration - receives webhook notification,
              external system handles human interaction and calls POST /v1/decision

    Examples:
    - Person: alice-cfo, finance-team (direct human approvers)
    - System: servicenow-tickets, jira-approvals (ITSM integrations)
    """

    PERSON = "person"  # Default - notified via channels (email, Slack)
    SYSTEM = "system"  # Webhook-based - external system receives notification


class ApproverStatus(str, Enum):
    """
    Approver lifecycle status.

    Transitions:
    - draft → pending_verify (on send verification)
    - pending_verify → verified (all channels verified OR webhook test succeeds)
    - pending_verify → expired (7 days timeout)
    - pending_verify → declined (approver explicitly declines)
    - verified → removed (soft delete)
    - expired → pending_verify (resend verification)
    - draft → removed (delete before verification sent)
    """

    DRAFT = "draft"  # Just created, verification not yet sent
    PENDING_VERIFY = "pending_verify"  # Verification sent, awaiting response
    VERIFIED = "verified"  # All channels verified (person) or webhook test passed (system)
    EXPIRED = "expired"  # Verification expired (7 days), can resend
    DECLINED = "declined"  # Approver explicitly declined
    REMOVED = "removed"  # Soft-deleted by admin


class ChannelType(str, Enum):
    """Notification channel types for approvers."""

    EMAIL = "email"
    SLACK_USER = "slack_user"
    SLACK_CHANNEL = "slack_channel"
    # Microsoft Teams integration
    TEAMS_USER = "teams_user"
    TEAMS_CHANNEL = "teams_channel"


class ChannelStatus(str, Enum):
    """Verification status for individual channels."""

    PENDING = "pending"  # Verification not yet completed
    VERIFIED = "verified"  # Channel verified successfully
    BOUNCED = "bounced"  # Email bounced (for email channels)
    FAILED = "failed"  # Verification failed (for Slack channels)


class EmailChannel(BaseModel):
    """Email notification channel configuration."""

    model_config = ConfigDict(populate_by_name=True)

    type: ChannelType = Field(default=ChannelType.EMAIL, description="Channel type (always 'email')")
    email: str = Field(..., description="Email address")
    status: ChannelStatus = Field(default=ChannelStatus.PENDING, description="Verification status")
    verified_at: str | None = Field(
        default=None, alias="verifiedAt", description="ISO 8601 timestamp when channel was verified"
    )
    verification_token: str | None = Field(
        default=None, alias="verificationToken", description="Token for email verification link"
    )
    is_primary: bool = Field(
        default=False, alias="isPrimary", description="Whether this is the primary notification channel"
    )

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        """Basic email format validation."""
        if "@" not in v or "." not in v.split("@")[-1]:
            raise ValueError("Invalid email format")
        return v.lower().strip()


class SlackUserChannel(BaseModel):
    """Slack user (DM) notification channel configuration."""

    model_config = ConfigDict(populate_by_name=True)

    type: ChannelType = Field(default=ChannelType.SLACK_USER, description="Channel type (always 'slack_user')")
    slack_user_id: str = Field(..., alias="slackUserId", description="Slack user ID (U0123...)")
    slack_workspace_id: str = Field(..., alias="slackWorkspaceId", description="Slack workspace ID (T0123...)")
    status: ChannelStatus = Field(default=ChannelStatus.PENDING, description="Verification status")
    verified_at: str | None = Field(
        default=None, alias="verifiedAt", description="ISO 8601 timestamp when channel was verified"
    )
    is_primary: bool = Field(
        default=False, alias="isPrimary", description="Whether this is the primary notification channel"
    )

    @field_validator("slack_user_id")
    @classmethod
    def validate_slack_user_id(cls, v: str) -> str:
        """Validate Slack user ID format."""
        if not v.startswith("U"):
            raise ValueError("Slack user ID must start with 'U'")
        return v

    @field_validator("slack_workspace_id")
    @classmethod
    def validate_slack_workspace_id(cls, v: str) -> str:
        """Validate Slack workspace ID format."""
        if not v.startswith("T"):
            raise ValueError("Slack workspace ID must start with 'T'")
        return v


class SlackChannelChannel(BaseModel):
    """Slack channel notification channel configuration."""

    model_config = ConfigDict(populate_by_name=True)

    type: ChannelType = Field(default=ChannelType.SLACK_CHANNEL, description="Channel type (always 'slack_channel')")
    slack_channel_id: str = Field(..., alias="slackChannelId", description="Slack channel ID (C0123...)")
    slack_workspace_id: str = Field(..., alias="slackWorkspaceId", description="Slack workspace ID (T0123...)")
    status: ChannelStatus = Field(default=ChannelStatus.PENDING, description="Verification status")
    verified_at: str | None = Field(
        default=None, alias="verifiedAt", description="ISO 8601 timestamp when channel was verified"
    )
    is_primary: bool = Field(
        default=False, alias="isPrimary", description="Whether this is the primary notification channel"
    )

    @field_validator("slack_channel_id")
    @classmethod
    def validate_slack_channel_id(cls, v: str) -> str:
        """Validate Slack channel ID format."""
        if not v.startswith("C"):
            raise ValueError("Slack channel ID must start with 'C'")
        return v

    @field_validator("slack_workspace_id")
    @classmethod
    def validate_slack_workspace_id(cls, v: str) -> str:
        """Validate Slack workspace ID format."""
        if not v.startswith("T"):
            raise ValueError("Slack workspace ID must start with 'T'")
        return v


# Microsoft Teams channel types


class TeamsUserChannel(BaseModel):
    """Microsoft Teams user (DM) notification channel configuration."""

    model_config = ConfigDict(populate_by_name=True)

    type: ChannelType = Field(default=ChannelType.TEAMS_USER, description="Channel type (always 'teams_user')")
    teams_user_id: str = Field(
        ..., alias="teamsUserId", description="Azure AD user ID (GUID) or UPN (user@domain.com)"
    )
    teams_tenant_id: str = Field(..., alias="teamsTenantId", description="Azure AD tenant ID (GUID)")
    display_name: str | None = Field(
        default=None, alias="displayName", description="User display name from Azure AD"
    )
    status: ChannelStatus = Field(default=ChannelStatus.PENDING, description="Verification status")
    verified_at: str | None = Field(
        default=None, alias="verifiedAt", description="ISO 8601 timestamp when channel was verified"
    )
    is_primary: bool = Field(
        default=False, alias="isPrimary", description="Whether this is the primary notification channel"
    )


class TeamsChannelChannel(BaseModel):
    """Microsoft Teams channel notification channel configuration."""

    model_config = ConfigDict(populate_by_name=True)

    type: ChannelType = Field(default=ChannelType.TEAMS_CHANNEL, description="Channel type (always 'teams_channel')")
    teams_channel_id: str = Field(
        ..., alias="teamsChannelId", description="Teams channel ID (format: 19:xxx@thread.tacv2)"
    )
    teams_team_id: str = Field(..., alias="teamsTeamId", description="Teams team ID (GUID)")
    teams_tenant_id: str = Field(..., alias="teamsTenantId", description="Azure AD tenant ID (GUID)")
    display_name: str | None = Field(
        default=None, alias="displayName", description="Channel display name from Teams"
    )
    status: ChannelStatus = Field(default=ChannelStatus.PENDING, description="Verification status")
    verified_at: str | None = Field(
        default=None, alias="verifiedAt", description="ISO 8601 timestamp when channel was verified"
    )
    is_primary: bool = Field(
        default=False, alias="isPrimary", description="Whether this is the primary notification channel"
    )


# Union type for all channel types
ApproverChannel = EmailChannel | SlackUserChannel | SlackChannelChannel | TeamsUserChannel | TeamsChannelChannel


class Approver(BaseModel):
    """
    Approver entity for company-level Approver Directory.

    Approvers are verified individuals or groups who can respond to
    approval requests. They must complete verification before being
    assigned to approval policies.

    Key features:
    - Multiple notification channels (email, Slack user, Slack channel)
    - Per-channel verification status
    - Full lifecycle management (draft → verified → removed)
    - Soft delete with 90-day retention

    Example:
        approver = Approver(
            approver_id="john-cfo",
            company_id="comp_abc123",
            display_name="John Smith (CFO)",
            channels=[
                EmailChannel(email="john@example.com"),
                SlackUserChannel(slack_user_id="U123456", slack_workspace_id="T789012")
            ]
        )
    """

    model_config = ConfigDict(populate_by_name=True)

    # Core identifiers
    approver_id: str = Field(
        ...,
        alias="approverId",
        min_length=1,
        max_length=50,
        description="Unique approver ID within company (e.g., 'john-cfo', 'finance-team')",
    )
    company_id: str = Field(..., alias="companyId", description="Parent company ID")
    display_name: str = Field(
        ...,
        alias="displayName",
        min_length=1,
        max_length=100,
        description="Human-readable name (e.g., 'John Smith (CFO)')",
    )

    # Approver type (person vs system)
    approver_type: ApproverType = Field(
        default=ApproverType.PERSON,
        alias="approverType",
        description="Approver type: 'person' (email/Slack channels) or 'system' (webhook)",
    )

    # Status
    status: ApproverStatus = Field(
        default=ApproverStatus.DRAFT, description="Approver lifecycle status"
    )

    # Webhook ID for system approvers
    # Only used when approver_type == SYSTEM
    # References project webhook: PK=COMPANY#{company_id}, SK=PROJECT#{project_id}#WEBHOOK#{webhook_id}
    webhook_id: str | None = Field(
        default=None,
        alias="webhookId",
        description="Webhook ID for system approvers (required if approver_type='system')",
    )

    # Notification channels (required for person approvers, must be empty for system approvers)
    channels: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Notification channels for person approvers (email, slack_user, slack_channel)",
    )

    # Lifecycle timestamps
    created_at: str = Field(..., alias="createdAt", description="ISO 8601 timestamp of creation")
    created_by: str = Field(..., alias="createdBy", description="Email of admin who created this approver")
    updated_at: str | None = Field(
        default=None, alias="updatedAt", description="ISO 8601 timestamp of last update"
    )

    # Verification timestamps
    verification_sent_at: str | None = Field(
        default=None, alias="verificationSentAt", description="ISO 8601 timestamp when verification was sent"
    )
    verification_expires_at: str | None = Field(
        default=None, alias="verificationExpiresAt", description="ISO 8601 timestamp when verification expires (7 days)"
    )
    verified_at: str | None = Field(
        default=None, alias="verifiedAt", description="ISO 8601 timestamp when ALL channels were verified"
    )

    # Removal tracking
    removed_at: str | None = Field(
        default=None, alias="removedAt", description="ISO 8601 timestamp when removed (soft delete)"
    )
    removed_by: str | None = Field(
        default=None, alias="removedBy", description="Email of admin who removed this approver"
    )
    removal_reason: str | None = Field(
        default=None, alias="removalReason", description="Optional reason for removal"
    )

    # Environment-scoped resources
    # For Person approvers: own field (null, staging, production)
    # For System approvers: inherited from webhook (no own field - use get_effective_environment())
    environment_id: str | None = Field(
        default=None,
        alias="environmentId",
        description="Environment scope: null (all environments), 'staging', or 'production'. "
        "Only used for Person approvers; System approvers inherit from webhook.",
    )
    linked_approver_id: str | None = Field(
        default=None,
        alias="linkedApproverId",
        description="ID of linked approver (e.g., staging → production mapping) for promotion tracking",
    )

    @field_validator("approver_id")
    @classmethod
    def validate_approver_id(cls, v: str) -> str:
        """Validate approver_id format (slug-like)."""
        import re

        if not re.match(r"^[a-z0-9][a-z0-9-]*[a-z0-9]$|^[a-z0-9]$", v):
            raise ValueError(
                "approver_id must be lowercase alphanumeric with hyphens, "
                "cannot start or end with hyphen"
            )
        return v

    @field_validator("status", mode="before")
    @classmethod
    def validate_status(cls, v: Any) -> ApproverStatus:
        """Validate status is a valid ApproverStatus."""
        if isinstance(v, str):
            return ApproverStatus(v)
        return v

    @field_validator("approver_type", mode="before")
    @classmethod
    def validate_approver_type(cls, v: Any) -> ApproverType:
        """Validate approver_type is a valid ApproverType."""
        if isinstance(v, str):
            return ApproverType(v)
        return v

    def is_person(self) -> bool:
        """Check if this is a person approver (notified via email/Slack)."""
        return self.approver_type == ApproverType.PERSON

    def is_system(self) -> bool:
        """Check if this is a system approver (notified via webhook)."""
        return self.approver_type == ApproverType.SYSTEM

    def get_effective_environment(self, webhook_environment_id: str | None = None) -> str | None:
        """
        Get the effective environment for this approver.

        For Person approvers: Returns own environment_id field.
        For System approvers: Returns the webhook's environment_id (passed as parameter).

        Args:
            webhook_environment_id: Environment ID of the linked webhook (required for system approvers)

        Returns:
            Environment ID: None (all environments), "staging", or "production"
        """
        if self.is_person():
            return self.environment_id
        elif self.is_system():
            # System approvers inherit environment from their webhook
            return webhook_environment_id
        return None

    def is_environment_compatible(
        self, policy_environment: str, webhook_environment_id: str | None = None
    ) -> bool:
        """
        Check if approver is compatible with a policy's environment.

        Compatibility rules:
        - environment_id=None (global) → Compatible with all policies
        - environment_id="staging" → Only compatible with staging policies
        - environment_id="production" → Only compatible with production policies

        Args:
            policy_environment: The policy's environment ("staging" or "production")
            webhook_environment_id: For system approvers, the webhook's environment

        Returns:
            True if approver can be assigned to a policy in that environment
        """
        approver_env = self.get_effective_environment(webhook_environment_id)

        # Global approvers (env=null) are compatible with all environments
        if approver_env is None:
            return True

        # Environment-specific approvers must match
        return approver_env == policy_environment

    def is_verified(self) -> bool:
        """Check if approver is verified and can be assigned to policies."""
        return self.status == ApproverStatus.VERIFIED

    def is_assignable(self) -> bool:
        """Check if approver can be assigned to a policy (only verified approvers)."""
        return self.status == ApproverStatus.VERIFIED

    def can_send_verification(self, cooldown_minutes: int = 5) -> bool:
        """
        Check if verification can be sent.

        Allows: draft, pending_verify (with cooldown), or expired status.
        For pending_verify, enforces a cooldown to prevent email spam.

        Args:
            cooldown_minutes: Minimum minutes between resends (default 5)

        Returns:
            True if verification can be sent
        """
        if self.status not in (ApproverStatus.DRAFT, ApproverStatus.PENDING_VERIFY, ApproverStatus.EXPIRED):
            return False

        # For pending_verify, check cooldown since last send
        if self.status == ApproverStatus.PENDING_VERIFY and self.verification_sent_at:
            try:
                sent_at = datetime.fromisoformat(self.verification_sent_at.replace("Z", "+00:00"))
                cooldown_expires = sent_at + timedelta(minutes=cooldown_minutes)
                if datetime.now(UTC) < cooldown_expires:
                    return False
            except (ValueError, AttributeError):
                pass

        return True

    def minutes_until_resend(self, cooldown_minutes: int = 5) -> int:
        """
        Get minutes remaining until verification can be resent.

        Args:
            cooldown_minutes: Cooldown period in minutes

        Returns:
            Minutes until resend allowed, 0 if can resend now
        """
        if self.status != ApproverStatus.PENDING_VERIFY or not self.verification_sent_at:
            return 0

        try:
            sent_at = datetime.fromisoformat(self.verification_sent_at.replace("Z", "+00:00"))
            cooldown_expires = sent_at + timedelta(minutes=cooldown_minutes)
            remaining = cooldown_expires - datetime.now(UTC)
            if remaining.total_seconds() > 0:
                return int(remaining.total_seconds() / 60) + 1
        except (ValueError, AttributeError):
            pass

        return 0

    def can_edit(self) -> bool:
        """Check if approver can be edited (only draft or verified)."""
        return self.status in (ApproverStatus.DRAFT, ApproverStatus.VERIFIED)

    def is_verification_expired(self) -> bool:
        """Check if verification has expired (7 days)."""
        if not self.verification_expires_at:
            return False

        try:
            expires = datetime.fromisoformat(self.verification_expires_at.replace("Z", "+00:00"))
            return datetime.now(expires.tzinfo) > expires
        except (ValueError, AttributeError):
            return False

    def all_channels_verified(self) -> bool:
        """
        Check if all channels have been verified.

        For person approvers: All notification channels must be verified.
        For system approvers: This method returns False (use is_webhook_verified instead).
        """
        # System approvers don't have channels to verify
        if self.is_system():
            return False

        if not self.channels:
            return False

        for channel in self.channels:
            if channel.get("status") != ChannelStatus.VERIFIED.value:
                return False

        return True

    def is_ready_for_verification(self) -> bool:
        """
        Check if approver is properly configured and ready for verification.

        For person approvers: Must have at least one channel.
        For system approvers: Must have webhook_id set.
        """
        if self.is_system():
            return self.webhook_id is not None and len(self.webhook_id) > 0
        else:
            return len(self.channels) > 0

    def validate_configuration(self) -> tuple[bool, str | None]:
        """
        Validate approver configuration based on type.

        Returns:
            Tuple of (is_valid, error_message)
        """
        if self.is_system():
            # System approvers must have webhook_id, no channels
            if not self.webhook_id:
                return False, "System approvers must have a webhook_id"
            if self.channels and len(self.channels) > 0:
                return False, "System approvers cannot have notification channels"
        else:
            # Person approvers must have channels, no webhook_id
            if not self.channels or len(self.channels) == 0:
                return False, "Person approvers must have at least one notification channel"
            if self.webhook_id:
                return False, "Person approvers cannot have a webhook_id"

        return True, None

    def get_verified_channels(self) -> list[dict[str, Any]]:
        """Get list of verified channels only."""
        return [
            channel for channel in self.channels
            if channel.get("status") == ChannelStatus.VERIFIED.value
        ]

    def get_pending_channels(self) -> list[dict[str, Any]]:
        """Get list of channels still pending verification."""
        return [
            channel for channel in self.channels
            if channel.get("status") == ChannelStatus.PENDING.value
        ]

    def get_primary_channel(self) -> dict[str, Any] | None:
        """
        Get the primary notification channel.

        Returns:
            Primary channel dict, or first channel if none marked as primary,
            or None if no channels exist.
        """
        if not self.channels:
            return None

        # Find explicitly marked primary channel
        for channel in self.channels:
            if channel.get("isPrimary") or channel.get("is_primary"):
                return channel

        # Default to first channel if none marked as primary
        return self.channels[0]

    def get_channels_ordered_by_priority(self) -> list[dict[str, Any]]:
        """
        Get channels ordered by priority (primary first, then others).

        This is used by notification worker for ordered delivery with fallback.

        Returns:
            List of channels with primary channel first
        """
        if not self.channels:
            return []

        primary = []
        secondary = []

        for channel in self.channels:
            if channel.get("isPrimary") or channel.get("is_primary"):
                primary.append(channel)
            else:
                secondary.append(channel)

        return primary + secondary

    def set_primary_channel(self, channel_index: int) -> None:
        """
        Set a channel as primary by index.

        Args:
            channel_index: Index of the channel to set as primary

        Raises:
            IndexError: If channel_index is out of bounds
        """
        if channel_index < 0 or channel_index >= len(self.channels):
            raise IndexError(f"Channel index {channel_index} out of bounds")

        # Clear existing primary flags
        for channel in self.channels:
            channel["isPrimary"] = False
            if "is_primary" in channel:
                channel["is_primary"] = False

        # Set new primary
        self.channels[channel_index]["isPrimary"] = True


def parse_channel(channel_data: dict[str, Any]) -> ApproverChannel:
    """
    Parse a channel dictionary into the appropriate channel type.

    Args:
        channel_data: Dictionary with channel configuration

    Returns:
        Typed channel model (EmailChannel, SlackUserChannel, SlackChannelChannel,
        TeamsUserChannel, or TeamsChannelChannel)

    Raises:
        ValueError: If channel type is unknown or data is invalid
    """
    channel_type = channel_data.get("type")

    if channel_type == ChannelType.EMAIL.value or channel_type == ChannelType.EMAIL:
        return EmailChannel(**channel_data)
    elif channel_type == ChannelType.SLACK_USER.value or channel_type == ChannelType.SLACK_USER:
        return SlackUserChannel(**channel_data)
    elif channel_type == ChannelType.SLACK_CHANNEL.value or channel_type == ChannelType.SLACK_CHANNEL:
        return SlackChannelChannel(**channel_data)
    # Microsoft Teams channels
    elif channel_type == ChannelType.TEAMS_USER.value or channel_type == ChannelType.TEAMS_USER:
        return TeamsUserChannel(**channel_data)
    elif channel_type == ChannelType.TEAMS_CHANNEL.value or channel_type == ChannelType.TEAMS_CHANNEL:
        return TeamsChannelChannel(**channel_data)
    else:
        raise ValueError(f"Unknown channel type: {channel_type}")


# Example usage:
"""
from portal.backend.src.models.approver import (
    Approver, ApproverType, ApproverStatus, EmailChannel, SlackUserChannel, ChannelStatus
)
from datetime import datetime, UTC

# Create PERSON approver with email and Slack channels
person_approver = Approver(
    approver_id="john-cfo",
    company_id="comp_abc123",
    display_name="John Smith (CFO)",
    approver_type=ApproverType.PERSON,  # Default, can be omitted
    channels=[
        {
            "type": "email",
            "email": "john@example.com",
            "status": "pending"
        },
        {
            "type": "slack_user",
            "slackUserId": "U123456789",
            "slackWorkspaceId": "T987654321",
            "status": "pending"
        }
    ],
    created_at=datetime.now(UTC).isoformat(),
    created_by="admin@example.com"
)

# Check status
if person_approver.can_send_verification():
    # Send verification emails/Slack messages
    pass

# After verification complete
if person_approver.all_channels_verified():
    # Update status to verified
    pass

# Check if can be assigned to policy
if person_approver.is_assignable():
    # Can be added to approval policy
    pass

# Create SYSTEM approver with webhook
# System approvers notify external systems (ServiceNow, Jira) via webhook
system_approver = Approver(
    approver_id="servicenow-tickets",
    company_id="comp_abc123",
    display_name="ServiceNow Ticket System",
    approver_type=ApproverType.SYSTEM,
    webhook_id="webhook_xyz789",  # References project webhook
    channels=[],  # System approvers have no notification channels
    created_at=datetime.now(UTC).isoformat(),
    created_by="admin@example.com"
)

# Validate configuration
is_valid, error = system_approver.validate_configuration()
if not is_valid:
    raise ValueError(error)

# Check type
if system_approver.is_system():
    # Notify via webhook, not email/Slack
    pass
"""
