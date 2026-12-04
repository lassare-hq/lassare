"""
User Domain Model

Represents a user in the Portal (linked to AWS Cognito).

DynamoDB Schema:
- PK: COMPANY#{company_id}
- SK: USER#{user_id}
- GSI1PK: USER#{cognito_user_id} (for Cognito → DynamoDB lookup)
- GSI1SK: METADATA

"""

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class UserRole(str, Enum):
    """
    User role within a company.

    Roles:
    - ADMIN: Full Portal access (team, settings, projects)
    - DEVELOPER: Project config access, API access, no team management
    - CODER: Ask tool and personal API key only, read-only Portal access (for AI coding assistants)

    Note: MEMBER is a deprecated alias for CODER, retained for backwards compatibility with
    existing database records. New code should use CODER. is_coder() handles both.
    """

    ADMIN = "admin"
    DEVELOPER = "developer"
    CODER = "coder"
    MEMBER = "member"  # Deprecated: use CODER instead. Kept for backwards compatibility.


class User(BaseModel):
    """
    User entity for Portal access.

    Linked to AWS Cognito for authentication.
    Stores user profile and role-based permissions.
    """

    model_config = ConfigDict(populate_by_name=True)

    # Core identifiers
    user_id: str = Field(..., alias="userId", description="Portal user ID (usr_xxx)")
    cognito_user_id: str = Field(..., alias="cognitoUserId", description="AWS Cognito user_id (sub claim from JWT)")
    company_id: str = Field(..., alias="companyId", description="Company ID (multi-tenancy isolation)")

    # Profile
    email: EmailStr = Field(..., description="User email address (verified by Cognito)")
    full_name: str | None = Field(default=None, alias="fullName", max_length=100, description="User's full name")
    avatar_url: str | None = Field(default=None, alias="avatarUrl", description="URL to user's avatar image")

    # Role and permissions
    role: UserRole = Field(
        default=UserRole.DEVELOPER, description="User role: admin (full access) or developer (limited access)"
    )
    environment_access: list[str] = Field(
        default_factory=list,
        alias="environmentAccess",
        description="Environments user can access: [staging, production]",
    )

    # MCP Integration
    personal_api_key_id: str | None = Field(
        default=None,
        alias="personalApiKeyId",
        description="Personal API key ID for MCP ask tool (user-scoped)"
    )
    slack_user_id: str | None = Field(
        default=None,
        alias="slackUserId",
        description="Slack user ID for notifications and ask tool DMs"
    )
    slack_display_name: str | None = Field(
        default=None,
        alias="slackDisplayName",
        description="Slack display name (e.g., @mauro)"
    )
    ask_message_cleanup: str = Field(
        default="daily",
        alias="askMessageCleanup",
        description="When to delete answered questions from Slack DM: never, immediate, hourly, daily"
    )
    # slack_access_token removed - Ask tool uses Bot OAuth via company workspace

    # Account status
    active: bool = Field(default=True, description="Whether user account is active (False = soft deleted)")
    deleted_at: str | None = Field(
        default=None, alias="deletedAt", description="ISO 8601 timestamp when user was soft deleted"
    )
    invited_by: str | None = Field(default=None, alias="invitedBy", description="User ID who sent the invitation")
    invitation_accepted_at: str | None = Field(
        default=None, alias="invitationAcceptedAt", description="ISO 8601 timestamp when user accepted invitation"
    )

    # Legal compliance
    terms_version: str | None = Field(
        default=None,
        alias="termsVersion",
        description="Version of Terms of Service accepted (e.g., '2026-01')"
    )
    terms_accepted_at: str | None = Field(
        default=None,
        alias="termsAcceptedAt",
        description="ISO 8601 timestamp when Terms of Service were accepted"
    )
    privacy_version: str | None = Field(
        default=None,
        alias="privacyVersion",
        description="Version of Privacy Policy accepted (e.g., '2026-01')"
    )
    privacy_accepted_at: str | None = Field(
        default=None,
        alias="privacyAcceptedAt",
        description="ISO 8601 timestamp when Privacy Policy was accepted"
    )
    dpa_version: str | None = Field(
        default=None,
        alias="dpaVersion",
        description="Version of Data Processing Agreement accepted (e.g., '2026-01')"
    )
    dpa_accepted_at: str | None = Field(
        default=None,
        alias="dpaAcceptedAt",
        description="ISO 8601 timestamp when Data Processing Agreement was accepted"
    )

    # Metadata
    created_at: str = Field(..., alias="createdAt", description="ISO 8601 timestamp of user creation")
    updated_at: str | None = Field(default=None, alias="updatedAt", description="ISO 8601 timestamp of last update")
    last_login_at: str | None = Field(default=None, alias="lastLoginAt", description="ISO 8601 timestamp of last login")

    # User preferences
    preferences: dict[str, Any] = Field(
        default_factory=dict, description="User preferences (UI settings, notifications, etc.)"
    )

    @field_validator("role", mode="before")
    @classmethod
    def validate_role(cls, v):
        """Validate role is a valid UserRole."""
        if isinstance(v, str):
            return UserRole(v)
        return v

    @field_validator("environment_access", mode="after")
    @classmethod
    def validate_environment_access(cls, v):
        """Validate environment access contains valid environment names."""
        valid_environments = {"staging", "production"}
        for env in v:
            if env not in valid_environments:
                raise ValueError(f"Invalid environment: {env}. Must be one of {valid_environments}")
        return v

    def is_admin(self) -> bool:
        """
        Check if user has admin role.

        Returns:
            True if user is admin, False otherwise
        """
        return self.role == UserRole.ADMIN

    def is_coder(self) -> bool:
        """
        Check if user has coder role.

        Coders can use the ask tool and create personal API keys.
        Read-only Portal access, no configuration permissions.
        Intended for AI coding assistant users (vibe coding).

        Returns:
            True if user is coder (includes deprecated MEMBER role), False otherwise
        """
        return self.role in (UserRole.CODER, UserRole.MEMBER)

    def is_member(self) -> bool:
        """
        Deprecated: Use is_coder() instead.

        MEMBER role is deprecated and treated as CODER for backwards compatibility.

        Returns:
            True if user has coder/member role, False otherwise
        """
        return self.is_coder()

    def is_developer(self) -> bool:
        """
        Check if user has developer role.

        Developers can configure projects and use API, but not manage the team.

        Returns:
            True if user is developer, False otherwise
        """
        return self.role == UserRole.DEVELOPER

    def has_environment_access(self, environment: str) -> bool:
        """
        Check if user has access to specified environment.

        Args:
            environment: Environment name (staging/production)

        Returns:
            True if user has access, False otherwise
        """
        # Admins have access to all environments
        if self.is_admin():
            return True

        return environment in self.environment_access

    def can_access_resource(self, required_role: UserRole | None = None) -> bool:
        """
        Check if user has required role for resource access.

        Args:
            required_role: Required role (if None, any role is allowed)

        Returns:
            True if user has sufficient permissions
        """
        if not self.active:
            return False

        if required_role is None:
            return True

        # Admin has access to all resources
        if self.is_admin():
            return True

        return self.role == required_role

    def to_jwt_claims(self) -> dict[str, Any]:
        """
        Convert user to JWT custom claims (for Cognito custom attributes).

        Returns:
            Dict with custom claims for JWT token
        """
        return {
            "custom:company_id": self.company_id,
            "custom:role": self.role.value,
            "custom:environment_access": ",".join(self.environment_access),  # Cognito stores as string
        }


# Example usage:
"""
from portal.backend.src.models import User, UserRole

# Create admin user
user = User(
    user_id="usr_123",
    cognito_user_id="9a7b8c6d-1234-5678-9abc-def012345678",
    company_id="comp_abc",
    email="admin@example.com",
    full_name="John Admin",
    role=UserRole.ADMIN,
    environment_access=["staging", "production"],
    created_at="2025-01-01T00:00:00Z"
)

# Check permissions
if user.is_admin():
    # Grant access to all features
    pass

if user.has_environment_access("production"):
    # Allow production environment access
    pass

# Create developer user with limited access
developer = User(
    user_id="usr_456",
    cognito_user_id="1a2b3c4d-5678-9abc-def0-123456789abc",
    company_id="comp_abc",
    email="dev@example.com",
    role=UserRole.DEVELOPER,
    environment_access=["staging"],  # No production access
    created_at="2025-01-02T00:00:00Z"
)

# Check environment access
developer.has_environment_access("production")  # False
developer.has_environment_access("staging")     # True
"""
