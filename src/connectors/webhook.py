"""
Webhook Notification Connector

- Create WebhookConnector for webhook notification channel
- Circuit breaker updates from Gateway
- Retry logic with exponential backoff
- Log verbosity control per company (ops-controlled via Admin backend)

Responsibilities:
- Deliver notifications to webhook URLs with HMAC-SHA256 signatures
- Handle HTTP POST delivery with 30-second timeout
- Update circuit breaker state in Portal table on success/failure
- Return NotificationResult with delivery status

Signature Format:
    X-Lassare-Signature: t={timestamp},v1={hmac_hex}

    signed_payload = f"{timestamp}.{json_body}"
    hmac = HMAC-SHA256(secret, signed_payload)
"""

import hashlib
import hmac as hmac_module
import json
import logging
import os
import time
from datetime import UTC
from typing import Any

import boto3
import httpx

from src.connectors.base import (
    INotificationConnector,
    NotificationContent,
    NotificationResult,
    NotificationTarget,
)
from src.models.delivery_record import create_delivery_record
from src.repositories.delivery_repo import get_delivery_repo
from src.utils.log_verbosity import get_log_verbosity, should_log

logger = logging.getLogger(__name__)

# Constants
WEBHOOK_TIMEOUT_SECONDS = 30
CIRCUIT_BREAKER_THRESHOLD = 5  # Open circuit after 5 consecutive failures (matches CircuitBreakerService)

# Retry configuration with exponential backoff
# Retry delays in seconds: immediate (0), 5s, 15s, 45s
RETRY_DELAYS = [0, 5, 15, 45]
MAX_RETRY_ATTEMPTS = len(RETRY_DELAYS)  # 4 attempts total


class WebhookConnector(INotificationConnector):
    """
    Webhook notification connector.

    Implements INotificationConnector interface to deliver notifications
    via HTTP POST to webhook URLs with HMAC-SHA256 signatures.
    """

    def __init__(
        self,
        webhook_url: str,
        webhook_secret: str,
        webhook_id: str,
        company_id: str,
        project_id: str,
        portal_table_name: str | None = None,
        source: str = "live",
        # Phase 42b - Flexible authentication
        outbound_auth_type: str = "hmac",
        outbound_auth_value: str | None = None,
        outbound_auth_header: str = "Authorization",
        # Payload template for custom formatting
        payload_template: str | None = None,
    ):
        """
        Initialize webhook connector.

        Args:
            webhook_url: Target URL for webhook delivery
            webhook_secret: HMAC-SHA256 secret (64-char hex)
            webhook_id: Webhook ID for logging and circuit breaker updates
            company_id: Company ID for Portal table writes
            project_id: Project ID for Portal table writes
            portal_table_name: Portal DynamoDB table name (default from env)
            source: Delivery source ("test" or "live") for stats tracking
            outbound_auth_type: Authentication type (none, api_key, bearer_token, hmac)
            outbound_auth_value: API key or bearer token value (if auth_type != hmac)
            outbound_auth_header: Header name for API key/token (default: Authorization)
        """
        self.webhook_url = webhook_url
        self.webhook_secret = webhook_secret
        self.webhook_id = webhook_id
        self.company_id = company_id
        self.project_id = project_id
        self.source = source
        self.portal_table_name = portal_table_name or os.environ.get(
            "PORTAL_TABLE_NAME", f"lassare-portal-{os.environ.get('ENVIRONMENT', 'dev')}"
        )

        # Outbound authentication configuration
        self.outbound_auth_type = outbound_auth_type
        self.outbound_auth_value = outbound_auth_value
        self.outbound_auth_header = outbound_auth_header

        # Payload template configuration
        self.payload_template = payload_template

        # DynamoDB client for circuit breaker updates
        self._dynamodb = None

    @property
    def dynamodb(self):
        """Lazy-load DynamoDB resource."""
        if self._dynamodb is None:
            self._dynamodb = boto3.resource("dynamodb")
        return self._dynamodb

    @property
    def channel_name(self) -> str:
        """Get connector channel name."""
        return "webhook"

    async def send_notification(
        self, content: NotificationContent, targets: list[NotificationTarget]
    ) -> list[NotificationResult]:
        """
        Send notification to webhook URL with retry logic.

        For webhooks, targets is typically a single target representing the webhook endpoint.
        The webhook receives a JSON payload with the notification content.

        Retry with exponential backoff (0s, 5s, 15s, 45s).
        After 4 attempts or if circuit breaker opens, marks as failed.

        Args:
            content: Notification content
            targets: List of targets (usually single webhook target)

        Returns:
            List of NotificationResult (one per target)
        """
        import asyncio

        results = []

        for _target in targets:
            total_start_time = time.time()
            last_error = None
            last_status_code = None  # Track HTTP status code for error records
            attempt_count = 0
            payload = None  # Initialize here so it's defined even if circuit breaker blocks delivery

            # Build webhook payload ONCE before retry loop (so it's available for error records)
            try:
                payload = self._build_payload(content)
            except Exception as e:
                logger.error(f"Failed to build webhook payload: {e}", extra={"webhook_id": self.webhook_id})
                results.append(NotificationResult(
                    success=False,
                    error=f"Failed to build payload: {e}",
                    latency_ms=0,
                ))
                continue  # Skip to next target

            # Retry loop with exponential backoff
            for attempt, delay in enumerate(RETRY_DELAYS):
                attempt_count = attempt + 1

                # Wait before retry (skip delay on first attempt)
                if delay > 0:
                    logger.info(
                        f"Retry attempt {attempt_count}/{MAX_RETRY_ATTEMPTS} for webhook {self.webhook_id}, waiting {delay}s",
                        extra={
                            "webhook_id": self.webhook_id,
                            "attempt": attempt_count,
                            "delay_seconds": delay,
                        },
                    )
                    await asyncio.sleep(delay)

                # Check circuit breaker before each attempt
                if await self._is_circuit_breaker_open():
                    logger.warning(
                        f"Circuit breaker open for webhook {self.webhook_id}, stopping retries",
                        extra={
                            "webhook_id": self.webhook_id,
                            "attempt": attempt_count,
                        },
                    )
                    # Set error so we produce a failure result
                    if last_error is None:
                        last_error = "Circuit breaker open - webhook disabled"
                    break

                attempt_start_time = time.time()

                try:

                    # Build headers with flexible authentication
                    headers = self._build_headers(payload, attempt_count)

                    # Structured logging for outbound webhook request
                    # Check verbosity before logging (ops-controlled)
                    verbosity = get_log_verbosity(content.company_id)

                    # Mask URL to avoid logging sensitive endpoints
                    masked_url = self.webhook_url.split('?')[0] if '?' in self.webhook_url else self.webhook_url
                    if should_log("summary", verbosity):
                        logger.info(json.dumps({
                            "log_type": "outbound_request",
                            "channel": "webhook",
                            "request_id": content.request_id,
                            "company_id": content.company_id,
                            "webhook_id": self.webhook_id,
                            "webhook_url_masked": masked_url[:50] + "..." if len(masked_url) > 50 else masked_url,
                            "event_type": payload.get("event"),
                            "auth_type": self.outbound_auth_type,
                            "attempt": attempt_count,
                            "timeout_seconds": WEBHOOK_TIMEOUT_SECONDS,
                        }))

                    async with httpx.AsyncClient(timeout=WEBHOOK_TIMEOUT_SECONDS) as client:
                        response = await client.post(
                            self.webhook_url,
                            json=payload,
                            headers=headers,
                        )

                    latency_ms = (time.time() - attempt_start_time) * 1000

                    # Check response
                    if 200 <= response.status_code < 300:
                        # Success - update circuit breaker
                        await self._update_circuit_breaker_success()

                        total_latency_ms = (time.time() - total_start_time) * 1000
                        results.append(NotificationResult(
                            success=True,
                            message_id=f"webhook_{self.webhook_id}_{int(time.time())}",
                            latency_ms=total_latency_ms,
                        ))

                        # Structured logging for webhook response (success)
                        # Check verbosity before logging (summary logs)
                        if should_log("summary", verbosity):
                            logger.info(json.dumps({
                                "log_type": "outbound_response",
                                "channel": "webhook",
                                "request_id": content.request_id,
                                "company_id": content.company_id,
                                "webhook_id": self.webhook_id,
                                "status": "delivered",
                                "status_code": response.status_code,
                                "latency_ms": round(latency_ms, 2),
                                "total_latency_ms": round(total_latency_ms, 2),
                                "attempt": attempt_count,
                            }))

                        # Save delivery record for customer visibility
                        get_delivery_repo().save(create_delivery_record(
                            request_id=content.request_id,
                            channel="webhook",
                            recipient=self.webhook_id,
                            status="sent",
                            latency_ms=total_latency_ms,
                            status_code=response.status_code,
                            attempt=attempt_count,
                            project_id=self.project_id,
                        ))
                        # Success - exit retry loop
                        last_error = None
                        break
                    else:
                        # HTTP error - may be retryable
                        last_error = f"HTTP {response.status_code}: {response.text[:200]}"
                        last_status_code = response.status_code
                        await self._update_circuit_breaker_failure(last_error)

                        # Check if error is retryable (5xx errors are retryable, 4xx are not)
                        is_retryable = response.status_code >= 500 or response.status_code == 429

                        # Structured logging for webhook response (failure)
                        logger.warning(
                            "Webhook notification failed - HTTP error",
                            extra={
                                "log_type": "outbound_response",
                                "channel": "webhook",
                                "request_id": content.request_id,
                                "company_id": content.company_id,
                                "webhook_id": self.webhook_id,
                                "status": "failed",
                                "status_code": response.status_code,
                                "error_message": response.text[:200],
                                "latency_ms": latency_ms,
                                "attempt": attempt_count,
                                "retryable": is_retryable,
                            },
                        )

                        # Don't retry non-retryable errors (4xx except 429)
                        if not is_retryable:
                            logger.info(
                                f"Non-retryable error for webhook {self.webhook_id}, stopping retries",
                                extra={"webhook_id": self.webhook_id, "status_code": response.status_code},
                            )
                            break

                except httpx.TimeoutException:
                    latency_ms = (time.time() - attempt_start_time) * 1000
                    last_error = f"Timeout after {WEBHOOK_TIMEOUT_SECONDS}s"
                    await self._update_circuit_breaker_failure(last_error)

                    # Structured logging for webhook response (timeout)
                    logger.warning(
                        "Webhook notification failed - timeout",
                        extra={
                            "log_type": "outbound_response",
                            "channel": "webhook",
                            "request_id": content.request_id,
                            "company_id": content.company_id,
                            "webhook_id": self.webhook_id,
                            "status": "failed",
                            "error_type": "timeout",
                            "timeout_seconds": WEBHOOK_TIMEOUT_SECONDS,
                            "latency_ms": latency_ms,
                            "attempt": attempt_count,
                            "retryable": True,
                        },
                    )
                    # Timeout is retryable - continue to next attempt

                except httpx.RequestError as e:
                    latency_ms = (time.time() - attempt_start_time) * 1000
                    last_error = f"Request error: {str(e)}"
                    await self._update_circuit_breaker_failure(last_error)

                    # Structured logging for webhook response (network error)
                    logger.warning(
                        "Webhook notification failed - network error",
                        extra={
                            "log_type": "outbound_response",
                            "channel": "webhook",
                            "request_id": content.request_id,
                            "company_id": content.company_id,
                            "webhook_id": self.webhook_id,
                            "status": "failed",
                            "error_type": "network_error",
                            "error_message": str(e),
                            "latency_ms": latency_ms,
                            "attempt": attempt_count,
                            "retryable": True,
                        },
                    )
                    # Network errors are retryable - continue to next attempt

                except Exception as e:
                    latency_ms = (time.time() - attempt_start_time) * 1000
                    last_error = f"Unexpected error: {str(e)}"
                    await self._update_circuit_breaker_failure(last_error)

                    # Structured logging for webhook response (unexpected error)
                    logger.error(
                        "Webhook notification failed - unexpected error",
                        extra={
                            "log_type": "outbound_response",
                            "channel": "webhook",
                            "request_id": content.request_id,
                            "company_id": content.company_id,
                            "webhook_id": self.webhook_id,
                            "status": "failed",
                            "error_type": type(e).__name__,
                            "error_message": str(e),
                            "latency_ms": latency_ms,
                            "attempt": attempt_count,
                            "retryable": False,
                        },
                        exc_info=True,
                    )
                    # Unexpected errors - don't retry to avoid infinite loops
                    break

            # If we exhausted all retries or exited early with an error
            if last_error is not None:
                total_latency_ms = (time.time() - total_start_time) * 1000
                results.append(NotificationResult(
                    success=False,
                    error=f"Failed after {attempt_count} attempts: {last_error}",
                    latency_ms=total_latency_ms,
                ))

                logger.error(
                    f"Webhook delivery exhausted all retries for {self.webhook_id}",
                    extra={
                        "webhook_id": self.webhook_id,
                        "attempts": attempt_count,
                        "last_error": last_error,
                        "total_latency_ms": total_latency_ms,
                    },
                )

                # Save delivery record for customer visibility
                # Include payload on errors for debugging
                get_delivery_repo().save(create_delivery_record(
                    request_id=content.request_id,
                    channel="webhook",
                    recipient=self.webhook_id,
                    status="failed",
                    latency_ms=total_latency_ms,
                    error_message=last_error,
                    status_code=last_status_code,
                    attempt=attempt_count,
                    payload=payload,  # Store payload on errors for debugging
                    project_id=self.project_id,
                ))

        return results

    async def _is_circuit_breaker_open(self) -> bool:
        """
        Check if circuit breaker is currently open.

        Returns:
            True if circuit breaker is open (webhook disabled), False otherwise
        """
        try:
            table = self.dynamodb.Table(self.portal_table_name)

            # Webhooks are now company-level (SK: WEBHOOK#{id})
            response = table.get_item(
                Key={
                    "PK": f"COMPANY#{self.company_id}",
                    "SK": f"WEBHOOK#{self.webhook_id}",
                },
                ProjectionExpression="circuit_breaker_open",
            )

            item = response.get("Item", {})
            return item.get("circuit_breaker_open", False)

        except Exception as e:
            logger.warning(
                f"Failed to check circuit breaker for {self.webhook_id}: {e}",
                extra={"webhook_id": self.webhook_id},
            )
            # On error, assume circuit breaker is closed to allow delivery attempts
            return False

    async def update_notification(
        self,
        message_id: str,
        status: str,
        decided_by: str | None = None,
        decided_at: str | None = None,
        comment: str | None = None,
    ) -> bool:
        """
        Update existing notification after decision.

        For webhooks, this is a no-op since webhooks are one-way notifications.
        Decision events are sent as separate webhook calls.

        Returns:
            True (always succeeds as it's a no-op)
        """
        # Webhooks don't support updating previous notifications
        # Decision events are sent as new webhook calls
        return True

    def format_timestamp(self, iso_timestamp: str, timezone: str, locale: str) -> str:
        """
        Format ISO 8601 timestamp.

        For webhooks, we pass timestamps as ISO 8601 strings.
        Formatting is the responsibility of the receiving system.

        Returns:
            ISO 8601 timestamp string (unchanged)
        """
        return iso_timestamp

    def validate_target(self, target: NotificationTarget) -> bool:
        """
        Validate that target is supported by webhook connector.

        Webhook connector accepts any target - the webhook_url is the actual target.

        Returns:
            True (webhooks accept any target)
        """
        return True

    def _render_template(self, template: str, content: NotificationContent) -> dict[str, Any]:
        """
        Render payload template with variable substitution.

        Supported variables:
        - {{request_id}}: Approval request ID
        - {{company_id}}: Company ID
        - {{project_id}}: Project ID
        - {{title}}: Request title
        - {{description}}: Request description
        - {{urgency}}: Urgency level (critical, standard, extended)
        - {{agent_id}}: Agent identifier (if available)
        - {{requester}}: Agent ID or company ID as requester
        - {{environment}}: Environment (staging/production)
        - {{created_at}}: Request creation timestamp
        - {{expires_at}}: Request expiration timestamp
        - {{webhook_id}}: Webhook ID
        - {{metadata.*}}: Access nested metadata fields (e.g., {{metadata.custom_field}})

        Args:
            template: JSON template string with {{variable}} placeholders
            content: Notification content for variable values

        Returns:
            Parsed JSON object with variables replaced

        Raises:
            ValueError: If template is invalid JSON after rendering
        """
        import re

        # Extract variable values from content
        variables = {
            "request_id": content.request_id,
            "company_id": content.company_id,
            "title": content.title or "",
            "description": content.description or "",
            "urgency": content.urgency.value if hasattr(content.urgency, 'value') else content.urgency,
            "agent_id": getattr(content, 'agent_id', ""),
            "requester": getattr(content, 'agent_id', "") or content.company_id,  # Agent ID or company ID as requester
            "created_at": content.created_at or "",
            "expires_at": content.expires_at or "",
            "webhook_id": self.webhook_id,
            "environment": content.environment or "production",  # Default to production
            "project_id": self.project_id or "",
            "project_name": getattr(content, 'project_name', "") or "",  # Human-readable project name
        }

        # Add metadata variables (context_payload contains metadata)
        if content.context_payload:
            for key, value in content.context_payload.items():
                variables[f"metadata.{key}"] = str(value) if value is not None else ""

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
            logger.error(f"Invalid JSON after template rendering: {e}", extra={"template": template, "rendered": rendered})
            raise ValueError(f"Invalid payload template JSON: {e}")

    def _build_payload(self, content: NotificationContent) -> dict[str, Any]:
        """
        Build webhook payload from notification content.

        If payload_template is configured, renders the template.
        Otherwise, uses default Lassare payload format.

        Payload format (includes callback information):
        {
            "event": "request.created",
            "timestamp": "2025-12-09T12:00:00Z",
            "request": {
                "requestId": "req_abc123",
                "companyId": "comp_123",
                "projectId": "proj_456",
                "title": "...",
                "description": "...",
                "urgency": "standard",
                "status": "pending",
                "contextPayload": {...}
            },
            "notification": {
                "type": "initial",
                "expiresAt": "2025-12-09T14:00:00Z"
            },
            "callback": {
                "url": "https://api.lassare.com/v1/webhooks/decisions/{webhook_id}",
                "method": "POST",
                "authentication": {
                    "type": "hmac_sha256",
                    "header": "X-Lassare-Signature",
                    "format": "t={timestamp},v1={signature}",
                    "signedPayload": "{timestamp}.{request_body}"
                }
            }
        }
        """
        from datetime import datetime

        # Use payload template if configured
        if self.payload_template:
            try:
                return self._render_template(self.payload_template, content)
            except ValueError as e:
                logger.warning(
                    f"Payload template rendering failed, falling back to default: {e}",
                    extra={"webhook_id": self.webhook_id, "error": str(e)}
                )
                # Fall through to default payload

        # Build callback URL based on environment
        api_domain = os.environ.get("API_DOMAIN", "api.lassare.com")
        callback_url = f"https://{api_domain}/v1/webhooks/decisions/{self.webhook_id}"

        # Default Lassare payload format
        payload = {
            "event": self._get_event_type(content),
            "timestamp": datetime.now(UTC).isoformat(),
            "request": {
                "requestId": content.request_id,
                "companyId": content.company_id,
                "projectId": self.project_id,
                "projectName": content.project_name,
                "environment": content.environment,
                "title": content.title,
                "description": content.description,
                "urgency": content.urgency.value if hasattr(content.urgency, 'value') else content.urgency,
                "contextPayload": content.context_payload,
                "createdAt": content.created_at,
            },
            "notification": {
                "type": content.notification_type.value if hasattr(content.notification_type, 'value') else content.notification_type,
                "expiresAt": content.expires_at,
            },
            "webhookId": self.webhook_id,
        }

        # Add callback information for bidirectional webhook flow
        payload["callback"] = {
            "url": callback_url,
            "method": "POST",
            "authentication": {
                "type": "hmac_sha256",
                "header": "X-Lassare-Signature",
                "format": "t={timestamp},v1={signature}",
                "signedPayload": "{timestamp}.{request_body}",
                "description": "Sign the request body with HMAC-SHA256 using your webhook callback secret"
            },
            "request": {
                "requestId": content.request_id,
                "decision": "approved | rejected",
                "decidedBy": "system-name (optional)",
                "reason": "decision reason (optional)"
            },
            "example": {
                "body": {
                    "requestId": content.request_id,
                    "decision": "approved",
                    "decidedBy": "ServiceNow Automation",
                    "reason": "Auto-approved based on policy rules"
                },
                "headers": {
                    "Content-Type": "application/json",
                    "X-Lassare-Signature": "t=1702123456,v1=abcdef..."
                }
            }
        }

        return payload

    def _get_event_type(self, content: NotificationContent) -> str:
        """
        Get webhook event type from notification content.

        Maps notification_type to webhook event:
        - initial -> request.created
        - reminder -> request.reminder
        - escalation -> request.escalated
        """
        notification_type = content.notification_type.value if hasattr(content.notification_type, 'value') else content.notification_type

        event_map = {
            "initial": "request.created",
            "reminder": "request.reminder",
            "escalation": "request.escalated",
            "decided": "request.decided",
            "expired": "request.expired",
        }

        return event_map.get(notification_type, f"request.{notification_type}")

    def _build_headers(self, payload: dict[str, Any], attempt_count: int) -> dict[str, str]:
        """
        Build HTTP headers with flexible authentication.

        Supports multiple authentication methods:
        - none: No authentication headers
        - api_key: Add API key to custom header (e.g., X-API-Key)
        - bearer_token: Add Bearer token to Authorization header
        - hmac: Add HMAC-SHA256 signature (default, backward compatible)

        Args:
            payload: Webhook payload to sign (if using HMAC)
            attempt_count: Current delivery attempt number

        Returns:
            Dictionary of HTTP headers
        """
        # Base headers (always included)
        headers = {
            "Content-Type": "application/json",
            "X-Lassare-Event": self._get_event_type_from_payload(payload),
            "X-Lassare-Webhook-Id": self.webhook_id,
            "X-Lassare-Retry-Attempt": str(attempt_count),
            "User-Agent": "Lassare-Webhook/1.0",
        }

        # Add authentication based on outbound_auth_type
        if self.outbound_auth_type == "none":
            # No authentication
            pass
        elif self.outbound_auth_type == "api_key":
            # Add API key to custom header
            if self.outbound_auth_value:
                headers[self.outbound_auth_header] = self.outbound_auth_value
        elif self.outbound_auth_type == "bearer_token":
            # Add Bearer token to Authorization header
            if self.outbound_auth_value:
                headers["Authorization"] = f"Bearer {self.outbound_auth_value}"
        elif self.outbound_auth_type == "hmac":
            # Add HMAC signature (default behavior)
            timestamp = int(time.time())
            signature = self._generate_signature(payload, timestamp)
            headers["X-Lassare-Signature"] = f"t={timestamp},v1={signature}"
        else:
            # Unknown auth type - default to HMAC for safety
            logger.warning(
                f"Unknown outbound_auth_type '{self.outbound_auth_type}', defaulting to HMAC",
                extra={"webhook_id": self.webhook_id, "auth_type": self.outbound_auth_type},
            )
            timestamp = int(time.time())
            signature = self._generate_signature(payload, timestamp)
            headers["X-Lassare-Signature"] = f"t={timestamp},v1={signature}"

        return headers

    def _get_event_type_from_payload(self, payload: dict[str, Any]) -> str:
        """Extract event type from payload for X-Lassare-Event header."""
        return payload.get("event", "unknown")

    def _generate_signature(self, payload: dict[str, Any], timestamp: int) -> str:
        """
        Generate HMAC-SHA256 signature for webhook payload.

        Signature format: HMAC-SHA256(secret, "{timestamp}.{json_body}")

        Args:
            payload: JSON payload to sign
            timestamp: Unix timestamp

        Returns:
            Hex-encoded HMAC-SHA256 signature
        """
        # Serialize payload to JSON with consistent formatting
        payload_json = json.dumps(payload, separators=(',', ':'), sort_keys=True)

        # Create signed payload: "{timestamp}.{json_body}"
        signed_payload = f"{timestamp}.{payload_json}"

        # Compute HMAC-SHA256
        signature = hmac_module.new(
            self.webhook_secret.encode('utf-8'),
            signed_payload.encode('utf-8'),
            hashlib.sha256,
        ).hexdigest()

        return signature

    async def _update_circuit_breaker_success(self) -> None:
        """
        Update circuit breaker on successful delivery.

        - Reset failure_count to 0
        - Update last_success_at timestamp
        - Increment source-specific counters (test_* or live_*)
        - Keep circuit_breaker_open unchanged (manual reset required)
        """
        try:
            from datetime import datetime

            table = self.dynamodb.Table(self.portal_table_name)

            # Increment source-specific counters (use if_not_exists for missing attributes)
            if self.source == "test":
                update_expr = "SET failure_count = :zero, last_success_at = :now, test_successes = if_not_exists(test_successes, :zero) + :one, test_deliveries = if_not_exists(test_deliveries, :zero) + :one, successful_deliveries = if_not_exists(successful_deliveries, :zero) + :one, total_deliveries = if_not_exists(total_deliveries, :zero) + :one"
            else:  # live
                update_expr = "SET failure_count = :zero, last_success_at = :now, live_successes = if_not_exists(live_successes, :zero) + :one, live_deliveries = if_not_exists(live_deliveries, :zero) + :one, successful_deliveries = if_not_exists(successful_deliveries, :zero) + :one, total_deliveries = if_not_exists(total_deliveries, :zero) + :one"

            # Webhooks are now company-level (SK: WEBHOOK#{id})
            table.update_item(
                Key={
                    "PK": f"COMPANY#{self.company_id}",
                    "SK": f"WEBHOOK#{self.webhook_id}",
                },
                UpdateExpression=update_expr,
                ExpressionAttributeValues={
                    ":zero": 0,
                    ":now": datetime.now(UTC).isoformat(),
                    ":one": 1,
                },
            )

            logger.debug(
                f"Circuit breaker reset for webhook {self.webhook_id}",
                extra={"webhook_id": self.webhook_id},
            )

        except Exception as e:
            # Don't fail delivery if circuit breaker update fails
            logger.warning(
                f"Failed to update circuit breaker success for {self.webhook_id}: {e}",
                extra={"webhook_id": self.webhook_id},
            )

    async def _update_circuit_breaker_failure(self, error: str) -> None:
        """
        Update circuit breaker on failed delivery.

        - Increment failure_count
        - Increment source-specific failure counters (test_failures or live_failures)
        - Update last_failure_at timestamp
        - If failure_count >= 3, set circuit_breaker_open = true
        """
        try:
            from datetime import datetime

            table = self.dynamodb.Table(self.portal_table_name)

            # Increment source-specific counters (use if_not_exists for missing attributes)
            if self.source == "test":
                update_expr = "SET failure_count = if_not_exists(failure_count, :zero) + :one, last_failure_at = :now, test_failures = if_not_exists(test_failures, :zero) + :one, test_deliveries = if_not_exists(test_deliveries, :zero) + :one, failed_deliveries = if_not_exists(failed_deliveries, :zero) + :one, total_deliveries = if_not_exists(total_deliveries, :zero) + :one"
            else:  # live
                update_expr = "SET failure_count = if_not_exists(failure_count, :zero) + :one, last_failure_at = :now, live_failures = if_not_exists(live_failures, :zero) + :one, live_deliveries = if_not_exists(live_deliveries, :zero) + :one, failed_deliveries = if_not_exists(failed_deliveries, :zero) + :one, total_deliveries = if_not_exists(total_deliveries, :zero) + :one"

            # Webhooks are now company-level (SK: WEBHOOK#{id})
            response = table.update_item(
                Key={
                    "PK": f"COMPANY#{self.company_id}",
                    "SK": f"WEBHOOK#{self.webhook_id}",
                },
                UpdateExpression=update_expr,
                ExpressionAttributeValues={
                    ":zero": 0,
                    ":one": 1,
                    ":now": datetime.now(UTC).isoformat(),
                },
                ReturnValues="ALL_NEW",
            )

            # Check if we need to open the circuit breaker
            new_failure_count = response.get("Attributes", {}).get("failure_count", 0)

            if new_failure_count >= CIRCUIT_BREAKER_THRESHOLD:
                # Open circuit breaker (company-level SK)
                table.update_item(
                    Key={
                        "PK": f"COMPANY#{self.company_id}",
                        "SK": f"WEBHOOK#{self.webhook_id}",
                    },
                    UpdateExpression="SET circuit_breaker_open = :open",
                    ExpressionAttributeValues={
                        ":open": True,
                    },
                )

                logger.warning(
                    f"Circuit breaker opened for webhook {self.webhook_id} after {new_failure_count} failures",
                    extra={
                        "webhook_id": self.webhook_id,
                        "failure_count": new_failure_count,
                        "last_error": error,
                    },
                )

                # Record circuit breaker event for customer visibility
                try:
                    from src.models.circuit_breaker_event import create_circuit_breaker_event
                    from src.repositories.circuit_breaker_event_repo import get_circuit_breaker_event_repo

                    event = create_circuit_breaker_event(
                        webhook_id=self.webhook_id,
                        event_type="opened",
                        previous_state="closed",
                        new_state="open",
                        reason=f"{new_failure_count} consecutive failures - last error: {error[:100] if error else 'unknown'}",
                        failure_count=new_failure_count,
                    )
                    get_circuit_breaker_event_repo().save(event)
                except Exception as event_error:
                    logger.warning(f"Failed to record circuit breaker event: {event_error}")
            else:
                logger.debug(
                    f"Circuit breaker failure {new_failure_count}/{CIRCUIT_BREAKER_THRESHOLD} for webhook {self.webhook_id}",
                    extra={
                        "webhook_id": self.webhook_id,
                        "failure_count": new_failure_count,
                    },
                )

        except Exception as e:
            # Don't fail delivery if circuit breaker update fails
            logger.warning(
                f"Failed to update circuit breaker failure for {self.webhook_id}: {e}",
                extra={"webhook_id": self.webhook_id},
            )


def create_webhook_connector(
    webhook_url: str,
    webhook_secret: str,
    webhook_id: str,
    company_id: str,
    project_id: str,
    payload_template: str | None = None,
) -> WebhookConnector:
    """
    Factory function to create a WebhookConnector instance.

    Args:
        webhook_url: Target URL for webhook delivery
        webhook_secret: HMAC-SHA256 secret
        webhook_id: Webhook ID
        company_id: Company ID
        project_id: Project ID
        payload_template: Optional custom payload template

    Returns:
        Configured WebhookConnector instance
    """
    return WebhookConnector(
        webhook_url=webhook_url,
        webhook_secret=webhook_secret,
        webhook_id=webhook_id,
        company_id=company_id,
        project_id=project_id,
        payload_template=payload_template,
    )


# Export for Lambda imports
__all__ = ["WebhookConnector", "create_webhook_connector"]
