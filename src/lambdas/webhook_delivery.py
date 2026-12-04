"""
Webhook Delivery Lambda

- Async webhook delivery worker
- X-Ray tracing integration for Lambda functions

Triggered by:
- DecisionService after request.decided
- TimeoutService after request.expired
- EscalationService after request.escalated

Responsibilities:
- Query webhooks subscribed to event
- Deliver to each webhook with HMAC signature
- Schedule retries on failure via WebhookRetryService
- X-Ray distributed tracing for webhook delivery

Webhooks & Extensions
"""

import json
import logging
from datetime import UTC, datetime
from typing import Any

from src.models.decision_request import DecisionRequest
from src.models.webhook import WebhookEvent
from src.repositories.request_repo import DecisionRequestRepository
from src.repositories.webhook_repo import WebhookRepository
from src.services.webhook_retry_service import WebhookRetryService
from src.services.webhook_service import WebhookService
from src.utils.observability import (
    initialize_xray_tracing,
)

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# Initialize X-Ray tracing
initialize_xray_tracing(service_name="Lassare-WebhookDelivery")


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """
    Lambda handler for webhook delivery.

    Event payload formats:

    1. Direct invocation from service:
    {
        "eventType": "request.decided",
        "requestId": "req_abc123",
        "companyId": "company_001",
        "payload": {
            "decision": "approve",
            "decidedBy": "user@example.com",
            "decidedAt": "2025-10-28T12:00:00Z"
        }
    }

    2. SQS batch (from retry queue):
    {
        "Records": [
            {
                "body": "{\"delivery_id\": \"del_xyz\", \"webhook_id\": \"wh_123\"}"
            }
        ]
    }

    Args:
        event: Lambda event (direct or SQS)
        context: Lambda context

    Returns:
        Status response
    """
    try:
        # Check if this is an SQS batch (retry processing)
        if "Records" in event:
            return handle_sqs_batch(event["Records"])

        # Direct invocation for new webhook delivery
        return handle_webhook_delivery(event)

    except Exception as e:
        logger.error(f"Lambda handler error: {e}", exc_info=True)
        return {"statusCode": 500, "body": json.dumps({"error": str(e)})}


def handle_webhook_delivery(event: dict[str, Any]) -> dict[str, Any]:
    """
    Handle new webhook delivery for an event.

    Workflow:
    1. Parse event details (eventType, requestId, companyId)
    2. Get request from DynamoDB
    3. Query webhooks subscribed to this event for this company
    4. Deliver to each webhook via WebhookService
    5. Schedule retries for failed deliveries

    Args:
        event: Event payload with eventType, requestId, companyId, payload

    Returns:
        Status with delivery counts
    """
    event_type_str = event.get("eventType")
    request_id = event.get("requestId")
    company_id = event.get("companyId")
    payload = event.get("payload", {})

    if not all([event_type_str, request_id, company_id]):
        logger.error(f"Missing required fields in event: {event}")
        return {
            "statusCode": 400,
            "body": json.dumps({"error": "Missing required fields (eventType, requestId, companyId)"}),
        }

    try:
        # Parse event type
        event_type = WebhookEvent(event_type_str)

        # Get request details
        request_repo = DecisionRequestRepository()
        request = request_repo.get(request_id, company_id)

        if not request:
            logger.error(f"Request {request_id} not found")
            return {"statusCode": 404, "body": json.dumps({"error": f"Request {request_id} not found"})}

        # Query webhooks for this company subscribed to this event
        webhook_repo = WebhookRepository()
        webhooks = webhook_repo.list_by_company(company_id)

        # Filter webhooks subscribed to this event
        subscribed_webhooks = [wh for wh in webhooks if event_type in wh.events and wh.active]

        logger.info(
            f"Found {len(subscribed_webhooks)} webhooks subscribed to {event_type_str}",
            extra={
                "event_type": event_type_str,
                "company_id": company_id,
                "request_id": request_id,
                "webhook_count": len(subscribed_webhooks),
            },
        )

        # Deliver to each webhook
        webhook_service = WebhookService()
        retry_service = WebhookRetryService(webhook_service=webhook_service)

        # Inject retry service into webhook service
        webhook_service.retry_service = retry_service

        stats = {"delivered": 0, "failed": 0, "retrying": 0}

        for webhook in subscribed_webhooks:
            try:
                delivery = webhook_service.deliver_event(
                    webhook=webhook,
                    event_type=event_type,
                    request_id=request_id,
                    payload={
                        **payload,
                        "requestId": request_id,
                        "companyId": company_id,
                        "event": event_type_str,
                        "timestamp": datetime.now(UTC).isoformat(),
                    },
                )

                if delivery:
                    from src.models.webhook import WebhookStatus

                    if delivery.status == WebhookStatus.SUCCESS:
                        stats["delivered"] += 1
                    elif delivery.status == WebhookStatus.RETRYING:
                        stats["retrying"] += 1
                    else:
                        stats["failed"] += 1

            except Exception as e:
                logger.error(
                    f"Error delivering to webhook {webhook.webhook_id}: {e}",
                    exc_info=True,
                    extra={"webhook_id": webhook.webhook_id},
                )
                stats["failed"] += 1

        logger.info(
            f"Webhook delivery complete for {event_type_str}",
            extra={"event_type": event_type_str, "request_id": request_id, "stats": stats},
        )

        return {
            "statusCode": 200,
            "body": json.dumps(
                {
                    "message": "Webhook deliveries processed",
                    "eventType": event_type_str,
                    "requestId": request_id,
                    "stats": stats,
                }
            ),
        }

    except Exception as e:
        logger.error(f"Error processing webhook delivery: {e}", exc_info=True)
        return {"statusCode": 500, "body": json.dumps({"error": str(e)})}


def handle_sqs_batch(records: list[dict[str, Any]]) -> dict[str, Any]:
    """
    Handle SQS batch of retry messages.

    Each message contains: {"delivery_id": "...", "webhook_id": "..."}

    Args:
        records: SQS records

    Returns:
        Status with retry counts
    """
    retry_service = WebhookRetryService()

    stats = {"processed": 0, "succeeded": 0, "failed": 0}

    for record in records:
        try:
            # Parse message body
            body = json.loads(record["body"])
            delivery_id = body.get("delivery_id")
            webhook_id = body.get("webhook_id")

            if not delivery_id or not webhook_id:
                logger.warning(f"Invalid retry message: {body}")
                continue

            logger.info(
                f"Processing retry for delivery {delivery_id}",
                extra={"delivery_id": delivery_id, "webhook_id": webhook_id},
            )

            # Process retry
            success = retry_service.process_retry(delivery_id, webhook_id)

            stats["processed"] += 1
            if success:
                stats["succeeded"] += 1
            else:
                stats["failed"] += 1

        except Exception as e:
            logger.error(f"Error processing retry message: {e}", exc_info=True)
            stats["failed"] += 1

    logger.info("SQS batch processing complete", extra={"stats": stats})

    return {"statusCode": 200, "body": json.dumps({"message": "Retry batch processed", "stats": stats})}


class WebhookDeliveryHandler:
    """
    Handler class for webhook delivery (alternative to lambda_handler).

    Useful for testing and local invocation.
    """

    def __init__(self, webhook_service: WebhookService, retry_service: WebhookRetryService):
        self.webhook_service = webhook_service
        self.retry_service = retry_service

    def deliver_to_subscribed_webhooks(
        self, event_type: WebhookEvent, request: DecisionRequest, payload: dict[str, Any]
    ) -> dict[str, int]:
        """
        Deliver event to all subscribed webhooks.

        Args:
            event_type: Event type
            request: DecisionRequest
            payload: Event payload

        Returns:
            Stats dict with delivery counts
        """
        # Query webhooks
        webhook_repo = WebhookRepository()
        webhooks = webhook_repo.list_by_company(request.company_id)

        # Filter subscribed
        subscribed = [wh for wh in webhooks if event_type in wh.events and wh.active]

        stats = {"delivered": 0, "failed": 0, "retrying": 0}

        for webhook in subscribed:
            delivery = self.webhook_service.deliver_event(
                webhook=webhook, event_type=event_type, request_id=request.request_id, payload=payload
            )

            if delivery:
                from src.models.webhook import WebhookStatus

                if delivery.status == WebhookStatus.SUCCESS:
                    stats["delivered"] += 1
                elif delivery.status == WebhookStatus.RETRYING:
                    stats["retrying"] += 1
                else:
                    stats["failed"] += 1

        return stats
