"""
Delivery Record Model

Tracks notification delivery attempts for customer visibility.
Stored in Gateway DynamoDB table under the request.

Schema:
- PK: REQ#{request_id}
- SK: DELIVERY#{timestamp}#{channel}

Customer-facing delivery history.
"""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class DeliveryRecord(BaseModel):
    """
    Notification delivery attempt record.

    Stored under the request for easy querying:
    PK=REQ#{request_id}, SK=DELIVERY#{timestamp}#{channel}
    """

    model_config = ConfigDict(populate_by_name=True)

    request_id: str = Field(..., alias="requestId", description="Decision request ID")
    project_id: str | None = Field(default=None, alias="projectId", description="Project ID")
    channel: str = Field(..., description="Delivery channel: email, slack, webhook")
    recipient: str = Field(..., description="Recipient: email address, channel ID, webhook ID")
    status: str = Field(..., description="Delivery status: sent, failed, pending")
    timestamp: str = Field(..., description="ISO 8601 timestamp of delivery attempt")

    # Optional fields
    error_code: str | None = Field(default=None, alias="errorCode", description="Error code if failed")
    error_message: str | None = Field(default=None, alias="errorMessage", description="Error details if failed")
    status_code: int | None = Field(default=None, alias="statusCode", description="HTTP status code (webhooks)")
    latency_ms: float | None = Field(default=None, alias="latencyMs", description="Delivery latency in ms")
    attempt: int = Field(default=1, description="Attempt number (for retries)")
    message_id: str | None = Field(default=None, alias="messageId", description="External message ID (SES, Slack ts)")
    payload: dict | None = Field(default=None, description="Request payload (only stored on errors for debugging)")

    def to_dynamodb_item(self) -> dict[str, Any]:
        """Convert to DynamoDB item format."""
        item = {
            "PK": f"REQ#{self.request_id}",
            "SK": f"DELIVERY#{self.timestamp}#{self.channel}",
            # GSI4: Query deliveries by channel+recipient (e.g., all webhook deliveries for a webhook_id)
            "GSI4PK": f"DELIVERY#{self.channel}#{self.recipient}",
            "GSI4SK": self.timestamp,
            "entity_type": "DeliveryRecord",
            "request_id": self.request_id,
            "project_id": self.project_id,
            "channel": self.channel,
            "recipient": self.recipient,
            "status": self.status,
            "timestamp": self.timestamp,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "status_code": self.status_code,
            # DynamoDB requires Decimal for numeric types, not float
            "latency_ms": Decimal(str(round(self.latency_ms, 2))) if self.latency_ms is not None else None,
            "attempt": self.attempt,
            "message_id": self.message_id,
        }
        # Only store payload on errors (to save space)
        if self.payload is not None:
            item["payload"] = self.payload
        return item

    @classmethod
    def from_dynamodb_item(cls, item: dict[str, Any]) -> "DeliveryRecord":
        """Create from DynamoDB item."""
        # Convert Decimal back to float for latency_ms
        latency_ms = item.get("latency_ms")
        if latency_ms is not None and isinstance(latency_ms, Decimal):
            latency_ms = float(latency_ms)

        return cls(
            request_id=item["request_id"],
            project_id=item.get("project_id"),
            channel=item["channel"],
            recipient=item["recipient"],
            status=item["status"],
            timestamp=item["timestamp"],
            error_code=item.get("error_code"),
            error_message=item.get("error_message"),
            status_code=item.get("status_code"),
            latency_ms=latency_ms,
            attempt=item.get("attempt", 1),
            message_id=item.get("message_id"),
            payload=item.get("payload"),
        )


def create_delivery_record(
    request_id: str,
    channel: str,
    recipient: str,
    status: str,
    latency_ms: float | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
    status_code: int | None = None,
    attempt: int = 1,
    message_id: str | None = None,
    payload: dict | None = None,
    project_id: str | None = None,
) -> DeliveryRecord:
    """Factory function to create a DeliveryRecord with current timestamp."""
    return DeliveryRecord(
        request_id=request_id,
        project_id=project_id,
        channel=channel,
        recipient=recipient,
        status=status,
        timestamp=datetime.now(UTC).isoformat(),
        latency_ms=latency_ms,
        error_code=error_code,
        error_message=error_message,
        status_code=status_code,
        attempt=attempt,
        message_id=message_id,
        payload=payload,
    )
