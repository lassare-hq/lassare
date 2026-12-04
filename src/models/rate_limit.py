"""
Rate Limit Counter Model

RateLimitCounter model for tracking Slack message rates.

Tracks:
- Message count per workspace per minute
- Automatic TTL expiry (1 minute)
- Used for proactive rate limiting (20 messages/minute)

Slack rate limiting requirement
"""

import time
from dataclasses import dataclass
from datetime import datetime


@dataclass
class RateLimitCounter:
    """
    Model for tracking Slack message rate limits.

    Slack rate limits:
    - chat.postMessage: 1 message per second (tier 2)
    - Workspace-wide: ~20 messages per minute practical limit
    - HTTP 429 with Retry-After header when exceeded

    Attributes:
        workspace_id: Slack workspace ID (e.g., T1234567890)
        minute_timestamp: Timestamp rounded to minute (for grouping)
        message_count: Number of messages sent in this minute
        last_updated: Last time counter was incremented
        ttl: DynamoDB TTL (expires 1 minute after minute_timestamp)
    """

    workspace_id: str
    minute_timestamp: int  # Unix timestamp rounded to minute
    message_count: int
    last_updated: datetime

    # DynamoDB TTL (auto-expires after 1 minute)
    ttl: int | None = None

    # DynamoDB keys
    pk: str | None = None
    sk: str | None = None

    def __post_init__(self):
        """Generate DynamoDB keys and TTL if not provided."""
        if self.pk is None:
            self.pk = f"SLACK#{self.workspace_id}"
        if self.sk is None:
            self.sk = f"RATE_LIMIT#{self.minute_timestamp}"
        if self.ttl is None:
            # TTL: 2 minutes after minute_timestamp (gives buffer for queries)
            self.ttl = self.minute_timestamp + 120

    @classmethod
    def create_for_minute(cls, workspace_id: str, now: datetime | None = None) -> "RateLimitCounter":
        """
        Create counter for current minute.

        Args:
            workspace_id: Slack workspace ID
            now: Current time (defaults to utcnow)

        Returns:
            RateLimitCounter with message_count=0
        """
        if now is None:
            now = datetime.utcnow()

        # Round timestamp to minute
        minute_timestamp = int(now.timestamp()) // 60 * 60

        return cls(workspace_id=workspace_id, minute_timestamp=minute_timestamp, message_count=0, last_updated=now)

    @classmethod
    def get_current_minute_timestamp(cls) -> int:
        """
        Get current minute timestamp.

        Returns:
            Unix timestamp rounded down to minute
        """
        return int(time.time()) // 60 * 60

    def increment(self) -> None:
        """Increment message count."""
        self.message_count += 1
        self.last_updated = datetime.utcnow()

    def is_rate_limited(self, limit: int = 20) -> bool:
        """
        Check if rate limit is exceeded.

        Args:
            limit: Message limit per minute (default: 20)

        Returns:
            True if rate limit exceeded
        """
        return self.message_count >= limit

    def remaining_capacity(self, limit: int = 20) -> int:
        """
        Get remaining message capacity for this minute.

        Args:
            limit: Message limit per minute (default: 20)

        Returns:
            Number of messages that can still be sent
        """
        return max(0, limit - self.message_count)

    def is_expired(self) -> bool:
        """
        Check if counter has expired (TTL passed).

        Returns:
            True if counter should be expired
        """
        current_time = int(time.time())
        return current_time >= self.ttl

    def to_dynamodb_item(self) -> dict:
        """
        Convert to DynamoDB item format.

        Returns:
            Dict suitable for DynamoDB put_item operation
        """
        return {
            "PK": self.pk,
            "SK": self.sk,
            "GSI1PK": f"RATE_LIMIT#{self.workspace_id}",
            "GSI1SK": f"MINUTE#{self.minute_timestamp}",
            "workspace_id": self.workspace_id,
            "minute_timestamp": self.minute_timestamp,
            "message_count": self.message_count,
            "last_updated": self.last_updated.isoformat(),
            "ttl": self.ttl,  # DynamoDB TTL attribute
            "entity_type": "RATE_LIMIT_COUNTER",
        }

    @classmethod
    def from_dynamodb_item(cls, item: dict) -> "RateLimitCounter":
        """
        Create RateLimitCounter from DynamoDB item.

        Args:
            item: DynamoDB item dict

        Returns:
            RateLimitCounter instance
        """
        return cls(
            pk=item["PK"],
            sk=item["SK"],
            workspace_id=item["workspace_id"],
            minute_timestamp=int(item["minute_timestamp"]),
            message_count=int(item["message_count"]),
            last_updated=datetime.fromisoformat(item["last_updated"]),
            ttl=int(item["ttl"]) if "ttl" in item else None,
        )
