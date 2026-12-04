"""
WebhookDeliveryLog Model

Represents a single webhook delivery attempt for audit and troubleshooting.

Table Design:
- PK: COMPANY#{company_id}
- SK: WEBHOOK#{webhook_id}#LOG#{timestamp}#{log_id}
- TTL: created_at + 30 days (auto-delete)

Or could be stored in CloudWatch Logs / DynamoDB Streams depending on implementation.

- System MUST log all delivery attempts with timestamps, status codes,
  error messages, and link to DLQ entry if event moved to DLQ

- System MUST retain logs for 30 days with pagination (50 entries/page)
"""


from pydantic import BaseModel, Field


class WebhookDeliveryLog(BaseModel):
    """
    WebhookDeliveryLog model for delivery attempt tracking.

    Supports dual format (camelCase/snake_case) per Constitution API Conventions.
    """

    # Core identifiers
    log_id: str = Field(
        ...,
        alias="logId",
        description="Unique log entry identifier (UUID)",
    )
    company_id: str | None = Field(
        None,
        alias="companyId",
        description="Company ID (partition key for multi-tenancy)",
    )
    webhook_id: str = Field(
        ...,
        alias="webhookId",
        description="Webhook ID (parent entity)",
    )
    project_id: str | None = Field(
        None,
        alias="projectId",
        description="Project ID (for filtering/grouping, None for company-level webhooks)",
    )

    # Delivery details
    event_type: str = Field(
        ...,
        alias="eventType",
        description='Event type delivered (e.g., "approved", "rejected", "test.webhook")',
    )
    url: str | None = Field(
        None,
        description="Destination URL at the time of delivery",
        max_length=2048,
    )

    # Request details
    request_id: str | None = Field(
        None,
        alias="requestId",
        description="Associated approval request ID (if applicable)",
    )
    payload_size: int | None = Field(
        None,
        alias="payloadSize",
        description="Payload size in bytes",
        ge=0,
        le=1048576,  # 1MB max
    )

    # Response details
    status: str = Field(
        ...,
        description='Delivery status: "success", "failure", "dlq", "circuit_open"',
        pattern="^(success|failure|dlq|circuit_open)$",
    )
    http_status_code: int | None = Field(
        None,
        alias="httpStatusCode",
        description="HTTP status code from webhook endpoint (200, 404, 500, etc.)",
        ge=100,
        le=599,
    )
    response_time_ms: int | None = Field(
        None,
        alias="responseTimeMs",
        description="Response time in milliseconds",
        ge=0,
    )
    error_message: str | None = Field(
        None,
        alias="errorMessage",
        description="Error message if delivery failed",
        max_length=1000,
    )

    # Circuit breaker context
    failure_count: int = Field(
        default=0,
        alias="failureCount",
        description="Consecutive failure count at time of this attempt",
        ge=0,
    )
    circuit_breaker_opened: bool = Field(
        default=False,
        alias="circuitBreakerOpened",
        description="Whether this failure triggered circuit breaker",
    )

    # DLQ integration
    moved_to_dlq: bool = Field(
        default=False,
        alias="movedToDlq",
        description="Whether event was moved to dead-letter queue",
    )
    dlq_message_id: str | None = Field(
        None,
        alias="dlqMessageId",
        description="SQS message ID in DLQ (if moved_to_dlq=true)",
    )

    # Retry context
    attempt_number: int = Field(
        default=1,
        alias="attemptNumber",
        description="Delivery attempt number (1, 2, 3)",
        ge=1,
        le=3,
    )
    retry_delay_seconds: int | None = Field(
        None,
        alias="retryDelaySeconds",
        description="Delay before this retry (5s, 15s, 45s)",
    )

    # Source tracking
    source: str = Field(
        default="gateway",
        description='Source of webhook delivery: "gateway" (real events), "test" (manual test from Portal)',
    )

    # Timestamps
    created_at: str = Field(
        ...,
        alias="createdAt",
        description="Log entry timestamp (ISO 8601)",
    )
    ttl: int | None = Field(
        None,
        description="DynamoDB TTL for auto-deletion after 30 days (Unix timestamp)",
    )

    class Config:
        """Pydantic model configuration"""

        # Enable field aliases for dual format support
        populate_by_name = True

        # JSON schema generation
        json_schema_extra = {
            "examples": [
                {
                    "logId": "log_abc123xyz789",
                    "companyId": "comp_test123",
                    "webhookId": "webhook_abc123",
                    "projectId": "proj_abc123",
                    "eventType": "approved",
                    "url": "https://customer.com/webhook/lassare",
                    "requestId": "req_xyz789",
                    "payloadSize": 2048,
                    "status": "success",
                    "httpStatusCode": 200,
                    "responseTimeMs": 234,
                    "errorMessage": None,
                    "failureCount": 0,
                    "circuitBreakerOpened": False,
                    "movedToDlq": False,
                    "dlqMessageId": None,
                    "attemptNumber": 1,
                    "retryDelaySeconds": None,
                    "createdAt": "2025-01-11T12:34:56Z",
                    "ttl": 1739280896,  # 30 days after created_at
                },
                {
                    "logId": "log_fail123",
                    "companyId": "comp_test123",
                    "webhookId": "webhook_abc123",
                    "projectId": "proj_abc123",
                    "eventType": "rejected",
                    "url": "https://customer.com/webhook/lassare",
                    "requestId": "req_fail789",
                    "payloadSize": 1024,
                    "status": "dlq",
                    "httpStatusCode": 500,
                    "responseTimeMs": 5000,
                    "errorMessage": "Internal Server Error - Connection timeout after 3 retries",
                    "failureCount": 3,
                    "circuitBreakerOpened": True,
                    "movedToDlq": True,
                    "dlqMessageId": "sqs-msg-abc123",
                    "attemptNumber": 3,
                    "retryDelaySeconds": 45,
                    "createdAt": "2025-01-11T13:00:00Z",
                    "ttl": 1739281200,
                },
            ]
        }
