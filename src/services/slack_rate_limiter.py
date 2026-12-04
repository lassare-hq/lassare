"""
Slack Rate Limiter Service

Slack rate limiting (reactive + proactive).

Features:
- Proactive: Check message count before sending (20 messages/minute)
- Reactive: Handle HTTP 429 responses with Retry-After header
- SQS integration: Queue messages when rate limited
- CloudWatch metrics

Slack rate limiting requirement

Slack Rate Limits:
- Tier 2 (chat.postMessage): 1 message per second
- Workspace-wide: ~20 messages per minute practical limit
- HTTP 429 with Retry-After header when exceeded
"""

import logging
import time
from typing import Any

import boto3
from botocore.exceptions import ClientError

from src.repositories.rate_limit_repo import RateLimitCounterRepository
from src.utils.config import get_settings
from src.utils.observability import get_metrics_service

logger = logging.getLogger(__name__)
metrics = get_metrics_service()


class SlackRateLimiter:
    """
    Service for Slack rate limiting.

    Implements both proactive and reactive rate limiting strategies
    to prevent hitting Slack's rate limits.
    """

    def __init__(
        self,
        rate_limit_repo: RateLimitCounterRepository | None = None,
        sqs_client: Any | None = None,
        rate_limit_per_minute: int = 20,
    ):
        """
        Initialize Slack rate limiter.

        Args:
            rate_limit_repo: Repository for rate limit counters
            sqs_client: AWS SQS client (defaults to boto3.client('sqs'))
            rate_limit_per_minute: Messages per minute limit (default: 20)
        """
        self.rate_limit_repo = rate_limit_repo or RateLimitCounterRepository()
        self.sqs_client = sqs_client or boto3.client("sqs")
        self.rate_limit_per_minute = rate_limit_per_minute

        settings = get_settings()
        # SQS queue URL for delayed messages
        self.sqs_queue_url = getattr(settings, "sqs_notification_queue_url", None)

    def check_proactive_limit(self, workspace_id: str) -> tuple[bool, int | None]:
        """
        Check if workspace is under proactive rate limit (before sending).

        Args:
            workspace_id: Slack workspace ID

        Returns:
            Tuple of (can_send, remaining_capacity)
            - can_send: True if message can be sent now
            - remaining_capacity: Number of messages that can still be sent
        """
        try:
            # Get current count for this minute
            counter = self.rate_limit_repo.get_count(workspace_id)

            if counter is None:
                # No counter = no messages sent this minute
                return True, self.rate_limit_per_minute

            remaining = counter.remaining_capacity(self.rate_limit_per_minute)

            if remaining > 0:
                logger.debug(
                    f"Proactive rate limit check: OK ({remaining} remaining)",
                    extra={
                        "workspace_id": workspace_id,
                        "message_count": counter.message_count,
                        "remaining": remaining,
                    },
                )
                return True, remaining
            else:
                logger.warning(
                    f"Proactive rate limit exceeded for workspace {workspace_id}",
                    extra={
                        "workspace_id": workspace_id,
                        "message_count": counter.message_count,
                        "limit": self.rate_limit_per_minute,
                    },
                )
                metrics.put_metric("slack.rate_limit.proactive", 1)
                return False, 0

        except Exception as e:
            logger.error(
                f"Error checking proactive rate limit: {e}",
                extra={"workspace_id": workspace_id, "error": str(e)},
                exc_info=True,
            )
            # On error, allow sending (fail open)
            return True, None

    def acquire_send_slot(self, workspace_id: str) -> bool:
        """
        Acquire a send slot (increment counter).

        Call this AFTER successfully sending a message.

        Args:
            workspace_id: Slack workspace ID

        Returns:
            True if slot acquired successfully
        """
        try:
            counter = self.rate_limit_repo.increment_counter(workspace_id)

            logger.debug(
                f"Acquired send slot for {workspace_id} (count: {counter.message_count})",
                extra={"workspace_id": workspace_id, "message_count": counter.message_count},
            )

            return True

        except Exception as e:
            logger.error(
                f"Failed to acquire send slot: {e}",
                extra={"workspace_id": workspace_id, "error": str(e)},
                exc_info=True,
            )
            return False

    def handle_rate_limit_response(
        self, workspace_id: str, retry_after: int | None, message_data: dict[str, Any]
    ) -> tuple[bool, int | None]:
        """
        Handle Slack HTTP 429 rate limit response (reactive).

        Args:
            workspace_id: Slack workspace ID
            retry_after: Retry-After header value (seconds)
            message_data: Message data to retry/queue

        Returns:
            Tuple of (should_retry, delay_seconds)
            - should_retry: True if caller should retry immediately after delay
            - delay_seconds: How long to wait (if should_retry=True)
        """
        if retry_after is None:
            retry_after = 60  # Default to 60s if header missing

        logger.warning(
            f"Slack rate limit hit for workspace {workspace_id} (Retry-After: {retry_after}s)",
            extra={"workspace_id": workspace_id, "retry_after": retry_after},
        )

        # Emit metric
        metrics.put_metric("slack.rate_limit.hit", 1)

        if retry_after <= 60:
            # Short delay: Wait and retry immediately
            logger.info(
                f"Short Retry-After ({retry_after}s) - will wait and retry",
                extra={"workspace_id": workspace_id, "retry_after": retry_after},
            )
            return True, retry_after
        else:
            # Long delay: Queue to SQS for later processing
            logger.info(
                f"Long Retry-After ({retry_after}s) - queueing to SQS",
                extra={"workspace_id": workspace_id, "retry_after": retry_after},
            )

            queued = self._queue_message_to_sqs(
                workspace_id=workspace_id,
                message_data=message_data,
                delay_seconds=min(retry_after, 900),  # SQS max delay is 15 minutes
            )

            if queued:
                return False, None  # Don't retry immediately
            else:
                # Queueing failed, retry after short delay
                logger.error(
                    "Failed to queue message to SQS, will retry after 60s", extra={"workspace_id": workspace_id}
                )
                return True, 60

    def queue_if_rate_limited(self, workspace_id: str, message_data: dict[str, Any]) -> bool:
        """
        Queue message to SQS if proactive rate limit exceeded.

        Args:
            workspace_id: Slack workspace ID
            message_data: Message data to queue

        Returns:
            True if message queued (rate limited), False if can send now
        """
        can_send, remaining = self.check_proactive_limit(workspace_id)

        if can_send:
            # Not rate limited, can send
            return False

        # Rate limited, queue to SQS
        logger.info(
            f"Proactive rate limit exceeded, queueing message for {workspace_id}", extra={"workspace_id": workspace_id}
        )

        queued = self._queue_message_to_sqs(
            workspace_id=workspace_id,
            message_data=message_data,
            delay_seconds=60,  # Retry after 1 minute
        )

        if not queued:
            logger.error("Failed to queue rate-limited message", extra={"workspace_id": workspace_id})

        return True  # Message was queued (or failed to queue)

    def _queue_message_to_sqs(self, workspace_id: str, message_data: dict[str, Any], delay_seconds: int) -> bool:
        """
        Queue message to SQS with delay.

        Args:
            workspace_id: Slack workspace ID
            message_data: Message data to queue
            delay_seconds: Delay before processing (max 900)

        Returns:
            True if queued successfully
        """
        if not self.sqs_queue_url:
            logger.error("SQS queue URL not configured, cannot queue message", extra={"workspace_id": workspace_id})
            return False

        try:
            import json

            # Add metadata
            message_body = {
                "type": "slack_rate_limited",
                "workspace_id": workspace_id,
                "message_data": message_data,
                "queued_at": time.time(),
                "retry_after": delay_seconds,
            }

            # Send to SQS with delay
            response = self.sqs_client.send_message(
                QueueUrl=self.sqs_queue_url,
                MessageBody=json.dumps(message_body),
                DelaySeconds=min(delay_seconds, 900),  # SQS max is 900s (15 min)
                MessageAttributes={
                    "workspace_id": {"StringValue": workspace_id, "DataType": "String"},
                    "message_type": {"StringValue": "slack_rate_limited", "DataType": "String"},
                },
            )

            logger.info(
                f"Queued rate-limited message to SQS (delay: {delay_seconds}s)",
                extra={
                    "workspace_id": workspace_id,
                    "message_id": response["MessageId"],
                    "delay_seconds": delay_seconds,
                },
            )

            # Emit queue depth metric
            # Note: Approximate, would need CloudWatch query for accurate depth
            metrics.put_metric("slack.queue.depth", 1)

            return True

        except ClientError as e:
            logger.error(
                f"Failed to queue message to SQS: {e}",
                extra={"workspace_id": workspace_id, "error_code": e.response["Error"]["Code"], "error": str(e)},
                exc_info=True,
            )
            return False
        except Exception as e:
            logger.error(
                f"Unexpected error queuing message to SQS: {e}",
                extra={"workspace_id": workspace_id, "error": str(e)},
                exc_info=True,
            )
            return False

    def get_rate_limit_status(self, workspace_id: str) -> dict[str, Any]:
        """
        Get current rate limit status for workspace.

        Args:
            workspace_id: Slack workspace ID

        Returns:
            Dict with rate limit status
        """
        counter = self.rate_limit_repo.get_count(workspace_id)

        if counter is None:
            return {
                "workspace_id": workspace_id,
                "message_count": 0,
                "limit": self.rate_limit_per_minute,
                "remaining": self.rate_limit_per_minute,
                "is_rate_limited": False,
            }

        return {
            "workspace_id": workspace_id,
            "message_count": counter.message_count,
            "limit": self.rate_limit_per_minute,
            "remaining": counter.remaining_capacity(self.rate_limit_per_minute),
            "is_rate_limited": counter.is_rate_limited(self.rate_limit_per_minute),
            "minute_timestamp": counter.minute_timestamp,
        }


# Global rate limiter instance (singleton)
_rate_limiter: SlackRateLimiter | None = None


def get_slack_rate_limiter() -> SlackRateLimiter:
    """
    Get global SlackRateLimiter instance (singleton).

    Returns:
        SlackRateLimiter instance
    """
    global _rate_limiter

    if _rate_limiter is None:
        _rate_limiter = SlackRateLimiter()

    return _rate_limiter
