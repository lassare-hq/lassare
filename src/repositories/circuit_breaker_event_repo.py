"""
Circuit Breaker Event Repository

Stores and retrieves circuit breaker state transitions from DynamoDB.
Records are stored under the webhook: PK=WEBHOOK#{id}, SK=CB_EVENT#{timestamp}

Customer-facing circuit breaker history.
"""

import logging
import os

import boto3
from boto3.dynamodb.conditions import Key

from src.models.circuit_breaker_event import CircuitBreakerEvent

logger = logging.getLogger(__name__)


class CircuitBreakerEventRepository:
    """Repository for circuit breaker event records."""

    def __init__(self, table_name: str | None = None, region_name: str = "us-east-1") -> None:
        """Initialize repository."""
        self.dynamodb = boto3.resource("dynamodb", region_name=region_name)
        if table_name is None:
            env = os.environ.get("ENVIRONMENT", "dev")
            table_name = os.environ.get("DYNAMODB_TABLE_NAME", f"lassare-main-{env}")
        self.table = self.dynamodb.Table(table_name)

    def save(self, event: CircuitBreakerEvent) -> None:
        """
        Save a circuit breaker event.

        Args:
            event: CircuitBreakerEvent to save
        """
        try:
            item = event.to_dynamodb_item()
            # Remove None values
            item = {k: v for k, v in item.items() if v is not None}
            self.table.put_item(Item=item)
            logger.info(
                f"Saved circuit breaker event for webhook {event.webhook_id}",
                extra={
                    "webhook_id": event.webhook_id,
                    "event_type": event.event_type,
                    "new_state": event.new_state,
                },
            )
        except Exception as e:
            # Log but don't fail the operation if recording fails
            logger.error(f"Failed to save circuit breaker event: {e}", exc_info=True)

    def get_by_webhook(self, webhook_id: str, limit: int = 50) -> list[CircuitBreakerEvent]:
        """
        Get all circuit breaker events for a webhook.

        Args:
            webhook_id: Webhook ID
            limit: Maximum records to return

        Returns:
            List of CircuitBreakerEvent sorted by timestamp descending (newest first)
        """
        try:
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(f"WEBHOOK#{webhook_id}") & Key("SK").begins_with("CB_EVENT#"),
                Limit=limit,
                ScanIndexForward=False,  # Newest first
            )
            return [CircuitBreakerEvent.from_dynamodb_item(item) for item in response.get("Items", [])]
        except Exception as e:
            logger.error(f"Failed to get circuit breaker events for webhook {webhook_id}: {e}", exc_info=True)
            return []

    def get_recent_events(self, webhook_id: str, hours: int = 24) -> list[CircuitBreakerEvent]:
        """
        Get recent circuit breaker events within the specified time window.

        Args:
            webhook_id: Webhook ID
            hours: Number of hours to look back

        Returns:
            List of CircuitBreakerEvent within the time window
        """
        from datetime import UTC, datetime, timedelta

        cutoff = (datetime.now(UTC) - timedelta(hours=hours)).isoformat()

        try:
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(f"WEBHOOK#{webhook_id}")
                & Key("SK").between(f"CB_EVENT#{cutoff}", "CB_EVENT#~"),  # ~ is after Z in ASCII
                ScanIndexForward=False,  # Newest first
            )
            return [CircuitBreakerEvent.from_dynamodb_item(item) for item in response.get("Items", [])]
        except Exception as e:
            logger.error(f"Failed to get recent circuit breaker events: {e}", exc_info=True)
            return []


# Global instance for convenience
_repo_instance: CircuitBreakerEventRepository | None = None


def get_circuit_breaker_event_repo() -> CircuitBreakerEventRepository:
    """Get or create global repository instance."""
    global _repo_instance
    if _repo_instance is None:
        _repo_instance = CircuitBreakerEventRepository()
    return _repo_instance
