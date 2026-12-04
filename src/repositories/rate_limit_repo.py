"""
Rate Limit Counter Repository

Repository for RateLimitCounter model.

Provides:
- increment_counter: Increment message count for workspace/minute
- get_count: Get current count for workspace/minute
- Automatic TTL expiry (1 minute)

Used for proactive Slack rate limiting (20 messages/minute).
Slack rate limiting requirement
"""

import logging
from datetime import datetime

import boto3
from botocore.exceptions import ClientError

from src.models.rate_limit import RateLimitCounter
from src.utils.config import get_settings

logger = logging.getLogger(__name__)


class RateLimitCounterRepository:
    """Repository for managing Slack rate limit counters."""

    def __init__(self):
        """Initialize repository with DynamoDB table."""
        settings = get_settings()
        self.dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = self.dynamodb.Table(settings.dynamodb_table_name)

    def increment_counter(self, workspace_id: str, now: datetime | None = None) -> RateLimitCounter:
        """
        Increment message count for workspace in current minute.

        Uses DynamoDB atomic counter increment.

        Args:
            workspace_id: Slack workspace ID
            now: Current time (defaults to utcnow)

        Returns:
            Updated RateLimitCounter with new count
        """
        if now is None:
            now = datetime.utcnow()

        # Round to current minute
        minute_timestamp = int(now.timestamp()) // 60 * 60

        pk = f"SLACK#{workspace_id}"
        sk = f"RATE_LIMIT#{minute_timestamp}"

        # Calculate TTL (2 minutes from now for buffer)
        ttl = minute_timestamp + 120

        try:
            # Atomic increment using UpdateExpression
            response = self.table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression="SET message_count = if_not_exists(message_count, :zero) + :inc, "
                "last_updated = :now, "
                "#ttl = :ttl, "
                "workspace_id = :workspace_id, "
                "minute_timestamp = :minute_timestamp, "
                "entity_type = :entity_type, "
                "GSI1PK = :gsi1pk, "
                "GSI1SK = :gsi1sk",
                ExpressionAttributeNames={
                    "#ttl": "ttl"  # 'ttl' is a reserved word
                },
                ExpressionAttributeValues={
                    ":zero": 0,
                    ":inc": 1,
                    ":now": now.isoformat(),
                    ":ttl": ttl,
                    ":workspace_id": workspace_id,
                    ":minute_timestamp": minute_timestamp,
                    ":entity_type": "RATE_LIMIT_COUNTER",
                    ":gsi1pk": f"RATE_LIMIT#{workspace_id}",
                    ":gsi1sk": f"MINUTE#{minute_timestamp}",
                },
                ReturnValues="ALL_NEW",
            )

            logger.debug(
                f"Incremented rate limit counter for workspace {workspace_id}",
                extra={
                    "workspace_id": workspace_id,
                    "minute_timestamp": minute_timestamp,
                    "new_count": response["Attributes"]["message_count"],
                },
            )

            return RateLimitCounter.from_dynamodb_item(response["Attributes"])

        except ClientError as e:
            logger.error(
                f"Failed to increment rate limit counter: {e}",
                extra={"workspace_id": workspace_id, "minute_timestamp": minute_timestamp, "error": str(e)},
            )
            raise

    def get_count(self, workspace_id: str, minute_timestamp: int | None = None) -> RateLimitCounter | None:
        """
        Get current message count for workspace/minute.

        Args:
            workspace_id: Slack workspace ID
            minute_timestamp: Minute timestamp (defaults to current minute)

        Returns:
            RateLimitCounter if found, None otherwise
        """
        if minute_timestamp is None:
            minute_timestamp = RateLimitCounter.get_current_minute_timestamp()

        pk = f"SLACK#{workspace_id}"
        sk = f"RATE_LIMIT#{minute_timestamp}"

        try:
            response = self.table.get_item(Key={"PK": pk, "SK": sk})

            if "Item" not in response:
                # No counter exists yet for this minute
                return None

            counter = RateLimitCounter.from_dynamodb_item(response["Item"])

            # Check if expired (shouldn't happen due to TTL, but defensive)
            if counter.is_expired():
                logger.debug(
                    f"Rate limit counter expired for {workspace_id}",
                    extra={"workspace_id": workspace_id, "minute_timestamp": minute_timestamp},
                )
                return None

            return counter

        except ClientError as e:
            logger.error(
                f"Failed to get rate limit counter: {e}",
                extra={"workspace_id": workspace_id, "minute_timestamp": minute_timestamp, "error": str(e)},
            )
            return None

    def get_or_create_counter(self, workspace_id: str, now: datetime | None = None) -> RateLimitCounter:
        """
        Get existing counter or create new one for current minute.

        Args:
            workspace_id: Slack workspace ID
            now: Current time (defaults to utcnow)

        Returns:
            RateLimitCounter (existing or newly created)
        """
        if now is None:
            now = datetime.utcnow()

        minute_timestamp = int(now.timestamp()) // 60 * 60

        # Try to get existing counter
        counter = self.get_count(workspace_id, minute_timestamp)

        if counter is not None:
            return counter

        # Create new counter
        counter = RateLimitCounter.create_for_minute(workspace_id, now)

        try:
            item = counter.to_dynamodb_item()
            self.table.put_item(Item=item)

            logger.debug(
                f"Created new rate limit counter for {workspace_id}",
                extra={"workspace_id": workspace_id, "minute_timestamp": minute_timestamp},
            )

            return counter

        except ClientError as e:
            logger.error(
                f"Failed to create rate limit counter: {e}", extra={"workspace_id": workspace_id, "error": str(e)}
            )
            # Return the counter anyway (optimistic)
            return counter

    def is_rate_limited(self, workspace_id: str, limit: int = 20) -> bool:
        """
        Check if workspace is currently rate limited.

        Args:
            workspace_id: Slack workspace ID
            limit: Message limit per minute (default: 20)

        Returns:
            True if rate limit exceeded
        """
        counter = self.get_count(workspace_id)

        if counter is None:
            # No counter = no messages sent = not rate limited
            return False

        return counter.is_rate_limited(limit)

    def get_remaining_capacity(self, workspace_id: str, limit: int = 20) -> int:
        """
        Get remaining message capacity for workspace in current minute.

        Args:
            workspace_id: Slack workspace ID
            limit: Message limit per minute (default: 20)

        Returns:
            Number of messages that can still be sent
        """
        counter = self.get_count(workspace_id)

        if counter is None:
            # No counter = full capacity
            return limit

        return counter.remaining_capacity(limit)

    def reset_counter(self, workspace_id: str, minute_timestamp: int) -> bool:
        """
        Reset (delete) counter for specific minute.

        Normally not needed (TTL handles cleanup), but useful for testing.

        Args:
            workspace_id: Slack workspace ID
            minute_timestamp: Minute timestamp

        Returns:
            True if deleted successfully
        """
        pk = f"SLACK#{workspace_id}"
        sk = f"RATE_LIMIT#{minute_timestamp}"

        try:
            self.table.delete_item(Key={"PK": pk, "SK": sk})

            logger.debug(
                f"Reset rate limit counter for {workspace_id}",
                extra={"workspace_id": workspace_id, "minute_timestamp": minute_timestamp},
            )

            return True

        except ClientError as e:
            logger.error(
                f"Failed to reset rate limit counter: {e}", extra={"workspace_id": workspace_id, "error": str(e)}
            )
            return False
