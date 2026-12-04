"""
Webhook Model

Represents an HTTP endpoint for event notifications, scoped to company level.

Table Design (updated for company-level webhooks):
- PK: COMPANY#{company_id}
- SK: WEBHOOK#{webhook_id}

Note: project_id is retained for backwards compatibility during migration,
but new webhooks are company-scoped and can be used across all projects.

Circuit Breaker Logic:
- circuit_breaker_open set to true after 3 consecutive failures
- Auto-reset after 15 minutes OR admin manual reset
- While open, deliveries are moved to DLQ
"""


from pydantic import BaseModel, Field


class Webhook(BaseModel):
    """
    Webhook model for DynamoDB and API responses.

    Supports dual format (camelCase/snake_case) per Constitution API Conventions.
    """

    # Core identifiers
    webhook_id: str = Field(
        ...,
        alias="webhookId",
        description="Unique webhook identifier (UUID)",
    )
    company_id: str = Field(
        ...,
        alias="companyId",
        description="Company ID (partition key)",
    )
    # project_id now optional for backwards compatibility
    project_id: str | None = Field(
        None,
        alias="projectId",
        description="Project ID (deprecated - webhooks are now company-level)",
    )

    # Add displayName and description for better organization
    display_name: str = Field(
        ...,
        alias="displayName",
        description="Human-readable webhook name (e.g., 'ServiceNow Production')",
        min_length=1,
        max_length=100,
    )
    description: str | None = Field(
        None,
        description="Optional description (e.g., 'Routes to IT support queue')",
        max_length=500,
    )

    # Configuration
    url: str = Field(
        ...,
        description="Webhook endpoint URL (HTTPS only)",
        min_length=1,
        max_length=2048,
    )
    # Authentication configuration
    auth_mode: str = Field(
        default="shared_secret",
        alias="authMode",
        description="Authentication mode: 'shared_secret' (default) or 'separate_credentials'",
    )
    outbound_auth_type: str = Field(
        default="hmac",
        alias="outboundAuthType",
        description="Outbound auth type: 'none', 'api_key', 'bearer_token', 'hmac'",
    )
    outbound_auth_value: str | None = Field(
        None,
        alias="outboundAuthValue",
        description="Encrypted outbound credentials (their API key/token/secret)",
    )
    outbound_auth_header: str = Field(
        default="X-Signature",
        alias="outboundAuthHeader",
        description="Header name for outbound auth (e.g., 'Authorization', 'X-Signature')",
    )
    callback_secret: str = Field(
        ...,
        alias="callbackSecret",
        description="Our generated secret for inbound webhook decisions (whsec_ prefix)",
        min_length=32,
    )
    use_outbound_secret_for_callback: bool = Field(
        default=True,
        alias="useOutboundSecretForCallback",
        description="If true, use outbound secret for callback auth (shared secret mode)",
    )
    require_timestamp: bool = Field(
        default=False,
        alias="requireTimestamp",
        description="Require timestamp in callback signatures for replay protection",
    )
    timestamp_tolerance_seconds: int = Field(
        default=300,
        alias="timestampToleranceSeconds",
        description="Timestamp tolerance in seconds (default: 5 minutes)",
        ge=0,
        le=3600,
    )

    # Webhook type (notification vs system approver)
    webhook_type: str = Field(
        default="notification",
        alias="webhookType",
        description="Webhook type: 'notification' (event subscriber) or 'system_approver' (decision maker)",
    )

    # Environment-scoped resources
    environment_id: str | None = Field(
        None,
        alias="environmentId",
        description="Environment scope: null (all environments), 'staging', or 'production'",
    )
    linked_webhook_id: str | None = Field(
        None,
        alias="linkedWebhookId",
        description="ID of linked webhook (e.g., staging → production mapping) for promotion tracking",
    )

    # Payload template for outbound webhooks
    payload_template: str | None = Field(
        None,
        alias="payloadTemplate",
        description="JSON template with {{variable}} placeholders for custom payload format",
    )

    # Callback parameters configuration
    callback_required_fields: list[str] = Field(
        default_factory=lambda: ["request_id", "decision"],
        alias="callbackRequiredFields",
        description="Required fields in decision callback payload",
    )
    callback_required_on_reject: list[str] = Field(
        default_factory=lambda: ["reason"],
        alias="callbackRequiredOnReject",
        description="Additional required fields when decision is 'rejected'",
    )
    callback_optional_fields: list[str] = Field(
        default_factory=list,
        alias="callbackOptionalFields",
        description="Optional fields that can be included in decision callback payload",
    )

    # Event filters (for notification webhooks only, not system approvers)
    events: list[str] = Field(
        default_factory=list,
        description='Event types to deliver (e.g., ["approved", "rejected", "expired", "all"]) - only for notification webhooks',
        min_length=0,  # Changed from 1 - system approvers don't need events
    )

    # Status flags
    enabled: bool = Field(
        default=True,
        description="Manual enable/disable by user",
    )
    is_deleted: bool = Field(
        default=False,
        alias="isDeleted",
        description="Soft delete flag - webhook is disabled and hidden from lists",
    )
    deleted_at: str | None = Field(
        None,
        alias="deletedAt",
        description="Deletion timestamp (ISO 8601)",
    )
    circuit_breaker_open: bool = Field(
        default=False,
        alias="circuitBreakerOpen",
        description="Auto-disable on 3 consecutive failures",
    )
    failure_count: int = Field(
        default=0,
        alias="failureCount",
        description="Consecutive failure count",
        ge=0,
    )
    last_failure_at: str | None = Field(
        None,
        alias="lastFailureAt",
        description="Last failure timestamp (ISO 8601)",
    )
    last_success_at: str | None = Field(
        None,
        alias="lastSuccessAt",
        description="Last success timestamp (ISO 8601)",
    )

    # Timestamps
    created_at: str = Field(
        ...,
        alias="createdAt",
        description="Creation timestamp (ISO 8601)",
    )
    updated_at: str = Field(
        ...,
        alias="updatedAt",
        description="Last update timestamp (ISO 8601)",
    )

    # Statistics (legacy - kept for backwards compatibility)
    total_deliveries: int = Field(
        default=0,
        alias="totalDeliveries",
        description="Total delivery attempts (deprecated - use test + live counters)",
        ge=0,
    )
    successful_deliveries: int = Field(
        default=0,
        alias="successfulDeliveries",
        description="Successful delivery count (deprecated - use test + live counters)",
        ge=0,
    )
    failed_deliveries: int = Field(
        default=0,
        alias="failedDeliveries",
        description="Failed delivery count (deprecated - use test + live counters)",
        ge=0,
    )

    # Statistics - Split by source (test vs live)
    test_deliveries: int = Field(
        default=0,
        alias="testDeliveries",
        description="Test delivery attempts",
        ge=0,
    )
    test_successes: int = Field(
        default=0,
        alias="testSuccesses",
        description="Successful test deliveries",
        ge=0,
    )
    test_failures: int = Field(
        default=0,
        alias="testFailures",
        description="Failed test deliveries",
        ge=0,
    )
    live_deliveries: int = Field(
        default=0,
        alias="liveDeliveries",
        description="Live delivery attempts",
        ge=0,
    )
    live_successes: int = Field(
        default=0,
        alias="liveSuccesses",
        description="Successful live deliveries",
        ge=0,
    )
    live_failures: int = Field(
        default=0,
        alias="liveFailures",
        description="Failed live deliveries",
        ge=0,
    )

    class Config:
        """Pydantic model configuration"""

        # Enable field aliases for dual format support
        populate_by_name = True

        # JSON schema generation
        json_schema_extra = {
            "examples": [
                {
                    "webhookId": "webhook_abc123xyz789",
                    "companyId": "comp_test123",
                    "displayName": "ServiceNow Production",
                    "description": "Routes to IT support queue for infrastructure approvals",
                    "url": "https://customer.com/webhook/lassare",
                    "secret": "a1b2c3d4e5f6...64-character hex string",
                    "events": ["approved", "rejected", "expired"],
                    "enabled": True,
                    "circuitBreakerOpen": False,
                    "failureCount": 0,
                    "lastFailureAt": None,
                    "lastSuccessAt": "2025-01-11T12:34:56Z",
                    "createdAt": "2025-01-11T00:00:00Z",
                    "updatedAt": "2025-01-11T12:00:00Z",
                    "totalDeliveries": 150,
                    "successfulDeliveries": 148,
                    "failedDeliveries": 2,
                }
            ]
        }


class WebhookCreateRequest(BaseModel):
    """Request model for creating a webhook (POST /webhooks)"""

    display_name: str = Field(
        ...,
        alias="displayName",
        description="Human-readable webhook name (e.g., 'ServiceNow Production')",
        min_length=1,
        max_length=100,
    )
    description: str | None = Field(
        None,
        description="Optional description",
        max_length=500,
    )
    url: str = Field(
        ...,
        description="Webhook endpoint URL (HTTPS only)",
        min_length=1,
        max_length=2048,
    )
    events: list[str] = Field(
        ...,
        description='Event types to deliver (e.g., ["approved", "rejected", "all"])',
        min_length=1,
    )

    # Authentication configuration
    auth_mode: str | None = Field(
        "shared_secret",
        alias="authMode",
        description="Authentication mode: 'shared_secret' or 'separate_credentials'",
    )
    outbound_auth_type: str | None = Field(
        "hmac",
        alias="outboundAuthType",
        description="Outbound auth type: 'none', 'api_key', 'bearer_token', 'hmac'",
    )
    outbound_auth_value: str | None = Field(
        None,
        alias="outboundAuthValue",
        description="Outbound credentials (their API key/token/secret) - will be encrypted",
    )
    outbound_auth_header: str | None = Field(
        "X-Signature",
        alias="outboundAuthHeader",
        description="Header name for outbound auth",
    )
    use_outbound_secret_for_callback: bool | None = Field(
        True,
        alias="useOutboundSecretForCallback",
        description="Use outbound secret for callback auth (shared secret mode)",
    )
    require_timestamp: bool | None = Field(
        False,
        alias="requireTimestamp",
        description="Require timestamp in callback signatures",
    )
    timestamp_tolerance_seconds: int | None = Field(
        300,
        alias="timestampToleranceSeconds",
        description="Timestamp tolerance in seconds",
        ge=0,
        le=3600,
    )

    # Webhook type and payload configuration
    webhook_type: str | None = Field(
        "notification",
        alias="webhookType",
        description="Webhook type: 'notification' or 'system_approver'",
    )
    payload_template: str | None = Field(
        None,
        alias="payloadTemplate",
        description="JSON template with {{variable}} placeholders",
    )
    callback_optional_fields: list[str] | None = Field(
        None,
        alias="callbackOptionalFields",
        description="Optional fields to include in callback payload",
    )

    # User-provided secret options
    secret: str | None = Field(
        None,
        description="User-provided secret (shared mode) - if not provided, will be generated",
    )
    callback_secret: str | None = Field(
        None,
        alias="callbackSecret",
        description="User-provided callback secret (separate mode) - if not provided, will be generated",
    )

    # Environment-scoped resources
    environment_id: str | None = Field(
        None,
        alias="environmentId",
        description="Environment scope: null (all environments), 'staging', or 'production'",
    )

    class Config:
        populate_by_name = True


class WebhookUpdateRequest(BaseModel):
    """Request model for updating a webhook (PUT /webhooks/{id})"""

    display_name: str | None = Field(
        None,
        alias="displayName",
        description="Human-readable webhook name",
        min_length=1,
        max_length=100,
    )
    description: str | None = Field(
        None,
        description="Optional description",
        max_length=500,
    )
    url: str | None = Field(
        None,
        description="Webhook endpoint URL (HTTPS only)",
        min_length=1,
        max_length=2048,
    )
    events: list[str] | None = Field(
        None,
        description="Event types to deliver",
        min_length=1,
    )
    enabled: bool | None = Field(
        None,
        description="Manual enable/disable",
    )

    # Authentication configuration
    auth_mode: str | None = Field(
        None,
        alias="authMode",
        description="Authentication mode: 'shared_secret' or 'separate_credentials'",
    )
    outbound_auth_type: str | None = Field(
        None,
        alias="outboundAuthType",
        description="Outbound auth type: 'none', 'api_key', 'bearer_token', 'hmac'",
    )
    outbound_auth_value: str | None = Field(
        None,
        alias="outboundAuthValue",
        description="Outbound credentials - will be encrypted",
    )
    outbound_auth_header: str | None = Field(
        None,
        alias="outboundAuthHeader",
        description="Header name for outbound auth",
    )
    use_outbound_secret_for_callback: bool | None = Field(
        None,
        alias="useOutboundSecretForCallback",
        description="Use outbound secret for callback auth",
    )
    require_timestamp: bool | None = Field(
        None,
        alias="requireTimestamp",
        description="Require timestamp in callback signatures",
    )
    timestamp_tolerance_seconds: int | None = Field(
        None,
        alias="timestampToleranceSeconds",
        description="Timestamp tolerance in seconds",
        ge=0,
        le=3600,
    )

    # Webhook type and payload configuration
    webhook_type: str | None = Field(
        None,
        alias="webhookType",
        description="Webhook type: 'notification' or 'system_approver'",
    )
    payload_template: str | None = Field(
        None,
        alias="payloadTemplate",
        description="JSON template with {{variable}} placeholders",
    )
    callback_optional_fields: list[str] | None = Field(
        None,
        alias="callbackOptionalFields",
        description="Optional fields to include in callback payload",
    )

    # Environment-scoped resources
    environment_id: str | None = Field(
        None,
        alias="environmentId",
        description="Environment scope: null (all environments), 'staging', or 'production'",
    )

    class Config:
        populate_by_name = True
