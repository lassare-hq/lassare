"""
Webhook Retry Service

Webhook retry with exponential backoff and DLQ handling.

Provides:
- Exponential backoff retry scheduling (1min, 2min, 4min, 8min, 16min)
- Dead Letter Queue (DLQ) for max retry exhaustion
- Retry batch processing for Lambda workers
- Retry status tracking

Webhooks & Extensions
"""

import logging
from datetime import UTC, datetime, timedelta

import boto3
from botocore.exceptions import ClientError

from src.models.webhook import WebhookDelivery, WebhookStatus
from src.repositories.webhook_repo import WebhookDeliveryRepository, WebhookRepository
from src.services.webhook_service import WebhookService
from src.utils.config import get_settings

logger = logging.getLogger(__name__)


class WebhookRetryService:
    """
    Service for webhook retry with exponential backoff.

    Features:
    - Exponential backoff: 2^(attempt-1) minutes (1, 2, 4, 8, 16 min)
    - Max 5 retry attempts before DLQ
    - SQS integration for async retry processing
    - DLQ for permanently failed deliveries
    """

    # Retry configuration (5s, 15s, 45s exponential backoff)
    MAX_RETRY_ATTEMPTS = 3  # Max 3 retry attempts before DLQ
    BASE_RETRY_DELAY_SECONDS = 5  # First retry after 5 seconds

    # SQS queue names (configured in environment)
    RETRY_QUEUE_NAME = "lassare-webhook-retry-queue"
    DLQ_NAME = "lassare-webhook-dlq"

    def __init__(
        self,
        webhook_service: WebhookService | None = None,
        webhook_repo: WebhookRepository | None = None,
        delivery_repo: WebhookDeliveryRepository | None = None,
    ):
        """Initialize service with dependencies."""
        self.webhook_service = webhook_service or WebhookService()
        self.webhook_repo = webhook_repo or WebhookRepository()
        self.delivery_repo = delivery_repo or WebhookDeliveryRepository()

        # AWS SQS client
        settings = get_settings()
        self.sqs_client = boto3.client("sqs", region_name=settings.aws_region)

        # Get queue URLs (cache these)
        self.retry_queue_url = self._get_queue_url(self.RETRY_QUEUE_NAME)
        self.dlq_url = self._get_queue_url(self.DLQ_NAME)

    def schedule_retry(self, delivery: WebhookDelivery, webhook_id: str, error_message: str | None = None) -> bool:
        """
        Schedule webhook delivery retry with exponential backoff.

        Backoff schedule:
        - Attempt 1 → Retry after 5 seconds
        - Attempt 2 → Retry after 15 seconds
        - Attempt 3 → Retry after 45 seconds
        - Attempt 4 → Send to DLQ (max retries exceeded)

        Args:
            delivery: WebhookDelivery that failed
            webhook_id: Webhook ID
            error_message: Reason for failure

        Returns:
            True if retry scheduled, False if max retries exceeded (sent to DLQ)
        """
        current_attempt = delivery.attempt_count

        # Check if max retries exceeded
        if current_attempt >= self.MAX_RETRY_ATTEMPTS:
            logger.warning(
                f"Max retry attempts exceeded for delivery {delivery.delivery_id}",
                extra={"delivery_id": delivery.delivery_id, "webhook_id": webhook_id, "attempt_count": current_attempt},
            )
            self.send_to_dlq(delivery, webhook_id, error_message)
            return False

        # Calculate exponential backoff delay (seconds)
        delay_seconds = self._calculate_backoff_delay(current_attempt)
        next_retry_at = datetime.now(UTC) + timedelta(seconds=delay_seconds)

        # Update delivery record with RETRYING status and next_retry_at
        self.delivery_repo.update_status(
            delivery_id=delivery.delivery_id,
            webhook_id=webhook_id,
            status=WebhookStatus.RETRYING,
            error_message=error_message,
        )

        # Schedule retry message in SQS with delay
        self._enqueue_retry(
            delivery_id=delivery.delivery_id,
            webhook_id=webhook_id,
            delay_seconds=delay_seconds,
            next_retry_at=next_retry_at.isoformat(),
        )

        logger.info(
            f"Scheduled retry for delivery {delivery.delivery_id} in {delay_seconds} seconds",
            extra={
                "delivery_id": delivery.delivery_id,
                "webhook_id": webhook_id,
                "attempt_count": current_attempt,
                "next_retry_at": next_retry_at.isoformat(),
                "delay_seconds": delay_seconds,
            },
        )

        return True

    def process_retry(self, delivery_id: str, webhook_id: str) -> bool:
        """
        Process a single retry attempt.

        Invoked by Lambda worker when retry message is received from SQS.

        Args:
            delivery_id: Delivery ID to retry
            webhook_id: Webhook ID

        Returns:
            True if retry succeeded, False if failed (will reschedule)
        """
        try:
            # Get webhook configuration
            webhook = self.webhook_repo.get(webhook_id, company_id=None)  # TODO: Get company_id from delivery
            if not webhook:
                logger.error(f"Webhook {webhook_id} not found for retry")
                return False

            # Get delivery record
            deliveries = self.delivery_repo.list_by_webhook(webhook_id, limit=1000)
            delivery = next((d for d in deliveries if d.delivery_id == delivery_id), None)
            if not delivery:
                logger.error(f"Delivery {delivery_id} not found for retry")
                return False

            # Increment attempt count
            new_attempt_count = delivery.attempt_count + 1

            # Retry delivery
            logger.info(
                f"Retrying delivery {delivery_id} (attempt #{new_attempt_count})",
                extra={"delivery_id": delivery_id, "webhook_id": webhook_id, "attempt_count": new_attempt_count},
            )

            # Use webhook service to redeliver (it handles signature, HTTP POST, etc.)
            # We need to update the attempt count first
            delivery.attempt_count = new_attempt_count

            result = self.webhook_service.deliver_event(
                webhook=webhook,
                event_type=delivery.event_type,
                request_id=delivery.request_id,
                payload=delivery.payload,
            )

            # Check if delivery succeeded
            if result and result.status == WebhookStatus.SUCCESS:
                logger.info(f"Retry succeeded for delivery {delivery_id}")
                return True
            else:
                logger.warning(f"Retry failed for delivery {delivery_id}")
                # Schedule another retry if attempts remain
                self.schedule_retry(delivery, webhook_id, error_message="Retry failed")
                return False

        except Exception as e:
            logger.error(f"Failed to process retry for delivery {delivery_id}: {e}", exc_info=True)
            return False

    def send_to_dlq(self, delivery: WebhookDelivery, webhook_id: str, error_message: str | None = None) -> None:
        """
        Send permanently failed delivery to Dead Letter Queue.

        Args:
            delivery: WebhookDelivery that exhausted retries
            webhook_id: Webhook ID
            error_message: Final error message
        """
        try:
            # Update delivery status to FAILED (permanent)
            self.delivery_repo.update_status(
                delivery_id=delivery.delivery_id,
                webhook_id=webhook_id,
                status=WebhookStatus.FAILED,
                error_message=f"Max retries exceeded ({self.MAX_RETRY_ATTEMPTS} attempts). {error_message or ''}",
            )

            # Send to DLQ for manual investigation
            dlq_message = {
                "delivery_id": delivery.delivery_id,
                "webhook_id": webhook_id,
                "request_id": delivery.request_id,
                "event_type": delivery.event_type.value,
                "attempt_count": delivery.attempt_count,
                "error_message": error_message,
                "failed_at": datetime.now(UTC).isoformat(),
                "payload": delivery.payload,
            }

            self.sqs_client.send_message(QueueUrl=self.dlq_url, MessageBody=str(dlq_message))

            logger.error(
                f"Delivery {delivery.delivery_id} sent to DLQ after {delivery.attempt_count} attempts",
                extra={
                    "delivery_id": delivery.delivery_id,
                    "webhook_id": webhook_id,
                    "request_id": delivery.request_id,
                    "attempt_count": delivery.attempt_count,
                    "error": error_message,
                },
            )

            # Alert admins (could integrate with SNS here)
            self._alert_dlq_delivery(delivery, webhook_id)

            # Emit CloudWatch metric for DLQ depth monitoring
            self._emit_dlq_metric()

        except Exception as e:
            logger.error(f"Failed to send delivery to DLQ: {e}", exc_info=True)

    def process_retry_batch(self, batch_size: int = 10) -> dict[str, int]:
        """
        Process batch of retries (for scheduled Lambda execution).

        This method queries for deliveries with next_retry_at <= now
        and processes them in batch.

        Args:
            batch_size: Number of retries to process

        Returns:
            Dict with counts:
                - processed: Total retries processed
                - succeeded: Successful retries
                - failed: Failed retries
                - dlq: Sent to DLQ
        """
        logger.info(f"Processing webhook retry batch (size={batch_size})")

        stats = {"processed": 0, "succeeded": 0, "failed": 0, "dlq": 0}

        # Note: This is a simplified implementation
        # In production, you'd query DynamoDB for retries with next_retry_at <= now
        # For now, we rely on SQS delayed messages to trigger retries

        return stats

    # Private helper methods

    def _calculate_backoff_delay(self, attempt_count: int) -> int:
        """
        Calculate exponential backoff delay in seconds.

        Formula: BASE_DELAY * 3^(attempt_count - 1)
        - Attempt 1: 5 * 3^0 = 5 seconds
        - Attempt 2: 5 * 3^1 = 15 seconds
        - Attempt 3: 5 * 3^2 = 45 seconds

        Args:
            attempt_count: Current attempt number (1-indexed)

        Returns:
            Delay in seconds
        """
        return self.BASE_RETRY_DELAY_SECONDS * (3 ** (attempt_count - 1))

    def _enqueue_retry(self, delivery_id: str, webhook_id: str, delay_seconds: int, next_retry_at: str) -> None:
        """
        Enqueue retry message in SQS with delay.

        Args:
            delivery_id: Delivery ID
            webhook_id: Webhook ID
            delay_seconds: Delay before message becomes visible
            next_retry_at: ISO 8601 timestamp for next retry
        """
        try:
            message = {"delivery_id": delivery_id, "webhook_id": webhook_id, "next_retry_at": next_retry_at}

            # SQS delay is max 900 seconds (15 minutes)
            # For longer delays, use SQS message attributes with a scheduler
            sqs_delay = min(delay_seconds, 900)

            self.sqs_client.send_message(
                QueueUrl=self.retry_queue_url,
                MessageBody=str(message),
                DelaySeconds=sqs_delay,
                MessageAttributes={
                    "DeliveryId": {"StringValue": delivery_id, "DataType": "String"},
                    "WebhookId": {"StringValue": webhook_id, "DataType": "String"},
                    "NextRetryAt": {"StringValue": next_retry_at, "DataType": "String"},
                },
            )

            logger.debug(
                f"Enqueued retry message for delivery {delivery_id} with {sqs_delay}s delay",
                extra={"delivery_id": delivery_id, "webhook_id": webhook_id, "delay_seconds": sqs_delay},
            )

        except ClientError as e:
            logger.error(f"Failed to enqueue retry message: {e}", exc_info=True)
            raise

    def _get_queue_url(self, queue_name: str) -> str | None:
        """
        Get SQS queue URL by name.

        Args:
            queue_name: Queue name

        Returns:
            Queue URL or None if not found
        """
        try:
            response = self.sqs_client.get_queue_url(QueueName=queue_name)
            return response["QueueUrl"]

        except ClientError as e:
            if e.response["Error"]["Code"] == "AWS.SimpleQueueService.NonExistentQueue":
                logger.warning(f"SQS queue {queue_name} does not exist")
                return None
            else:
                logger.error(f"Failed to get queue URL for {queue_name}: {e}", exc_info=True)
                raise

    def _alert_dlq_delivery(self, delivery: WebhookDelivery, webhook_id: str) -> None:
        """
        Alert admins when delivery is sent to DLQ.

        Could integrate with SNS, PagerDuty, etc.

        Args:
            delivery: WebhookDelivery sent to DLQ
            webhook_id: Webhook ID
        """
        # TODO: Integrate with SNS or alerting service
        logger.critical(
            f"[ALERT] Webhook delivery sent to DLQ: {delivery.delivery_id}",
            extra={
                "delivery_id": delivery.delivery_id,
                "webhook_id": webhook_id,
                "request_id": delivery.request_id,
                "event_type": delivery.event_type.value,
                "attempt_count": delivery.attempt_count,
            },
        )

    def _emit_dlq_metric(self) -> None:
        """
        Emit CloudWatch metric for DLQ depth monitoring.

        CloudWatch alarm triggered when DLQ depth > 10 messages.

        This metric enables CloudWatch alarms to be configured:
        - Alarm condition: webhook.dlq.depth > 10
        - Action: SNS notification to admin
        """
        try:
            # Query DLQ depth from SQS
            response = self.sqs_client.get_queue_attributes(
                QueueUrl=self.dlq_url, AttributeNames=["ApproximateNumberOfMessages"]
            )

            dlq_depth = int(response["Attributes"].get("ApproximateNumberOfMessages", 0))

            # Emit CloudWatch metric
            from src.utils.observability import get_metrics_service

            metrics = get_metrics_service()
            metrics.put_metric("webhook.dlq.depth", dlq_depth)

            logger.debug(f"DLQ depth: {dlq_depth} messages")

        except Exception as e:
            logger.error(f"Failed to emit DLQ metric: {e}", exc_info=True)
