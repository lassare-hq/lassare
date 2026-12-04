"""
Delivery Record Repository

Stores and retrieves notification delivery attempts from DynamoDB.
Records are stored under the request: PK=REQ#{id}, SK=DELIVERY#{timestamp}#{channel}

Customer-facing delivery history.
"""

import logging
import os

import boto3
from boto3.dynamodb.conditions import Key

from src.models.delivery_record import DeliveryRecord

logger = logging.getLogger(__name__)


class DeliveryRecordRepository:
    """Repository for notification delivery records."""

    def __init__(self, table_name: str | None = None, region_name: str = "us-east-1") -> None:
        """Initialize repository."""
        self.dynamodb = boto3.resource("dynamodb", region_name=region_name)
        if table_name is None:
            env = os.environ.get("ENVIRONMENT", "dev")
            table_name = os.environ.get("DYNAMODB_TABLE_NAME", f"lassare-main-{env}")
        self.table = self.dynamodb.Table(table_name)

    def save(self, record: DeliveryRecord) -> None:
        """
        Save a delivery record.

        Args:
            record: DeliveryRecord to save
        """
        try:
            item = record.to_dynamodb_item()
            # Remove None values
            item = {k: v for k, v in item.items() if v is not None}
            self.table.put_item(Item=item)
            logger.debug(
                f"Saved delivery record for {record.request_id}",
                extra={"request_id": record.request_id, "channel": record.channel},
            )
        except Exception as e:
            # Don't fail the notification if recording fails
            logger.error(f"Failed to save delivery record: {e}", exc_info=True)

    def get_by_request(self, request_id: str, limit: int = 50) -> list[DeliveryRecord]:
        """
        Get all delivery records for a request.

        Args:
            request_id: Decision request ID
            limit: Maximum records to return

        Returns:
            List of DeliveryRecord sorted by timestamp descending
        """
        try:
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(f"REQ#{request_id}") & Key("SK").begins_with("DELIVERY#"),
                Limit=limit,
                ScanIndexForward=False,  # Newest first
            )
            return [DeliveryRecord.from_dynamodb_item(item) for item in response.get("Items", [])]
        except Exception as e:
            logger.error(f"Failed to get delivery records for {request_id}: {e}", exc_info=True)
            return []


# Global instance for convenience
_repo_instance: DeliveryRecordRepository | None = None


def get_delivery_repo() -> DeliveryRecordRepository:
    """Get or create global repository instance."""
    global _repo_instance
    if _repo_instance is None:
        _repo_instance = DeliveryRecordRepository()
    return _repo_instance
