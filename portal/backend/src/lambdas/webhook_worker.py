"""
Webhook Worker Lambda

Lambda function that processes webhook delivery queue with exponential backoff retry.

Architecture:
- Triggered by SQS queue (lassare-webhook-delivery-{env}.fifo)
- Delivers webhooks via HTTP POST with HMAC signatures
- Retries with exponential backoff: 5s, 15s, 45s
- Updates circuit breaker state on repeated failures
- Moves failed events to DLQ after 3 attempts

Lambda Configuration:
- Memory: 1024MB
- Timeout: 5 minutes (300 seconds)
- Reserved concurrency: 10-50 (based on load)
"""

import asyncio
import json
import time
from typing import Any

from aws_lambda_powertools import Logger, Tracer
from aws_lambda_powertools.utilities.batch import (
    BatchProcessor,
    EventType,
    batch_processor,
)
from aws_lambda_powertools.utilities.data_classes.sqs_event import SQSRecord
from portal.backend.src.services.webhook_service import WebhookService

# Initialize AWS Lambda Powertools
logger = Logger()
tracer = Tracer()

# Initialize webhook service
webhook_service = WebhookService()

# Batch processor for SQS messages
processor = BatchProcessor(event_type=EventType.SQS)


# ============================================================================
# Message Processing
# ============================================================================


def record_handler(record: SQSRecord) -> dict[str, Any]:
    """
    Process individual SQS message (webhook delivery).

    Implements exponential backoff retry:
    - Attempt 1: Immediate
    - Attempt 2: 5s delay
    - Attempt 3: 15s delay
    - Attempt 4: 45s delay (final attempt)

    Args:
        record: SQS record from queue

    Returns:
        Processing result dict

    Raises:
        Exception: If all retries fail (moves to DLQ)
    """
    try:
        # Parse message body
        message = json.loads(record.body)

        webhook_id = message["webhook_id"]
        company_id = message["company_id"]
        project_id = message["project_id"]
        url = message["url"]
        secret = message["secret"]
        event_type = message["event_type"]
        payload = message["payload"]
        request_id = message["request_id"]
        queued_at = message.get("queued_at")

        # Get current attempt count from SQS attributes
        receive_count = int(record.attributes.get("ApproximateReceiveCount", "1"))

        logger.info(
            f"Processing webhook delivery (attempt {receive_count})",
            extra={
                "webhook_id": webhook_id,
                "request_id": request_id,
                "attempt": receive_count,
                "queued_at": queued_at,
            },
        )

        # Apply exponential backoff delay
        if receive_count > 1:
            delay_seconds = calculate_backoff_delay(receive_count)
            logger.info(
                f"Applying backoff delay: {delay_seconds}s",
                extra={"webhook_id": webhook_id, "attempt": receive_count},
            )
            time.sleep(delay_seconds)

        # Attempt delivery
        success, error_message, status_code = asyncio.run(
            webhook_service.deliver_webhook(
                webhook_id=webhook_id,
                company_id=company_id,
                project_id=project_id,
                url=url,
                secret=secret,
                event_type=event_type,
                payload=payload,
                request_id=request_id,
                attempt=receive_count,
            )
        )

        # Handle result
        asyncio.run(
            webhook_service.handle_delivery_result(
                webhook_id=webhook_id,
                company_id=company_id,
                project_id=project_id,
                success=success,
                error_message=error_message,
                status_code=status_code,
                request_id=request_id,
                event_type=event_type,
                payload=payload,
            )
        )

        if success:
            logger.info(
                "Webhook delivered successfully",
                extra={
                    "webhook_id": webhook_id,
                    "request_id": request_id,
                    "attempt": receive_count,
                },
            )
            return {"statusCode": 200, "webhook_id": webhook_id}

        else:
            # Check if we should retry
            max_retries = 3
            if receive_count >= max_retries:
                logger.error(
                    "Max retries exceeded, moving to DLQ",
                    extra={
                        "webhook_id": webhook_id,
                        "request_id": request_id,
                        "attempts": receive_count,
                        "error": error_message,
                    },
                )
                # Let SQS move to DLQ automatically
                raise Exception(f"Max retries exceeded: {error_message}")

            else:
                logger.warning(
                    "Delivery failed, will retry",
                    extra={
                        "webhook_id": webhook_id,
                        "request_id": request_id,
                        "attempt": receive_count,
                        "next_retry": calculate_backoff_delay(receive_count + 1),
                    },
                )
                # Raise exception to trigger SQS retry
                raise Exception(f"Delivery failed (attempt {receive_count}): {error_message}")

    except json.JSONDecodeError as e:
        logger.error(f"Invalid message format: {e}", exc_info=True)
        # Invalid message, don't retry (moves to DLQ)
        raise

    except Exception as e:
        logger.error(f"Webhook processing error: {e}", exc_info=True)
        raise


def calculate_backoff_delay(attempt: int) -> int:
    """
    Calculate exponential backoff delay.

    Delays:
    - Attempt 1: 0s (immediate)
    - Attempt 2: 5s
    - Attempt 3: 15s
    - Attempt 4: 45s

    Args:
        attempt: Attempt number (1-based)

    Returns:
        Delay in seconds
    """
    delay_map = {
        1: 0,    # Immediate
        2: 5,    # 5 seconds
        3: 15,   # 15 seconds
        4: 45,   # 45 seconds
    }
    return delay_map.get(attempt, 45)  # Default to 45s for attempts > 4


# ============================================================================
# Lambda Handler
# ============================================================================


@tracer.capture_lambda_handler
@batch_processor(record_handler=record_handler, processor=processor)
def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """
    AWS Lambda handler for webhook delivery.

    Processes SQS messages in batches using AWS Lambda Powertools.
    Automatic partial batch failure handling.

    Args:
        event: Lambda event (SQS batch)
        context: Lambda context

    Returns:
        Batch processing result with failures
    """
    logger.info(
        "Webhook worker invoked",
        extra={
            "records_count": len(event.get("Records", [])),
            "request_id": context.request_id,
        },
    )

    # Batch processor handles individual records and returns failures
    # SQS will retry failed messages automatically
    return processor.response()


# ============================================================================
# Testing / Local Execution
# ============================================================================


if __name__ == "__main__":
    """
    Test webhook worker locally with sample SQS event.
    """
    # Sample SQS event for testing
    test_event = {
        "Records": [
            {
                "messageId": "test-msg-1",
                "receiptHandle": "test-receipt-1",
                "body": json.dumps({
                    "webhook_id": "webhook_test123",
                    "company_id": "comp_test123",
                    "project_id": "proj_test123",
                    "url": "https://httpbin.org/post",
                    "secret": "a" * 64,  # 64-char hex
                    "event_type": "approved",
                    "payload": {
                        "request_id": "req_test123",
                        "status": "approved",
                        "approved_by": "user@example.com",
                        "approved_at": "2025-01-11T12:00:00Z",
                    },
                    "request_id": "req_test123",
                    "queued_at": "2025-01-11T12:00:00Z",
                }),
                "attributes": {
                    "ApproximateReceiveCount": "1",
                    "SentTimestamp": "1234567890",
                },
                "messageAttributes": {},
                "md5OfBody": "",
                "eventSource": "aws:sqs",
                "eventSourceARN": "arn:aws:sqs:us-east-1:123456789012:test-queue",
                "awsRegion": "us-east-1",
            }
        ]
    }

    # Mock context
    class MockContext:
        request_id = "test-request-123"
        function_name = "webhook-worker-test"

    result = handler(test_event, MockContext())
    print(f"Result: {json.dumps(result, indent=2)}")
