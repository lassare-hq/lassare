"""
Company Domain Model

Represents a company/organization in the Portal (multi-tenancy).

DynamoDB Schema:
- PK: COMPANY#{company_id}
- SK: METADATA
- GSI1PK: COMPANY#{company_id} (for user lookups)
- GSI1SK: USER#{user_id}

"""

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CompanyStatus(str, Enum):
    """
    Company account status.

    Status values:
    - ACTIVE: Normal operating state
    - PENDING_CLOSURE: Closure requested, in 30-day grace period
    - SUSPENDED: Admin-suspended (can still close)
    - DELETED: Permanently deleted (record retained for audit)
    """

    ACTIVE = "active"
    PENDING_CLOSURE = "pending_closure"
    SUSPENDED = "suspended"
    DELETED = "deleted"


class SignupType(str, Enum):
    """
    Signup type for solo vs team accounts.

    Determines signup flow:
    - SOLO: Single developer, company_name auto-generated as "{Name}'s Workspace"
    - TEAM: Team/company, company_name provided by user

    This affects:
    - Signup UX (show/hide company name field)
    - Analytics/marketing segmentation
    """

    SOLO = "solo"
    TEAM = "team"


class Company(BaseModel):
    """
    Company entity for multi-tenancy.

    Stores company-level configuration:
    - Gateway integration settings
    - Channel integrations (Slack, Teams)
    - Account status and closure
    """

    model_config = ConfigDict(populate_by_name=True)

    # Core identifiers
    company_id: str = Field(..., alias="companyId", description="Unique company identifier (comp_xxx)")
    company_name: str = Field(
        ..., alias="companyName", min_length=1, max_length=100, description="Company display name"
    )

    # Signup type for solo vs team
    signup_type: SignupType = Field(
        default=SignupType.TEAM,
        alias="signupType",
        description="Signup type: solo (auto-generated workspace name) or team (user-provided company name)",
    )

    # Gateway integration (Company-level settings)
    gateway_api_url: str | None = Field(
        default=None, alias="gatewayApiUrl", description="Gateway API URL (e.g., https://api.lassare.com)"
    )
    gateway_environments: list[str] = Field(
        default_factory=lambda: ["staging", "production"],
        alias="gatewayEnvironments",
        description="Available Gateway environments for this company",
    )

    # Metadata
    created_at: str = Field(..., alias="createdAt", description="ISO 8601 timestamp of creation")
    created_by: str | None = Field(
        default=None, alias="createdBy", description="Portal user ID who created the company (user_xxx)"
    )
    # Owner tracking (set on creation, cleared if owner is deleted)
    owner_user_id: str | None = Field(
        default=None, alias="ownerUserId", description="User ID of company owner. None if owner was deleted."
    )
    owner_email: str | None = Field(
        default=None, alias="ownerEmail", description="Email of company owner. None if owner was deleted."
    )
    updated_at: str | None = Field(default=None, alias="updatedAt", description="ISO 8601 timestamp of last update")

    # Settings
    settings: dict[str, Any] = Field(default_factory=dict, description="Company-wide settings (JSON object)")

    # Timezone settings
    timezone: str = Field(
        default="UTC",
        description="Company-wide default timezone (IANA format, e.g., 'Europe/Rome', 'America/New_York')",
    )

    # Slack Integration
    slack_workspace_id: str | None = Field(
        default=None,
        alias="slackWorkspaceId",
        description="Slack workspace ID (starts with T, e.g., T1234567890)",
    )
    slack_app_installed: bool = Field(
        default=False,
        alias="slackAppInstalled",
        description="Whether the Lassare Slack app is installed in this workspace",
    )

    # Microsoft Teams Integration
    teams_tenant_id: str | None = Field(
        default=None,
        alias="teamsTenantId",
        description="Microsoft Teams tenant ID (Azure AD tenant GUID)",
    )
    teams_tenant_name: str | None = Field(
        default=None,
        alias="teamsTenantName",
        description="Microsoft Teams tenant display name (organization name)",
    )
    teams_app_installed: bool = Field(
        default=False,
        alias="teamsAppInstalled",
        description="Whether the Lassare Teams app is installed in this tenant",
    )

    # Marketing Consent (company-level, set by admin at signup)
    marketing_consent: bool = Field(
        default=False,
        alias="marketingConsent",
        description="Whether company consents to receive marketing communications (product news, tips)",
    )
    marketing_consent_updated_at: str | None = Field(
        default=None,
        alias="marketingConsentUpdatedAt",
        description="ISO 8601 timestamp when marketing consent was last changed",
    )
    marketing_email: str | None = Field(
        default=None,
        alias="marketingEmail",
        description="Email address for marketing communications (defaults to company creator's email)",
    )

    # Account Closure
    status: CompanyStatus = Field(
        default=CompanyStatus.ACTIVE,
        description="Account status: active, pending_closure, suspended, deleted",
    )
    closure_requested_at: str | None = Field(
        default=None,
        alias="closureRequestedAt",
        description="ISO 8601 timestamp when closure was requested",
    )
    closure_requested_by: str | None = Field(
        default=None,
        alias="closureRequestedBy",
        description="User ID who requested account closure",
    )
    closure_effective_at: str | None = Field(
        default=None,
        alias="closureEffectiveAt",
        description="ISO 8601 timestamp when permanent deletion will occur (30 days after request)",
    )
    closure_reason: str | None = Field(
        default=None,
        alias="closureReason",
        description="Optional reason provided by user for closing account",
    )

    @field_validator("slack_workspace_id", mode="after")
    @classmethod
    def validate_slack_workspace_id(cls, v):
        """Validate Slack workspace ID format (starts with T)."""
        if v is not None and not v.startswith("T"):
            raise ValueError("Slack workspace ID must start with 'T'")
        return v

    @field_validator("status", mode="before")
    @classmethod
    def validate_status(cls, v):
        """Validate status is a valid CompanyStatus."""
        if isinstance(v, str):
            return CompanyStatus(v)
        return v

    @field_validator("signup_type", mode="before")
    @classmethod
    def validate_signup_type(cls, v):
        """Validate signup_type is a valid SignupType."""
        if isinstance(v, str):
            return SignupType(v)
        return v

    def is_solo_account(self) -> bool:
        """
        Check if company is a solo (single developer) account.

        Returns:
            True if signup_type is SOLO
        """
        return self.signup_type == SignupType.SOLO

    def is_pending_closure(self) -> bool:
        """
        Check if company is pending closure.

        Returns:
            True if company has pending closure request
        """
        return self.status == CompanyStatus.PENDING_CLOSURE

    def is_suspended(self) -> bool:
        """
        Check if company is suspended.

        Returns:
            True if company is suspended
        """
        return self.status == CompanyStatus.SUSPENDED

    def can_initiate_closure(self) -> tuple[bool, str | None]:
        """
        Check if closure can be initiated.

        Closure is blocked if:
        - Already pending closure
        - Suspended (must be unsuspended first)

        Returns:
            Tuple of (can_close, error_message)
        """
        if self.status == CompanyStatus.PENDING_CLOSURE:
            return False, "Account closure is already pending"

        if self.status == CompanyStatus.SUSPENDED:
            return False, "Suspended accounts cannot initiate closure. Please contact support."

        return True, None

    def get_days_until_deletion(self) -> int | None:
        """
        Get number of days until permanent deletion.

        Returns:
            Days remaining, or None if not pending closure
        """
        if not self.is_pending_closure() or not self.closure_effective_at:
            return None

        from datetime import UTC, datetime

        try:
            effective_at = datetime.fromisoformat(
                self.closure_effective_at.replace("Z", "+00:00")
            )
            delta = effective_at - datetime.now(UTC)
            return max(0, delta.days)
        except (ValueError, TypeError):
            return None

