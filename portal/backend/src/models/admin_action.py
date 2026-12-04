"""
AdminAction Model

Represents an audit log entry for admin operations performed by Lassare team.

Table Design (per data-model.md Entity #9):
- PK: ADMIN#AUDIT (shared partition for all admin actions)
- SK: ACTION#{timestamp}#{company_id} (sorted by time)

Use Cases:
- Audit trail for compliance
- Track admin interventions (suspend, account closure, reset circuit breakers)
- Security monitoring
"""

from typing import Any

from pydantic import BaseModel, Field


class AdminAction(BaseModel):
    """
    AdminAction model for DynamoDB and API responses.

    Supports dual format (camelCase/snake_case) per Constitution API Conventions.
    """

    # Core identifiers
    action_id: str = Field(
        ...,
        alias="actionId",
        description="Unique action identifier (UUID)",
    )
    company_id: str = Field(
        ...,
        alias="companyId",
        description="Affected company ID",
    )
    admin_user_id: str = Field(
        ...,
        alias="adminUserId",
        description="Lassare admin user ID who performed the action",
    )

    # Action details
    action_type: str = Field(
        ...,
        alias="actionType",
        description='Action type: "company_suspend", "circuit_breaker_reset", "closure_initiated_by_admin", etc.',
    )
    action_details: dict[str, Any] = Field(
        ...,
        alias="actionDetails",
        description="Action-specific details (JSON with old_value, new_value, reason, etc.)",
    )

    # Metadata
    performed_at: str = Field(
        ...,
        alias="performedAt",
        description="Action timestamp (ISO 8601)",
    )
    ip_address: str = Field(
        ...,
        alias="ipAddress",
        description="IP address of admin who performed the action",
    )

    class Config:
        """Pydantic model configuration"""

        # Enable field aliases for dual format support
        populate_by_name = True

        # JSON schema generation
        json_schema_extra = {
            "examples": [
                {
                    "actionId": "act_abc123xyz789",
                    "companyId": "comp_test123",
                    "adminUserId": "admin_lassare_001",
                    "actionType": "circuit_breaker_reset",
                    "actionDetails": {
                        "webhook_id": "wh_abc123",
                        "previous_failure_count": 5,
                        "reason": "Customer fixed their endpoint and asked for a reset",
                    },
                    "performedAt": "2025-01-11T14:30:00Z",
                    "ipAddress": "203.0.113.45",
                },
                {
                    "actionId": "act_suspend_789",
                    "companyId": "comp_abuse_456",
                    "adminUserId": "admin_lassare_002",
                    "actionType": "suspend_account",
                    "actionDetails": {
                        "reason": "Terms of Service violation - spam detected",
                        "suspension_duration": "indefinite",
                        "contact_email": "abuse@lassare.com",
                    },
                    "performedAt": "2025-01-11T15:00:00Z",
                    "ipAddress": "203.0.113.50",
                },
                {
                    "actionId": "act_circuit_123",
                    "companyId": "comp_customer_789",
                    "adminUserId": "admin_lassare_003",
                    "actionType": "circuit_breaker_reset",
                    "actionDetails": {
                        "webhook_id": "webhook_abc123",
                        "previous_failure_count": 5,
                        "reason": "Customer fixed webhook endpoint, requested manual reset",
                    },
                    "performedAt": "2025-01-11T16:45:00Z",
                    "ipAddress": "203.0.113.55",
                },
            ]
        }


class AdminActionCreateRequest(BaseModel):
    """Request model for logging an admin action (internal API)"""

    company_id: str = Field(
        ...,
        alias="companyId",
        description="Affected company ID",
    )
    admin_user_id: str = Field(
        ...,
        alias="adminUserId",
        description="Admin user ID performing the action",
    )
    action_type: str = Field(
        ...,
        alias="actionType",
        description="Action type",
    )
    action_details: dict[str, Any] = Field(
        ...,
        alias="actionDetails",
        description="Action-specific details",
    )
    ip_address: str = Field(
        ...,
        alias="ipAddress",
        description="IP address of admin",
    )

    class Config:
        populate_by_name = True
