"""
Circuit Breaker Event Model

Tracks circuit breaker state transitions for customer visibility.
Stored in Gateway DynamoDB table under the webhook.

Schema:
- PK: WEBHOOK#{webhook_id}
- SK: CB_EVENT#{timestamp}

Customer-facing circuit breaker history.
"""

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class CircuitBreakerEvent(BaseModel):
    """
    Circuit breaker state transition event.

    Stored under the webhook for easy querying:
    PK=WEBHOOK#{webhook_id}, SK=CB_EVENT#{timestamp}
    """

    model_config = ConfigDict(populate_by_name=True)

    webhook_id: str = Field(..., alias="webhookId", description="Webhook ID")
    event_type: str = Field(
        ..., alias="eventType", description="Event type: opened, closed, half_open, reset"
    )
    timestamp: str = Field(..., description="ISO 8601 timestamp of the event")

    # Previous and new state for clarity
    previous_state: str | None = Field(
        default=None, alias="previousState", description="Previous circuit state"
    )
    new_state: str = Field(..., alias="newState", description="New circuit state after transition")

    # Context for the transition
    failure_count: int = Field(
        default=0, alias="failureCount", description="Consecutive failure count at transition"
    )
    failure_rate: float | None = Field(
        default=None, alias="failureRate", description="Failure rate (0-1) if rate threshold triggered"
    )
    reason: str = Field(..., description="Human-readable reason for the transition")

    # Optional - link to triggering delivery (for debugging)
    request_id: str | None = Field(
        default=None, alias="requestId", description="Request ID that triggered the transition"
    )

    def to_dynamodb_item(self) -> dict[str, Any]:
        """Convert to DynamoDB item format."""
        return {
            "PK": f"WEBHOOK#{self.webhook_id}",
            "SK": f"CB_EVENT#{self.timestamp}",
            "entity_type": "CircuitBreakerEvent",
            "webhook_id": self.webhook_id,
            "event_type": self.event_type,
            "timestamp": self.timestamp,
            "previous_state": self.previous_state,
            "new_state": self.new_state,
            "failure_count": self.failure_count,
            "failure_rate": self.failure_rate,
            "reason": self.reason,
            "request_id": self.request_id,
        }

    @classmethod
    def from_dynamodb_item(cls, item: dict[str, Any]) -> "CircuitBreakerEvent":
        """Create from DynamoDB item."""
        return cls(
            webhook_id=item["webhook_id"],
            event_type=item["event_type"],
            timestamp=item["timestamp"],
            previous_state=item.get("previous_state"),
            new_state=item["new_state"],
            failure_count=item.get("failure_count", 0),
            failure_rate=item.get("failure_rate"),
            reason=item["reason"],
            request_id=item.get("request_id"),
        )


def create_circuit_breaker_event(
    webhook_id: str,
    event_type: str,
    new_state: str,
    reason: str,
    previous_state: str | None = None,
    failure_count: int = 0,
    failure_rate: float | None = None,
    request_id: str | None = None,
) -> CircuitBreakerEvent:
    """Factory function to create a CircuitBreakerEvent with current timestamp."""
    return CircuitBreakerEvent(
        webhook_id=webhook_id,
        event_type=event_type,
        timestamp=datetime.now(UTC).isoformat(),
        previous_state=previous_state,
        new_state=new_state,
        failure_count=failure_count,
        failure_rate=failure_rate,
        reason=reason,
        request_id=request_id,
    )
