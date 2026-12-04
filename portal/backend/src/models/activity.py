"""
Activity Model

Represents an audit log entry for customer portal activities.
Similar to AdminAction but for customer-initiated events (login, project changes, etc.)

Table Design:
- PK: COMPANY#{company_id}
- SK: ACTIVITY#{timestamp}#{event_id} (sorted by time)

This design allows efficient querying of all activities for a company,
which is the primary access pattern for the customer audit log.

Event Types:
- auth: login, logout, password_changed, mfa_enabled, mfa_disabled
- team: team_invitation_sent, team_member_joined, team_member_removed, team_role_changed
- project: project_created, project_updated, project_deleted
- webhook: webhook_created, webhook_updated, webhook_deleted
- api_key: api_key_created, api_key_revoked
- settings: settings_updated
- approver: approver_created, approver_updated, approver_verification_sent, approver_verified, approver_removed
- policy: policy_created, policy_updated, policy_deleted
"""

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ActivityEventType(str, Enum):
    """Types of activities that can be logged in the customer portal."""

    # Auth events
    LOGIN = "login"
    LOGOUT = "logout"
    PASSWORD_CHANGED = "password_changed"
    EMAIL_VERIFIED = "email_verified"
    MFA_ENABLED = "mfa_enabled"
    MFA_DISABLED = "mfa_disabled"

    # Team events
    TEAM_INVITATION_SENT = "team_invitation_sent"
    TEAM_INVITATION_CANCELLED = "team_invitation_cancelled"
    TEAM_MEMBER_JOINED = "team_member_joined"
    TEAM_MEMBER_REMOVED = "team_member_removed"
    TEAM_ROLE_CHANGED = "team_role_changed"

    # Project events
    PROJECT_CREATED = "project_created"
    PROJECT_UPDATED = "project_updated"
    PROJECT_DELETED = "project_deleted"

    # Webhook events
    WEBHOOK_CREATED = "webhook_created"
    WEBHOOK_UPDATED = "webhook_updated"
    WEBHOOK_DELETED = "webhook_deleted"
    CIRCUIT_BREAKER_RESET = "circuit_breaker_reset"

    # API Key events
    API_KEY_CREATED = "api_key_created"
    API_KEY_REVOKED = "api_key_revoked"

    # Settings events
    SETTINGS_UPDATED = "settings_updated"

    # Company events
    COMPANY_UPDATED = "company_updated"
    SLACK_CONNECTED = "slack_connected"
    SLACK_DISCONNECTED = "slack_disconnected"

    # Project events
    PROJECT_PROMOTED = "project_promoted"
    CHANNEL_CONFIG_UPDATED = "channel_config_updated"

    # Approver events
    APPROVER_CREATED = "approver_created"
    APPROVER_UPDATED = "approver_updated"
    APPROVER_VERIFICATION_SENT = "approver_verification_sent"
    APPROVER_VERIFIED = "approver_verified"
    APPROVER_VERIFICATION_REVOKED = "approver_verification_revoked"
    APPROVER_REMOVED = "approver_removed"

    # Policy events
    POLICY_CREATED = "policy_created"
    POLICY_UPDATED = "policy_updated"
    POLICY_DELETED = "policy_deleted"

    # Verified email events
    VERIFIED_EMAIL_ADDED = "verified_email_added"
    VERIFIED_EMAIL_REMOVED = "verified_email_removed"

    # Email domain events (Feature 005)
    EMAIL_DOMAIN_ADDED = "email_domain_added"
    EMAIL_DOMAIN_VERIFIED = "email_domain_verified"
    EMAIL_DOMAIN_UPDATED = "email_domain_updated"
    EMAIL_DOMAIN_DEFAULT_SET = "email_domain_default_set"
    EMAIL_DOMAIN_DEFAULT_CLEARED = "email_domain_default_cleared"
    EMAIL_DOMAIN_REMOVED = "email_domain_removed"

    # Account closure events
    ACCOUNT_CLOSURE_INITIATED = "account_closure_initiated"
    ACCOUNT_CLOSURE_CANCELLED = "account_closure_cancelled"

    # Teams integration events
    TEAMS_CONNECTED = "teams_connected"
    TEAMS_DISCONNECTED = "teams_disconnected"


class Activity(BaseModel):
    """
    Activity model for DynamoDB and API responses.

    Supports dual format (camelCase/snake_case) per Constitution API Conventions.
    """

    model_config = ConfigDict(populate_by_name=True)

    # Core identifiers
    event_id: str = Field(
        ...,
        alias="eventId",
        description="Unique event identifier (UUID)",
    )
    company_id: str = Field(
        ...,
        alias="companyId",
        description="Company this activity belongs to",
    )
    user_id: str = Field(
        ...,
        alias="userId",
        description="User who performed the action",
    )
    user_email: str = Field(
        ...,
        alias="userEmail",
        description="Email of user who performed the action",
    )

    # Event details
    event_type: ActivityEventType = Field(
        ...,
        alias="eventType",
        description="Type of activity event",
    )
    description: str = Field(
        ...,
        description="Human-readable description of the activity",
    )
    details: dict[str, Any] = Field(
        default_factory=dict,
        description="Event-specific details (JSON with resource IDs, before/after values, etc.)",
    )

    # Optional context
    project_id: str | None = Field(
        default=None,
        alias="projectId",
        description="Project ID if activity is project-related",
    )
    project_name: str | None = Field(
        default=None,
        alias="projectName",
        description="Denormalized project name for audit display (captured at creation time)",
    )
    ip_address: str | None = Field(
        default=None,
        alias="ipAddress",
        description="IP address of user who performed the action",
    )

    # Metadata
    timestamp: str = Field(
        ...,
        description="Activity timestamp (ISO 8601)",
    )
    source: str = Field(
        default="portal",
        description="Source system: portal (customer actions) or gateway (approval workflow)",
    )
