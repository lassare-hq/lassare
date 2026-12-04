"""
Project Settings Model

Project-level configuration settings with channel and escalation policy overrides.

Provides:
- Project-specific notification channel preferences
- Project-specific escalation policy (overrides company defaults)
- Multi-tenancy via company_id reference

Configuration Precedence:
1. Request-level fallback_approver (highest)
2. ProjectSettings.escalation_policy
3. CompanySettings.escalation_policy
4. System defaults (lowest)

DynamoDB Schema:
- PK: PROJ#{project_id}
- SK: SETTINGS
- GSI1PK: COMPANY#{company_id}
- GSI1SK: PROJ_SETTINGS#{project_id}
"""

from pydantic import BaseModel, ConfigDict, Field

from src.models.escalation_policy import EscalationPolicy


class ProjectSettings(BaseModel):
    """
    Project-level configuration settings.

    Allows projects to override company-level defaults for:
    - Notification channels
    - Escalation policies
    - Timezone preferences
    """

    model_config = ConfigDict(populate_by_name=True)

    # Identifiers
    project_id: str = Field(..., alias="projectId", description="Unique project identifier")
    company_id: str = Field(..., alias="companyId", description="Company that owns this project (for multi-tenancy)")

    # Channel overrides
    notification_channels: list[str] | None = Field(
        default=None,
        alias="notificationChannels",
        description="Project-specific notification channels (overrides company defaults). Example: ['slack', 'email']",
    )

    # Escalation policy override
    escalation_policy: EscalationPolicy | None = Field(
        default=None,
        alias="escalationPolicy",
        description="Project-specific escalation policy (overrides company default). "
        "Includes secondary_approver and urgency_overrides",
    )

    # Timezone override
    timezone: str | None = Field(
        default=None,
        alias="timezone",
        description="Project-specific IANA timezone (overrides company default). "
        "Example: 'Europe/Rome', 'America/New_York'",
    )

    # Timestamps
    created_at: str = Field(..., alias="createdAt", description="ISO 8601 timestamp of settings creation")
    updated_at: str = Field(..., alias="updatedAt", description="ISO 8601 timestamp of last update")

    # Optional metadata
    created_by: str | None = Field(default=None, alias="createdBy", description="User ID who created these settings")
    updated_by: str | None = Field(
        default=None, alias="updatedBy", description="User ID who last updated these settings"
    )

    def to_dynamodb_item(self) -> dict:
        """
        Convert to DynamoDB item format.

        Returns:
            DynamoDB item with PK, SK, GSI1PK, GSI1SK
        """
        item = {
            "PK": f"PROJ#{self.project_id}",
            "SK": "SETTINGS",
            "GSI1PK": f"COMPANY#{self.company_id}",
            "GSI1SK": f"PROJ_SETTINGS#{self.project_id}",
            "EntityType": "PROJECT_SETTINGS",
            "project_id": self.project_id,
            "company_id": self.company_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

        # Add optional fields if present
        if self.notification_channels is not None:
            item["notification_channels"] = self.notification_channels

        if self.escalation_policy is not None:
            item["escalation_policy"] = self.escalation_policy.model_dump(by_alias=False)

        if self.timezone is not None:
            item["timezone"] = self.timezone

        if self.created_by is not None:
            item["created_by"] = self.created_by

        if self.updated_by is not None:
            item["updated_by"] = self.updated_by

        return item

    @classmethod
    def from_dynamodb_item(cls, item: dict) -> "ProjectSettings":
        """
        Create ProjectSettings from DynamoDB item.

        Args:
            item: DynamoDB item dictionary

        Returns:
            ProjectSettings instance
        """
        escalation_policy = None
        if "escalation_policy" in item:
            escalation_policy = EscalationPolicy(**item["escalation_policy"])

        return cls(
            project_id=item["project_id"],
            company_id=item["company_id"],
            notification_channels=item.get("notification_channels"),
            escalation_policy=escalation_policy,
            timezone=item.get("timezone"),
            created_at=item["created_at"],
            updated_at=item["updated_at"],
            created_by=item.get("created_by"),
            updated_by=item.get("updated_by"),
        )

    def get_channels(self, company_default_channels: list[str]) -> list[str]:
        """
        Get notification channels with fallback to company defaults.

        Args:
            company_default_channels: Company-level default channels

        Returns:
            Project channels if configured, otherwise company defaults
        """
        if self.notification_channels is not None:
            return self.notification_channels
        return company_default_channels

    def get_timezone(self, company_default_timezone: str) -> str:
        """
        Get timezone with fallback to company default.

        Args:
            company_default_timezone: Company-level default timezone

        Returns:
            Project timezone if configured, otherwise company default
        """
        if self.timezone is not None:
            return self.timezone
        return company_default_timezone
