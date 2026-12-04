"""
Webhook Models

Webhook and WebhookDelivery models.

Provides:
- Webhook registration and configuration
- Webhook delivery tracking with retry attempts
- HMAC signature configuration

Webhooks & Extensions
Agent callback notifications
"""

from datetime import UTC, datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class WebhookEvent(str, Enum):
    """Webhook event types."""

    REQUEST_CREATED = "request.created"
    REQUEST_DECIDED = "request.decided"
    REQUEST_EXPIRED = "request.expired"
    REQUEST_ESCALATED = "request.escalated"


class WebhookStatus(str, Enum):
    """Webhook delivery status."""

    PENDING = "pending"
    SUCCESS = "success"
    FAILED = "failed"
    RETRYING = "retrying"


class CircuitState(str, Enum):
    """Circuit breaker states."""

    CLOSED = "closed"  # Normal operation
    OPEN = "open"  # Too many failures, delivery blocked
    HALF_OPEN = "half_open"  # Testing if service recovered


class WebhookCircuitState(BaseModel):
    """
    Circuit breaker state tracking for webhooks.

    Implements circuit breaker pattern:
    - CLOSED → OPEN: After 5 consecutive failures OR 80% failure rate over last 10 requests
    - OPEN → HALF_OPEN: After 2-minute cooldown
    - HALF_OPEN → CLOSED: After 1 successful test delivery

    Circuit state stored in DynamoDB with 24-hour TTL for auto-reset.
    """

    model_config = ConfigDict(populate_by_name=True)

    webhook_id: str = Field(..., alias="webhookId")
    circuit_state: CircuitState = Field(default=CircuitState.CLOSED, alias="circuitState")

    # Failure tracking
    failure_count: int = Field(default=0, alias="failureCount", description="Consecutive failures (resets on success)")
    last_failure_time: str | None = Field(
        default=None, alias="lastFailureTime", description="ISO 8601 timestamp of last failure"
    )
    last_state_change: str = Field(
        ..., alias="lastStateChange", description="ISO 8601 timestamp when state last changed"
    )

    # Rolling window tracking (last 10 requests)
    total_requests: int = Field(default=0, alias="totalRequests", description="Total requests in rolling window")
    failed_requests: int = Field(default=0, alias="failedRequests", description="Failed requests in rolling window")
    rolling_window: list[str] = Field(
        default_factory=list, alias="rollingWindow", description="Last 10 request outcomes: 'success' or 'failure'"
    )

    def to_dynamodb_item(self) -> dict:
        """Convert to DynamoDB item format."""
        from datetime import timedelta

        # TTL: 24 hours from now
        ttl = int((datetime.now(UTC) + timedelta(hours=24)).timestamp())

        return {
            "PK": f"WEBHOOK#{self.webhook_id}",
            "SK": "CIRCUIT_STATE",
            "EntityType": "WEBHOOK_CIRCUIT_STATE",
            "webhook_id": self.webhook_id,
            "circuit_state": self.circuit_state.value,
            "failure_count": self.failure_count,
            "last_failure_time": self.last_failure_time,
            "last_state_change": self.last_state_change,
            "total_requests": self.total_requests,
            "failed_requests": self.failed_requests,
            "rolling_window": self.rolling_window,
            "ttl": ttl,
        }

    @classmethod
    def from_dynamodb_item(cls, item: dict) -> "WebhookCircuitState":
        """Create WebhookCircuitState from DynamoDB item."""
        return cls(
            webhookId=item["webhook_id"],
            circuitState=CircuitState(item.get("circuit_state", "closed")),
            failureCount=item.get("failure_count", 0),
            lastFailureTime=item.get("last_failure_time"),
            lastStateChange=item["last_state_change"],
            totalRequests=item.get("total_requests", 0),
            failedRequests=item.get("failed_requests", 0),
            rollingWindow=item.get("rolling_window", []),
        )


class Webhook(BaseModel):
    """
    Webhook registration configuration.

    Stores webhook endpoint details and event subscriptions.
    Secret stored in AWS Secrets Manager for security.
    """

    model_config = ConfigDict(populate_by_name=True)

    # Identifiers
    webhook_id: str = Field(..., alias="webhookId", description="Unique webhook identifier")
    company_id: str = Field(..., alias="companyId", description="Company that owns this webhook (multi-tenancy)")

    # Webhook configuration
    target_url: str = Field(..., alias="targetUrl", description="HTTPS endpoint to receive webhook POSTs")
    events: list[WebhookEvent] = Field(
        ..., description="Events to subscribe to (e.g., ['request.decided', 'request.expired'])"
    )

    # Security
    secret_arn: str = Field(..., alias="secretArn", description="AWS Secrets Manager ARN for HMAC signing secret")

    # Status
    active: bool = Field(default=True, description="Whether webhook is active (can be disabled without deletion)")

    # Metadata
    created_at: str = Field(..., alias="createdAt", description="ISO 8601 timestamp of registration")
    created_by: str = Field(..., alias="createdBy", description="User ID who registered the webhook")

    # Optional fields
    description: str | None = Field(default=None, description="Optional description of webhook purpose")
    last_delivery_at: str | None = Field(
        default=None, alias="lastDeliveryAt", description="ISO 8601 timestamp of last successful delivery"
    )
    failure_count: int = Field(
        default=0, alias="failureCount", description="Count of consecutive failures (for circuit breaker)"
    )

    @field_validator("target_url")
    @classmethod
    def validate_https(cls, v: str) -> str:
        """Ensure webhook URL uses HTTPS."""
        if not v.startswith("https://"):
            raise ValueError("Webhook target_url must use HTTPS")
        return v

    def to_dynamodb_item(self) -> dict:
        """Convert to DynamoDB item format."""
        return {
            "PK": f"WEBHOOK#{self.webhook_id}",
            "SK": "METADATA",
            "GSI1PK": f"COMPANY#{self.company_id}",
            "GSI1SK": f"WEBHOOK#{self.webhook_id}",
            "EntityType": "WEBHOOK",
            "webhook_id": self.webhook_id,
            "company_id": self.company_id,
            "target_url": self.target_url,
            "events": [e.value for e in self.events],
            "secret_arn": self.secret_arn,
            "active": self.active,
            "created_at": self.created_at,
            "created_by": self.created_by,
            "description": self.description,
            "last_delivery_at": self.last_delivery_at,
            "failure_count": self.failure_count,
        }

    @classmethod
    def from_dynamodb_item(cls, item: dict) -> "Webhook":
        """Create Webhook from DynamoDB item."""
        return cls(
            webhookId=item["webhook_id"],
            companyId=item["company_id"],
            targetUrl=item["target_url"],
            events=[WebhookEvent(e) for e in item["events"]],
            secretArn=item["secret_arn"],
            active=item.get("active", True),
            createdAt=item["created_at"],
            createdBy=item["created_by"],
            description=item.get("description"),
            lastDeliveryAt=item.get("last_delivery_at"),
            failureCount=item.get("failure_count", 0),
        )


class WebhookDelivery(BaseModel):
    """
    Webhook delivery attempt tracking.

    Records each delivery attempt for debugging and retry logic.
    Added project_id for project-level filtering.
    """

    model_config = ConfigDict(populate_by_name=True)

    # Identifiers
    delivery_id: str = Field(..., alias="deliveryId", description="Unique delivery attempt ID")
    webhook_id: str = Field(..., alias="webhookId", description="Webhook that was triggered")
    request_id: str = Field(..., alias="requestId", description="Decision request that triggered the webhook")
    project_id: str | None = Field(default=None, alias="projectId", description="Project ID for project-level filtering")

    # Event details
    event_type: WebhookEvent = Field(..., alias="eventType", description="Event that triggered the webhook")
    payload: dict = Field(..., description="Event payload sent to webhook endpoint")

    # Delivery status
    status: WebhookStatus = Field(default=WebhookStatus.PENDING, description="Delivery status")
    attempt_count: int = Field(default=1, alias="attemptCount", description="Number of delivery attempts (for retries)")

    # Response tracking
    response_code: int | None = Field(
        default=None, alias="responseCode", description="HTTP response code from webhook endpoint"
    )
    response_body: str | None = Field(
        default=None, alias="responseBody", description="Response body (truncated to 1KB)"
    )
    error_message: str | None = Field(
        default=None, alias="errorMessage", description="Error message if delivery failed"
    )

    # Timing
    created_at: str = Field(..., alias="createdAt", description="ISO 8601 timestamp when delivery was queued")
    delivered_at: str | None = Field(
        default=None, alias="deliveredAt", description="ISO 8601 timestamp when delivery succeeded"
    )
    next_retry_at: str | None = Field(
        default=None, alias="nextRetryAt", description="ISO 8601 timestamp for next retry attempt"
    )

    # Metadata
    latency_ms: float | None = Field(default=None, alias="latencyMs", description="Delivery latency in milliseconds")

    def to_dynamodb_item(self) -> dict:
        """Convert to DynamoDB item format."""
        item = {
            "PK": f"WEBHOOK#{self.webhook_id}",
            "SK": f"DELIVERY#{self.delivery_id}",
            "GSI1PK": f"REQUEST#{self.request_id}",
            "GSI1SK": f"DELIVERY#{self.created_at}",
            "EntityType": "WEBHOOK_DELIVERY",
            "delivery_id": self.delivery_id,
            "webhook_id": self.webhook_id,
            "request_id": self.request_id,
            "event_type": self.event_type.value,
            "payload": self.payload,
            "status": self.status.value,
            "attempt_count": self.attempt_count,
            "response_code": self.response_code,
            "response_body": self.response_body[:1024] if self.response_body else None,
            "error_message": self.error_message,
            "created_at": self.created_at,
            "delivered_at": self.delivered_at,
            "next_retry_at": self.next_retry_at,
            "latency_ms": self.latency_ms,
        }
        # Add project_id for project-level filtering
        if self.project_id:
            item["project_id"] = self.project_id
            # GSI for project-level queries
            item["GSI3PK"] = f"PROJECT#{self.project_id}"
            item["GSI3SK"] = f"DELIVERY#{self.created_at}"
        return item

    @classmethod
    def from_dynamodb_item(cls, item: dict) -> "WebhookDelivery":
        """Create WebhookDelivery from DynamoDB item."""
        return cls(
            deliveryId=item["delivery_id"],
            webhookId=item["webhook_id"],
            requestId=item["request_id"],
            projectId=item.get("project_id"),  # project-level filtering
            eventType=WebhookEvent(item["event_type"]),
            payload=item["payload"],
            status=WebhookStatus(item["status"]),
            attemptCount=item.get("attempt_count", 1),
            responseCode=item.get("response_code"),
            responseBody=item.get("response_body"),
            errorMessage=item.get("error_message"),
            createdAt=item["created_at"],
            deliveredAt=item.get("delivered_at"),
            nextRetryAt=item.get("next_retry_at"),
            latencyMs=item.get("latency_ms"),
        )
