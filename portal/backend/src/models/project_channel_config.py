"""
Project Channel Configuration Model for Portal

Unified notification channel configuration for projects.

This model MUST match Gateway's model (src/models/project_channel_config.py) exactly.
Portal writes to Gateway's table, Gateway reads and executes.

Key Design Decisions (from docs/architecture/notification-channels-design.md):
1. Single source of truth in Gateway's DynamoDB table (lassare-main-{env})
2. Portal writes config directly to Gateway's table
3. POST /v1/pause requires only project_id + payload (approvers/channels resolved from config)
4. Two webhook types: project webhook (Portal config) vs request callback (per-request)
5. All notifications (email, Slack, webhook) logged as unified 'notification_sent' audit entries

DynamoDB Schema (in Gateway's table):
- PK: PROJECT#{project_id}
- SK: CHANNEL_CONFIG
- GSI1PK: COMPANY#{company_id}
- GSI1SK: CHANNEL_CONFIG#{project_id}

Unified Notification Channel Architecture
"""

from datetime import UTC, datetime
from enum import Enum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class UrgencyLevel(str, Enum):
    """Default urgency levels for decision requests."""

    CRITICAL = "critical"
    STANDARD = "standard"
    EXTENDED = "extended"


class EmailChannelConfig(BaseModel):
    """Email channel configuration."""

    model_config = ConfigDict(populate_by_name=True)

    enabled: bool = Field(default=True, description="Whether email notifications are enabled")
    recipients: list[str] = Field(
        default_factory=list,
        description="Email addresses to receive notifications (in addition to approvers with email addresses)",
    )

    @field_validator("recipients")
    @classmethod
    def validate_emails(cls, v: list[str]) -> list[str]:
        """Validate email addresses."""
        import re

        email_pattern = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")
        for email in v:
            if not email_pattern.match(email):
                raise ValueError(f"Invalid email address: {email}")
        return v


class SlackChannelConfig(BaseModel):
    """Slack channel configuration."""

    model_config = ConfigDict(populate_by_name=True)

    enabled: bool = Field(default=False, description="Whether Slack notifications are enabled")
    channel_id: str | None = Field(
        default=None,
        alias="channelId",
        description="Slack channel ID (C-prefixed) to post notifications",
    )
    workspace_id: str | None = Field(
        default=None,
        alias="workspaceId",
        description="Slack workspace ID (T-prefixed)",
    )

    @field_validator("channel_id")
    @classmethod
    def validate_channel_id(cls, v: str | None) -> str | None:
        """Validate Slack channel ID format."""
        if v is not None and not v.startswith("C"):
            raise ValueError(f"Invalid Slack channel ID format (must start with 'C'): {v}")
        return v

    @field_validator("workspace_id")
    @classmethod
    def validate_workspace_id(cls, v: str | None) -> str | None:
        """Validate Slack workspace ID format."""
        if v is not None and not v.startswith("T"):
            raise ValueError(f"Invalid Slack workspace ID format (must start with 'T'): {v}")
        return v

    @model_validator(mode="after")
    def validate_enabled_requires_ids(self) -> Self:
        """Ensure channel_id and workspace_id are set when enabled."""
        if self.enabled:
            if not self.channel_id:
                raise ValueError("channel_id is required when Slack is enabled")
            if not self.workspace_id:
                raise ValueError("workspace_id is required when Slack is enabled")
        return self


class WebhookChannelConfig(BaseModel):
    """
    Project webhook configuration (distinct from per-request callbacks).

    Project webhooks are persistent endpoints configured in Portal for
    integrations like ServiceNow, Jira, or custom systems. They fire
    for ALL decision requests in the project.

    Per-request callbacks (callback_url in POST /v1/pause) are separate
    and used by serverless agents to get notified for a specific request.
    """

    model_config = ConfigDict(populate_by_name=True)

    enabled: bool = Field(default=False, description="Whether project webhook is enabled")
    url: str | None = Field(default=None, description="HTTPS endpoint to receive webhook POSTs")
    secret: str | None = Field(
        default=None,
        description="HMAC signing secret (stored directly for Portal, not in Secrets Manager)",
    )
    events: list[str] = Field(
        default_factory=lambda: ["request.decided", "request.expired"],
        description="Events to trigger webhook (request.created, request.decided, request.expired, request.escalated)",
    )

    @field_validator("url")
    @classmethod
    def validate_https(cls, v: str | None) -> str | None:
        """Ensure webhook URL uses HTTPS."""
        if v is not None and not v.startswith("https://"):
            raise ValueError("Webhook URL must use HTTPS")
        return v

    @model_validator(mode="after")
    def validate_enabled_requires_url(self) -> Self:
        """Ensure URL is set when enabled."""
        if self.enabled:
            if not self.url:
                raise ValueError("url is required when webhook is enabled")
        return self


class ChannelsConfig(BaseModel):
    """Combined channel configuration."""

    model_config = ConfigDict(populate_by_name=True)

    email: EmailChannelConfig = Field(default_factory=EmailChannelConfig)
    slack: SlackChannelConfig = Field(default_factory=SlackChannelConfig)
    webhook: WebhookChannelConfig = Field(default_factory=WebhookChannelConfig)


class EscalationConfig(BaseModel):
    """Escalation configuration for the project."""

    model_config = ConfigDict(populate_by_name=True)

    secondary_approver: str | None = Field(
        default=None,
        alias="secondaryApprover",
        description="Email address or Slack user ID for escalation",
    )
    reminder_minutes: int = Field(
        default=30,
        alias="reminderMinutes",
        ge=5,
        le=1440,
        description="Minutes before sending reminder (5-1440)",
    )
    escalation_minutes: int = Field(
        default=60,
        alias="escalationMinutes",
        ge=10,
        le=2880,
        description="Minutes before escalating to secondary approver (10-2880)",
    )

    @model_validator(mode="after")
    def validate_escalation_after_reminder(self) -> Self:
        """Ensure escalation happens after reminder."""
        if self.escalation_minutes <= self.reminder_minutes:
            raise ValueError("escalation_minutes must be greater than reminder_minutes")
        return self


class ProjectChannelConfig(BaseModel):
    """
    Project-level notification channel configuration.

    This is the single source of truth for how notifications are delivered
    for a project. It includes:
    - Approvers: Who can approve/reject requests
    - Channels: How to notify (email, Slack, webhook)
    - Escalation: What happens if no response
    - Default urgency: Standard urgency level for requests

    Portal writes this config directly to Gateway's table.
    POST /v1/pause resolves approvers and channels from this config.
    """

    model_config = ConfigDict(populate_by_name=True)

    # Identifiers
    project_id: str = Field(..., alias="projectId", description="Unique project identifier")
    company_id: str = Field(..., alias="companyId", description="Company that owns this project (multi-tenancy)")

    # Approvers - who can approve/reject requests for this project
    approvers: list[str] = Field(
        default_factory=list,
        description="Approvers for this project. Formats: email address, slack:U123..., slack:C123...",
    )

    # Channel configuration
    channels: ChannelsConfig = Field(
        default_factory=ChannelsConfig,
        description="Notification channel settings (email, Slack, webhook)",
    )

    # Escalation configuration
    escalation: EscalationConfig = Field(
        default_factory=EscalationConfig,
        description="Escalation settings (secondary approver, timing)",
    )

    # Default urgency for requests
    urgency_default: UrgencyLevel = Field(
        default=UrgencyLevel.STANDARD,
        alias="urgencyDefault",
        description="Default urgency level for requests (critical, standard, extended)",
    )

    # Timestamps
    created_at: str = Field(..., alias="createdAt", description="ISO 8601 timestamp of creation")
    updated_at: str = Field(..., alias="updatedAt", description="ISO 8601 timestamp of last update")

    # Metadata
    created_by: str | None = Field(default=None, alias="createdBy", description="User ID who created this config")
    updated_by: str | None = Field(default=None, alias="updatedBy", description="User ID who last updated this config")

    @field_validator("approvers")
    @classmethod
    def validate_approvers(cls, v: list[str]) -> list[str]:
        """Validate approver formats."""
        import re

        email_pattern = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")
        slack_user_pattern = re.compile(r"^slack:U[A-Z0-9]+$")
        slack_channel_pattern = re.compile(r"^slack:C[A-Z0-9]+$")

        for approver in v:
            if not (
                email_pattern.match(approver)
                or slack_user_pattern.match(approver)
                or slack_channel_pattern.match(approver)
            ):
                raise ValueError(
                    f"Invalid approver format: {approver}. "
                    "Must be email address, slack:U... (user), or slack:C... (channel)"
                )
        return v

    def to_dynamodb_item(self) -> dict:
        """
        Convert to DynamoDB item format.

        Returns:
            DynamoDB item with PK, SK, GSI1PK, GSI1SK
        """
        return {
            "PK": f"PROJECT#{self.project_id}",
            "SK": "CHANNEL_CONFIG",
            "GSI1PK": f"COMPANY#{self.company_id}",
            "GSI1SK": f"CHANNEL_CONFIG#{self.project_id}",
            "EntityType": "PROJECT_CHANNEL_CONFIG",
            "project_id": self.project_id,
            "company_id": self.company_id,
            "approvers": self.approvers,
            "channels": {
                "email": {
                    "enabled": self.channels.email.enabled,
                    "recipients": self.channels.email.recipients,
                },
                "slack": {
                    "enabled": self.channels.slack.enabled,
                    "channel_id": self.channels.slack.channel_id,
                    "workspace_id": self.channels.slack.workspace_id,
                },
                "webhook": {
                    "enabled": self.channels.webhook.enabled,
                    "url": self.channels.webhook.url,
                    "secret": self.channels.webhook.secret,
                    "events": self.channels.webhook.events,
                },
            },
            "escalation": {
                "secondary_approver": self.escalation.secondary_approver,
                "reminder_minutes": self.escalation.reminder_minutes,
                "escalation_minutes": self.escalation.escalation_minutes,
            },
            "urgency_default": self.urgency_default.value,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "created_by": self.created_by,
            "updated_by": self.updated_by,
        }

    @classmethod
    def from_dynamodb_item(cls, item: dict) -> "ProjectChannelConfig":
        """
        Create ProjectChannelConfig from DynamoDB item.

        Args:
            item: DynamoDB item dictionary

        Returns:
            ProjectChannelConfig instance
        """
        channels_data = item.get("channels", {})
        escalation_data = item.get("escalation", {})

        # Parse channels
        email_config = EmailChannelConfig(
            enabled=channels_data.get("email", {}).get("enabled", True),
            recipients=channels_data.get("email", {}).get("recipients", []),
        )

        slack_data = channels_data.get("slack", {})
        slack_config = SlackChannelConfig(
            enabled=slack_data.get("enabled", False),
            channelId=slack_data.get("channel_id"),
            workspaceId=slack_data.get("workspace_id"),
        )

        webhook_data = channels_data.get("webhook", {})
        webhook_config = WebhookChannelConfig(
            enabled=webhook_data.get("enabled", False),
            url=webhook_data.get("url"),
            secret=webhook_data.get("secret"),
            events=webhook_data.get("events", ["request.decided", "request.expired"]),
        )

        channels = ChannelsConfig(
            email=email_config,
            slack=slack_config,
            webhook=webhook_config,
        )

        # Parse escalation
        escalation = EscalationConfig(
            secondaryApprover=escalation_data.get("secondary_approver"),
            reminderMinutes=escalation_data.get("reminder_minutes", 30),
            escalationMinutes=escalation_data.get("escalation_minutes", 60),
        )

        return cls(
            projectId=item["project_id"],
            companyId=item["company_id"],
            approvers=item.get("approvers", []),
            channels=channels,
            escalation=escalation,
            urgencyDefault=UrgencyLevel(item.get("urgency_default", "standard")),
            createdAt=item["created_at"],
            updatedAt=item["updated_at"],
            createdBy=item.get("created_by"),
            updatedBy=item.get("updated_by"),
        )

    def get_enabled_channels(self) -> list[str]:
        """Get list of enabled channel types."""
        enabled = []
        if self.channels.email.enabled:
            enabled.append("email")
        if self.channels.slack.enabled:
            enabled.append("slack")
        if self.channels.webhook.enabled:
            enabled.append("webhook")
        return enabled

    def get_email_recipients(self) -> list[str]:
        """Get all email recipients (approvers with email + explicit recipients)."""
        import re

        email_pattern = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")
        recipients = set()

        # Add explicit recipients
        recipients.update(self.channels.email.recipients)

        # Add approvers who are email addresses
        for approver in self.approvers:
            if email_pattern.match(approver):
                recipients.add(approver)

        return list(recipients)

    def get_slack_user_ids(self) -> list[str]:
        """Get Slack user IDs from approvers."""
        import re

        slack_user_pattern = re.compile(r"^slack:(U[A-Z0-9]+)$")
        user_ids = []

        for approver in self.approvers:
            match = slack_user_pattern.match(approver)
            if match:
                user_ids.append(match.group(1))

        return user_ids

    @classmethod
    def create_default(cls, project_id: str, company_id: str, created_by: str | None = None) -> "ProjectChannelConfig":
        """
        Create a default ProjectChannelConfig for a new project.

        Args:
            project_id: Project identifier
            company_id: Company identifier
            created_by: User who created the config

        Returns:
            New ProjectChannelConfig with default settings
        """
        now = datetime.now(UTC).isoformat()
        return cls(
            projectId=project_id,
            companyId=company_id,
            approvers=[],
            channels=ChannelsConfig(),
            escalation=EscalationConfig(),
            urgencyDefault=UrgencyLevel.STANDARD,
            createdAt=now,
            updatedAt=now,
            createdBy=created_by,
            updatedBy=created_by,
        )


# API Request/Response models for channel config endpoints
class ChannelConfigUpdateRequest(BaseModel):
    """Request body for updating project channel configuration."""

    model_config = ConfigDict(populate_by_name=True)

    approvers: list[str] | None = Field(default=None, description="List of approvers")
    channels: ChannelsConfig | None = Field(default=None, description="Channel settings")
    escalation: EscalationConfig | None = Field(default=None, description="Escalation settings")
    urgency_default: UrgencyLevel | None = Field(default=None, alias="urgencyDefault", description="Default urgency")


class ChannelConfigResponse(BaseModel):
    """Response body for project channel configuration."""

    model_config = ConfigDict(populate_by_name=True)

    project_id: str = Field(..., alias="projectId")
    company_id: str = Field(..., alias="companyId")
    approvers: list[str]
    channels: ChannelsConfig
    escalation: EscalationConfig
    urgency_default: UrgencyLevel = Field(..., alias="urgencyDefault")
    created_at: str = Field(..., alias="createdAt")
    updated_at: str = Field(..., alias="updatedAt")
    created_by: str | None = Field(default=None, alias="createdBy")
    updated_by: str | None = Field(default=None, alias="updatedBy")

    @classmethod
    def from_model(cls, config: ProjectChannelConfig) -> "ChannelConfigResponse":
        """Create response from ProjectChannelConfig model."""
        # Convert nested models to dicts to avoid Pydantic type validation issues
        # when models are imported from different paths
        channels_data = config.channels.model_dump() if hasattr(config.channels, 'model_dump') else config.channels
        escalation_data = config.escalation.model_dump() if hasattr(config.escalation, 'model_dump') else config.escalation

        return cls(
            projectId=config.project_id,
            companyId=config.company_id,
            approvers=config.approvers,
            channels=channels_data,
            escalation=escalation_data,
            urgencyDefault=config.urgency_default,
            createdAt=config.created_at,
            updatedAt=config.updated_at,
            createdBy=config.created_by,
            updatedBy=config.updated_by,
        )
