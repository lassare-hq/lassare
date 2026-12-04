"""
Webhook Service

Business logic for webhook delivery, circuit breaker, and DLQ management.

Key Features:
- Webhook secret generation
- Circuit breaker with DLQ integration
- Delivery logging with DLQ links
- At-least-once delivery guarantee
- Payload size validation

Architecture:
- Webhooks are queued to SQS (lassare-webhook-delivery-{env}.fifo)
- Lambda worker polls SQS and delivers webhooks
- Circuit breaker opens after 3 consecutive failures
- Failed events move to DLQ (webhook-dlq-{env})
"""

import hashlib
import hmac
import json
import logging
import secrets
from datetime import UTC, datetime
from typing import Any

import boto3
import httpx
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.webhook import Webhook
from portal.backend.src.repositories.webhook_repository import WebhookRepository

logger = logging.getLogger(__name__)
settings = get_portal_settings()

# Initialize AWS clients
sqs = boto3.client("sqs", region_name=settings.aws_region)
dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)


class WebhookService:
    """
    Webhook delivery and management service.

    Handles webhook delivery, circuit breaker logic, DLQ management,
    and delivery logging.
    """

    def __init__(self):
        self.webhook_repo = WebhookRepository()
        self.delivery_queue_url = settings.webhook_delivery_queue_url
        self.dlq_url = settings.webhook_dlq_url
        self.table = dynamodb.Table(settings.dynamodb_table_name)

    # ========================================================================
    # Webhook Secret Generation
    # ========================================================================

    @staticmethod
    def generate_webhook_secret() -> str:
        """
        Generate cryptographically secure webhook secret (legacy).

        Uses secrets.token_hex for CSPRNG.

        Returns:
            64-character hexadecimal string (32 bytes)
        """
        return secrets.token_hex(32)  # 32 bytes = 64 hex characters

    @staticmethod
    def generate_callback_secret() -> str:
        """
        Generate cryptographically secure callback secret.

        Format: whsec_{base64_encoded_32_bytes}

        Returns:
            Callback secret with whsec_ prefix (e.g., whsec_abc123...)
        """
        import base64
        random_bytes = secrets.token_bytes(32)  # 32 bytes
        encoded = base64.b64encode(random_bytes).decode('utf-8').rstrip('=')
        return f"whsec_{encoded}"

    @staticmethod
    def compute_signature(secret: str, timestamp: int, body: str) -> str:
        """
        Compute HMAC-SHA256 signature for webhook payload.

        Format: HMAC-SHA256(secret, "{timestamp}.{body}")

        Args:
            secret: Webhook secret (64-char hex)
            timestamp: Unix timestamp in seconds
            body: JSON-serialized request body

        Returns:
            Hexadecimal signature string
        """
        message = f"{timestamp}.{body}"
        signature = hmac.new(
            secret.encode("utf-8"),
            message.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return signature

    # ========================================================================
    # At-Least-Once Delivery Guarantee
    # ========================================================================

    async def queue_webhook_delivery(
        self,
        webhook: Webhook,
        event_type: str,
        payload: dict[str, Any],
        request_id: str,
    ) -> bool:
        """
        Queue webhook for asynchronous delivery.

        Uses SQS FIFO queue for at-least-once delivery guarantee.
        Message deduplication prevents duplicates within 5-minute window.

        Args:
            webhook: Webhook configuration
            event_type: Event type (approved, rejected, expired)
            payload: Event payload to deliver
            request_id: Approval request ID

        Returns:
            True if queued successfully, False otherwise

        Raises:
            ValueError: If payload exceeds 1MB
        """
        try:
            # Payload size validation (1MB max)
            payload_json = json.dumps(payload)
            payload_size_bytes = len(payload_json.encode("utf-8"))
            max_size_bytes = 1024 * 1024  # 1MB

            if payload_size_bytes > max_size_bytes:
                logger.error(
                    f"Payload exceeds 1MB limit: {payload_size_bytes} bytes",
                    extra={
                        "webhook_id": webhook.webhook_id,
                        "payload_size": payload_size_bytes,
                        "max_size": max_size_bytes,
                    },
                )
                raise ValueError(
                    f"Payload size {payload_size_bytes} bytes exceeds 1MB limit"
                )

            # Check circuit breaker status
            if webhook.circuit_breaker_open:
                logger.warning(
                    f"Circuit breaker open for webhook {webhook.webhook_id}, moving to DLQ",
                    extra={
                        "webhook_id": webhook.webhook_id,
                        "event_type": event_type,
                        "request_id": request_id,
                    },
                )
                # Move directly to DLQ
                await self._send_to_dlq(webhook, event_type, payload, request_id, "Circuit breaker open")
                return False

            # Queue message to SQS FIFO
            message_body = {
                "webhook_id": webhook.webhook_id,
                "company_id": webhook.company_id,
                "project_id": webhook.project_id,
                "url": webhook.url,
                "secret": webhook.secret,
                "event_type": event_type,
                "payload": payload,
                "request_id": request_id,
                "queued_at": datetime.now(UTC).isoformat(),
            }

            # Send to SQS FIFO with deduplication
            response = sqs.send_message(
                QueueUrl=self.delivery_queue_url,
                MessageBody=json.dumps(message_body),
                MessageGroupId=webhook.webhook_id,  # FIFO ordering per webhook
                MessageDeduplicationId=f"{request_id}:{webhook.webhook_id}:{event_type}",
            )

            logger.info(
                f"Queued webhook delivery: {webhook.webhook_id}",
                extra={
                    "webhook_id": webhook.webhook_id,
                    "event_type": event_type,
                    "request_id": request_id,
                    "message_id": response.get("MessageId"),
                },
            )

            return True

        except ValueError:
            raise
        except Exception as e:
            logger.error(
                f"Failed to queue webhook delivery: {e}",
                extra={"webhook_id": webhook.webhook_id},
                exc_info=True,
            )
            return False

    # ========================================================================
    # Webhook Delivery with Exponential Backoff
    # ========================================================================

    async def deliver_webhook(
        self,
        webhook_id: str,
        company_id: str,
        project_id: str,
        url: str,
        secret: str,
        event_type: str,
        payload: dict[str, Any],
        request_id: str,
        attempt: int = 1,
    ) -> tuple[bool, str, int | None]:
        """
        Deliver webhook payload to customer endpoint with HMAC signature.

        Implements exponential backoff retry (5s, 15s, 45s).

        Args:
            webhook_id: Webhook ID
            company_id: Company ID
            project_id: Project ID
            url: Webhook URL
            secret: Webhook secret
            event_type: Event type
            payload: Event payload
            request_id: Request ID
            attempt: Attempt number (1-3)

        Returns:
            Tuple of (success: bool, error_message: str, status_code: int | None)
        """
        try:
            # Prepare payload
            timestamp = int(datetime.now(UTC).timestamp())
            body = json.dumps(payload)

            # Compute HMAC signature
            signature = self.compute_signature(secret, timestamp, body)

            # Build headers
            headers = {
                "Content-Type": "application/json",
                "X-Lassare-Signature": f"t={timestamp},v1={signature}",
                "X-Lassare-Event": event_type,
                "X-Lassare-Request-ID": request_id,
                "User-Agent": "Lassare-Webhooks/1.0",
            }

            # Send HTTP POST with timeout (5s)
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.post(url, content=body, headers=headers)

            # Check response status
            if 200 <= response.status_code < 300:
                logger.info(
                    f"Webhook delivered successfully: {webhook_id}",
                    extra={
                        "webhook_id": webhook_id,
                        "status_code": response.status_code,
                        "attempt": attempt,
                        "request_id": request_id,
                    },
                )
                return True, "", response.status_code

            else:
                # Clean up error message - strip HTML and provide user-friendly text
                response_text = response.text[:200].strip()

                # Common HTTP error messages
                http_errors = {
                    400: "Bad Request - Webhook endpoint rejected the request",
                    401: "Unauthorized - Check webhook authentication configuration",
                    403: "Forbidden - Webhook endpoint denied access",
                    404: "Not Found - Webhook URL does not exist",
                    405: "Method Not Allowed - Webhook endpoint does not accept POST requests",
                    408: "Request Timeout",
                    429: "Too Many Requests - Rate limit exceeded",
                    500: "Internal Server Error - Webhook endpoint encountered an error",
                    502: "Bad Gateway",
                    503: "Service Unavailable - Webhook endpoint is temporarily down",
                    504: "Gateway Timeout",
                }

                # Use friendly message if available, otherwise show cleaned response
                if response.status_code in http_errors:
                    error_msg = f"HTTP {response.status_code}: {http_errors[response.status_code]}"
                else:
                    # Strip HTML tags from response
                    import re
                    clean_text = re.sub(r'<[^>]+>', '', response_text)
                    clean_text = clean_text.strip()
                    if clean_text and len(clean_text) > 10:
                        error_msg = f"HTTP {response.status_code}: {clean_text[:100]}"
                    else:
                        error_msg = f"HTTP {response.status_code}: Webhook endpoint returned an error"

                logger.warning(
                    f"Webhook delivery failed: {webhook_id}",
                    extra={
                        "webhook_id": webhook_id,
                        "status_code": response.status_code,
                        "attempt": attempt,
                        "error": error_msg,
                    },
                )
                return False, error_msg, response.status_code

        except httpx.TimeoutException as e:
            error_msg = f"Timeout after 5 seconds: {str(e)}"
            logger.warning(
                f"Webhook delivery timeout: {webhook_id}",
                extra={"webhook_id": webhook_id, "attempt": attempt},
            )
            return False, error_msg, None

        except Exception as e:
            error_msg = f"Unexpected error: {str(e)}"
            logger.error(
                f"Webhook delivery error: {webhook_id}",
                extra={"webhook_id": webhook_id, "attempt": attempt},
                exc_info=True,
            )
            return False, error_msg, None

    # ========================================================================
    # Circuit Breaker Logic with DLQ Integration
    # ========================================================================

    async def handle_delivery_result(
        self,
        webhook_id: str,
        company_id: str,
        project_id: str,
        success: bool,
        error_message: str,
        status_code: int | None,
        request_id: str,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        """
        Handle webhook delivery result and update circuit breaker state.

        Opens circuit breaker after 3 consecutive failures.
        Moves events to DLQ when circuit breaker opens.

        Args:
            webhook_id: Webhook ID
            company_id: Company ID
            project_id: Project ID
            success: Whether delivery succeeded
            error_message: Error message if failed
            status_code: HTTP status code if available
            request_id: Request ID
            event_type: Event type
            payload: Event payload
        """
        try:
            if success:
                # Record success (resets failure_count)
                self.webhook_repo.record_success(company_id, webhook_id)

                # Log successful delivery
                await self._log_delivery(
                    webhook_id=webhook_id,
                    company_id=company_id,
                    request_id=request_id,
                    event_type=event_type,
                    status="success",
                    status_code=status_code,
                    error_message=None,
                    dlq_message_id=None,
                )

            else:
                # Increment failure count and check circuit breaker
                new_count, circuit_opened = self.webhook_repo.increment_failure_count(
                    company_id, webhook_id
                )

                # Log failed delivery
                dlq_message_id = None
                if circuit_opened:
                    # Move event to DLQ
                    dlq_message_id = await self._send_to_dlq(
                        webhook_id=webhook_id,
                        company_id=company_id,
                        project_id=project_id,
                        event_type=event_type,
                        payload=payload,
                        request_id=request_id,
                        failure_reason=error_message,
                    )

                await self._log_delivery(
                    webhook_id=webhook_id,
                    company_id=company_id,
                    request_id=request_id,
                    event_type=event_type,
                    status="failed",
                    status_code=status_code,
                    error_message=error_message,
                    dlq_message_id=dlq_message_id,
                    project_id=project_id,
                )

                # Send email notification if circuit breaker opened
                if circuit_opened:
                    await self._notify_circuit_breaker_opened(
                        webhook_id=webhook_id,
                        company_id=company_id,
                        project_id=project_id,
                        failure_count=new_count,
                        last_error=error_message or "Unknown error",
                    )

        except Exception as e:
            logger.error(
                f"Failed to handle delivery result: {e}",
                extra={"webhook_id": webhook_id},
                exc_info=True,
            )

    def _render_payload_template(
        self,
        template: str,
        test_id: str,
        webhook_id: str,
        company_id: str,
        project_id: str,
        project_name: str = "Test Project",
        environment: str = "staging",
    ) -> dict[str, Any]:
        """
        Render payload template with real project data for accurate test preview.

        Supported variables (same as Gateway's WebhookConnector):
        - {{request_id}}: Test request ID
        - {{company_id}}: Company ID
        - {{project_id}}: Real project ID
        - {{project_name}}: Real project name
        - {{environment}}: Real project environment
        - {{title}}: Sample title
        - {{description}}: Sample description
        - {{urgency}}: Sample urgency (standard)
        - {{agent_id}}: Sample agent ID
        - {{requester}}: Sample requester
        - {{created_at}}: Current timestamp
        - {{expires_at}}: Expiration timestamp (2 hours from now)
        - {{webhook_id}}: Webhook ID
        - {{metadata.*}}: Sample metadata fields

        Args:
            template: JSON template string with {{variable}} placeholders
            test_id: Test ID for this delivery
            webhook_id: Webhook ID
            company_id: Company ID
            project_id: Project ID
            project_name: Real project name (fetched from DB)
            environment: Real project environment (fetched from DB)

        Returns:
            Parsed JSON object with variables replaced

        Raises:
            ValueError: If template is invalid JSON after rendering
        """
        import json
        import re
        from datetime import timedelta

        now = datetime.now(UTC)
        expires_at = now + timedelta(hours=2)

        # Test data using REAL project info where available
        # Must match Gateway's WebhookConnector._render_template variables
        variables = {
            "request_id": test_id,
            "company_id": company_id,
            "project_id": project_id,
            "project_name": project_name,  # Real project name
            "title": "Test Approval Request",
            "description": "This is a test webhook delivery to verify your integration.",
            "urgency": "standard",
            "agent_id": "test-agent",
            "requester": "test-agent",  # Agent ID or company ID as requester
            "environment": environment,  # Real project environment
            "created_at": now.isoformat(),
            "expires_at": expires_at.isoformat(),
            "webhook_id": webhook_id,
            "status": "pending",
            "event": "request.created",
            "timestamp": now.isoformat(),
            # Sample metadata
            "metadata.environment": "test",
            "metadata.source": "portal-test",
        }

        # Replace {{variable}} placeholders
        rendered = template
        for key, value in variables.items():
            placeholder = f"{{{{{key}}}}}"
            rendered = rendered.replace(placeholder, str(value))

        # Handle any remaining unreplaced variables (gracefully replace with empty string)
        rendered = re.sub(r'\{\{[^}]+\}\}', '', rendered)

        # Parse JSON
        try:
            return json.loads(rendered)
        except json.JSONDecodeError as e:
            logger.error(
                f"Invalid JSON after template rendering: {e}",
                extra={"template": template, "rendered": rendered},
            )
            raise ValueError(f"Invalid payload template JSON: {e}")

    async def _send_to_dlq(
        self,
        webhook_id: str,
        company_id: str,
        project_id: str,
        event_type: str,
        payload: dict[str, Any],
        request_id: str,
        failure_reason: str,
    ) -> str | None:
        """
        Send failed webhook event to Dead Letter Queue.

, events are stored in DLQ for manual review and retry.

        Args:
            webhook_id: Webhook ID
            company_id: Company ID
            project_id: Project ID
            event_type: Event type
            payload: Event payload
            request_id: Request ID
            failure_reason: Why delivery failed

        Returns:
            DLQ message ID if successful, None otherwise
        """
        try:
            dlq_message = {
                "webhook_id": webhook_id,
                "company_id": company_id,
                "project_id": project_id,
                "event_type": event_type,
                "payload": payload,
                "request_id": request_id,
                "original_timestamp": datetime.now(UTC).isoformat(),
                "failure_reason": failure_reason,
                "moved_to_dlq_at": datetime.now(UTC).isoformat(),
            }

            response = sqs.send_message(
                QueueUrl=self.dlq_url,
                MessageBody=json.dumps(dlq_message),
            )

            message_id = response.get("MessageId")

            logger.info(
                f"Moved event to DLQ: {webhook_id}",
                extra={
                    "webhook_id": webhook_id,
                    "request_id": request_id,
                    "dlq_message_id": message_id,
                },
            )

            return message_id

        except Exception as e:
            logger.error(
                f"Failed to send to DLQ: {e}",
                extra={"webhook_id": webhook_id},
                exc_info=True,
            )
            return None

    # ========================================================================
    # Test Webhook Delivery (with stats tracking)
    # ========================================================================

    async def test_webhook_delivery(
        self,
        webhook_id: str,
        company_id: str,
        project_id: str,
        url: str,
        secret: str,
        payload_template: str | None = None,
    ) -> tuple[bool, str, int | None, int]:
        """
        Send test webhook and update delivery stats (like real deliveries).

        This allows testing the full circuit breaker flow from the Portal UI.
        Test deliveries are marked with source="test" in logs to distinguish
        them from real Gateway events.

        If payload_template is provided, renders the template with REAL project data.
        This shows customers exactly what the webhook payload will look like.

        Args:
            webhook_id: Webhook ID
            company_id: Company ID
            project_id: Project ID
            url: Webhook URL
            secret: Webhook secret
            payload_template: Optional JSON template with {{variable}} placeholders

        Returns:
            Tuple of (success, message, status_code, response_time_ms)
        """
        import time

        from portal.backend.src.repositories.project_repository import ProjectRepository

        # Create test payload
        test_id = f"test_{secrets.token_urlsafe(8)}"
        event_type = "webhook.test"

        # Fetch real project data for accurate test payload
        project_name = "Unknown Project"
        environment = "staging"
        try:
            project_repo = ProjectRepository()
            project = project_repo.get_by_id(project_id)
            if project:
                project_name = project.project_name or project_id
                environment = project.environment_id or "staging"
        except Exception as e:
            logger.warning(f"Failed to fetch project for test payload: {e}")

        # Build payload - use template if provided, otherwise use default
        if payload_template:
            payload = self._render_payload_template(
                template=payload_template,
                test_id=test_id,
                webhook_id=webhook_id,
                company_id=company_id,
                project_id=project_id,
                project_name=project_name,
                environment=environment,
            )
            # Add test event marker
            payload["_test"] = True
            payload["_test_id"] = test_id
        else:
            # Default test payload
            payload = {
                "event": event_type,
                "timestamp": datetime.now(UTC).isoformat(),
                "data": {
                    "message": "This is a test event from Lassare Portal",
                    "test_id": test_id,
                    "webhook_id": webhook_id,
                    "project_id": project_id,
                },
            }

        # Deliver webhook
        start_time = time.time()
        success, error_message, status_code = await self.deliver_webhook(
            webhook_id=webhook_id,
            company_id=company_id,
            project_id=project_id,
            url=url,
            secret=secret,
            event_type=event_type,
            payload=payload,
            request_id=test_id,
            attempt=1,
        )
        response_time_ms = int((time.time() - start_time) * 1000)

        # Test deliveries: Log only, don't affect stats or circuit breaker
        # To test circuit breaker, use the "Open Circuit Breaker" button
        if success:
            await self._log_delivery(
                webhook_id=webhook_id,
                company_id=company_id,
                request_id=test_id,
                event_type=event_type,
                status="success",
                status_code=status_code,
                error_message=None,
                dlq_message_id=None,
                source="test",
                response_time_ms=response_time_ms,
            )
            return True, f"Test successful (HTTP {status_code})", status_code, response_time_ms
        else:
            # Log failed delivery (but don't affect circuit breaker or stats)
            await self._log_delivery(
                webhook_id=webhook_id,
                company_id=company_id,
                request_id=test_id,
                event_type=event_type,
                status="failed",
                status_code=status_code,
                error_message=error_message,
                dlq_message_id=None,
                source="test",
                response_time_ms=response_time_ms,
            )

            return False, error_message or "Test failed", status_code, response_time_ms

    # ========================================================================
    # Delivery Logging with DLQ Link
    # ========================================================================

    async def _log_delivery(
        self,
        webhook_id: str,
        company_id: str,
        request_id: str,
        event_type: str,
        status: str,
        status_code: int | None,
        error_message: str | None,
        dlq_message_id: str | None,
        source: str = "gateway",
        response_time_ms: int | None = None,
    ) -> None:
        """
        Log webhook delivery attempt to Gateway's DynamoDB table.

        Writes to lassare-main-{env} using the same schema as Gateway webhook
        deliveries (PK=WEBHOOK#{id}, SK=DELIVERY#{id}) so test logs appear
        alongside real delivery logs.

        Logs are retained for 30 days.

        Args:
            webhook_id: Webhook ID
            company_id: Company ID
            request_id: Request ID
            event_type: Event type
            status: "success" or "failed"
            status_code: HTTP status code
            error_message: Error message if failed
            dlq_message_id: DLQ message ID if moved to DLQ
            source: "gateway" for real events, "test" for manual tests
            response_time_ms: Response time in milliseconds
        """
        import os

        try:
            delivery_id = f"dlv_{secrets.token_urlsafe(16)}"
            now = datetime.now(UTC).isoformat()

            # Get Gateway's DynamoDB table (same table as real webhook deliveries)
            env = os.environ.get("ENVIRONMENT", "dev")
            gateway_table_name = f"lassare-main-{env}"
            gateway_table = dynamodb.Table(gateway_table_name)

            # Create delivery log item using Gateway's schema
            # Matches src/models/delivery_record.py DeliveryRecord.to_dynamodb_item()
            log_item = {
                "PK": f"WEBHOOK#{webhook_id}",
                "SK": f"DELIVERY#{delivery_id}",
                "GSI1PK": f"REQUEST#{request_id}",
                "GSI1SK": f"DELIVERY#{now}",
                # GSI4 is used by get_delivery_logs to query by webhook_id
                "GSI4PK": f"DELIVERY#webhook#{webhook_id}",
                "GSI4SK": now,
                "EntityType": "WEBHOOK_DELIVERY",
                "entity_type": "DeliveryRecord",
                "delivery_id": delivery_id,
                "webhook_id": webhook_id,
                "channel": "webhook",
                "recipient": webhook_id,
                "request_id": request_id,
                "event_type": event_type,
                "payload": {"source": source, "test": source == "test"},
                "status": status,
                "timestamp": now,
                "attempt": 1,
                "created_at": now,
                "source": source,  # "test" for Portal tests, "live" for real deliveries
            }

            # Add optional fields
            if status_code:
                log_item["status_code"] = status_code
            if error_message:
                log_item["error_message"] = error_message
            if status == "success":
                log_item["delivered_at"] = now
            if response_time_ms is not None:
                log_item["latency_ms"] = response_time_ms

            # Write to Gateway's DynamoDB table
            gateway_table.put_item(Item=log_item)

            logger.debug(
                f"Logged delivery to Gateway table: {webhook_id}",
                extra={"webhook_id": webhook_id, "delivery_id": delivery_id, "status": status, "table": gateway_table_name},
            )

        except Exception as e:
            logger.error(
                f"Failed to log delivery: {e}",
                extra={"webhook_id": webhook_id},
                exc_info=True,
            )

    async def _notify_circuit_breaker_opened(
        self,
        webhook_id: str,
        company_id: str,
        project_id: str,
        failure_count: int,
        last_error: str = "Unknown error",
    ) -> None:
        """
        Send email notification when circuit breaker opens.

, notify customer that webhook delivery has stopped.
        Notification is sent to all users with production access who have
        webhook_failures enabled in their notification preferences.

        Args:
            webhook_id: Webhook ID
            company_id: Company ID
            project_id: Project ID
            failure_count: Number of consecutive failures
            last_error: Last error message
        """
        from datetime import UTC, datetime

        # Log the circuit breaker event
        logger.warning(
            f"Circuit breaker opened for webhook {webhook_id} after {failure_count} failures",
            extra={
                "webhook_id": webhook_id,
                "company_id": company_id,
                "project_id": project_id,
                "failure_count": failure_count,
            },
        )

        # Get webhook details for notification
        try:
            webhook = self.webhook_repo.get(company_id, project_id, webhook_id)
            if not webhook:
                logger.warning(f"Webhook {webhook_id} not found for notification")
                return

            webhook_name = webhook.name or webhook_id
            webhook_url = webhook.url or "Unknown URL"

            # Get project name (if available)
            # Note: This is a best-effort lookup - project name might not be available
            project_name = project_id  # Fallback to ID

            # Send notification via AdminNotificationService
            from portal.backend.src.services.admin_notification_service import admin_notification_service

            admin_notification_service.notify_circuit_breaker_opened(
                company_id=company_id,
                webhook_id=webhook_id,
                webhook_name=webhook_name,
                webhook_url=webhook_url,
                project_id=project_id,
                project_name=project_name,
                failure_count=failure_count,
                last_error=last_error,
                opened_at=datetime.now(UTC).isoformat(),
            )
            logger.info(f"Sent circuit breaker notification for webhook {webhook_id}")

        except Exception as e:
            # Don't fail webhook processing if notification fails
            logger.error(
                f"Failed to send circuit breaker notification: {e}",
                extra={"webhook_id": webhook_id},
                exc_info=True,
            )
