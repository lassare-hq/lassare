"""
Agent Callback Service

Standardized agent callback notifications.
Save DeliveryRecord for customer visibility in Portal.

Provides:
- HMAC-signed callbacks to agent endpoints
- Event-based payload formatting
- Simple retry logic (3 attempts with 0s, 2s, 5s delays)
- Integration with DecisionService, TimeoutService, EscalationService
- DeliveryRecord saving for audit trail

Webhooks & Extensions
Agent callback notifications
"""

import hashlib
import hmac
import json
import logging
import time
from datetime import UTC, datetime
from typing import Any

import requests

from src.models.decision_request import DecisionRequest
from src.models.delivery_record import create_delivery_record
from src.repositories.delivery_repo import get_delivery_repo

logger = logging.getLogger(__name__)


class AgentCallbackService:
    """
    Service for sending callbacks to agent endpoints.

    Features:
    - HMAC-SHA256 signed callbacks (same as webhooks)
    - Event-based payload formatting
    - Simple retry (3 attempts with 0s, 2s, 5s delays)
    - Supports: request.decided, request.expired, request.escalated
    """

    # HTTP timeout for callbacks
    CALLBACK_TIMEOUT_SECONDS = 10

    # Retry configuration: 3 attempts with short delays
    RETRY_DELAYS = [0, 2, 5]  # seconds before each attempt

    def send_callback(
        self,
        callback_url: str,
        callback_secret: str | None,
        event_type: str,
        request: DecisionRequest,
        additional_data: dict[str, Any] | None = None,
    ) -> bool:
        """
        Send HMAC-signed callback to agent endpoint with retry.

        Retries up to 3 times with delays of 0s, 2s, 5s.
        Agents should implement idempotency in case of duplicate callbacks.

        Saves DeliveryRecord for customer visibility in Portal.

        Args:
            callback_url: Agent's callback endpoint (must be HTTPS)
            callback_secret: Secret for HMAC signing (optional)
            event_type: Event name (e.g., "request.decided", "request.expired")
            request: DecisionRequest that triggered the event
            additional_data: Additional event-specific data

        Returns:
            True if callback succeeded (2xx response), False otherwise
        """
        total_start_time = time.time()
        delivery_repo = get_delivery_repo()

        # Mask callback URL for recipient field (don't expose full URL)
        masked_url = callback_url.split("?")[0] if "?" in callback_url else callback_url
        if len(masked_url) > 50:
            masked_url = masked_url[:47] + "..."

        # Build callback payload once
        payload = self._build_payload(event_type, request, additional_data)
        payload_json = json.dumps(payload, separators=(",", ":"))

        # Prepare headers
        headers = {"Content-Type": "application/json", "User-Agent": "Lassare-Gateway/1.0"}

        # Add HMAC signature if secret provided
        if callback_secret:
            signature = self._compute_signature(payload_json, callback_secret)
            headers["X-Lassare-Signature"] = f"sha256={signature}"

        last_error = None
        last_status_code = None

        # Retry loop
        for attempt, delay in enumerate(self.RETRY_DELAYS, start=1):
            # Wait before retry (skip on first attempt)
            if delay > 0:
                logger.info(
                    f"Retrying agent callback in {delay}s (attempt {attempt}/{len(self.RETRY_DELAYS)})",
                    extra={"request_id": request.request_id, "event_type": event_type, "attempt": attempt},
                )
                time.sleep(delay)

            attempt_start_time = time.time()

            try:
                logger.info(
                    f"Sending callback to agent: {event_type} (attempt {attempt})",
                    extra={
                        "request_id": request.request_id,
                        "event_type": event_type,
                        "callback_url": callback_url,
                        "attempt": attempt,
                    },
                )

                response = requests.post(
                    callback_url, data=payload_json, headers=headers, timeout=self.CALLBACK_TIMEOUT_SECONDS
                )

                latency_ms = (time.time() - attempt_start_time) * 1000

                # Check for success
                if 200 <= response.status_code < 300:
                    total_latency_ms = (time.time() - total_start_time) * 1000
                    logger.info(
                        f"Agent callback succeeded: {event_type}",
                        extra={
                            "request_id": request.request_id,
                            "event_type": event_type,
                            "status_code": response.status_code,
                            "latency_ms": latency_ms,
                            "total_latency_ms": total_latency_ms,
                            "attempt": attempt,
                        },
                    )

                    # Save delivery record for success
                    delivery_repo.save(create_delivery_record(
                        request_id=request.request_id,
                        channel="agent_callback",
                        recipient=masked_url,
                        status="sent",
                        latency_ms=total_latency_ms,
                        status_code=response.status_code,
                        attempt=attempt,
                    ))

                    return True
                else:
                    last_error = f"HTTP {response.status_code}: {response.text[:200]}"
                    last_status_code = response.status_code
                    logger.warning(
                        f"Agent callback failed with HTTP {response.status_code}: {event_type}",
                        extra={
                            "request_id": request.request_id,
                            "event_type": event_type,
                            "status_code": response.status_code,
                            "response_body": response.text[:500],
                            "latency_ms": latency_ms,
                            "attempt": attempt,
                        },
                    )
                    # Non-retryable errors (4xx except 429)
                    if 400 <= response.status_code < 500 and response.status_code != 429:
                        break

            except requests.exceptions.Timeout:
                last_error = f"Timeout after {self.CALLBACK_TIMEOUT_SECONDS}s"
                logger.warning(
                    f"Agent callback timed out: {event_type}",
                    extra={
                        "request_id": request.request_id,
                        "event_type": event_type,
                        "attempt": attempt,
                    },
                )

            except requests.exceptions.RequestException as e:
                last_error = f"Network error: {str(e)[:200]}"
                logger.warning(
                    f"Agent callback failed with network error: {event_type}",
                    extra={
                        "request_id": request.request_id,
                        "event_type": event_type,
                        "error": str(e),
                        "attempt": attempt,
                    },
                )

            except Exception as e:
                last_error = f"Unexpected error: {str(e)[:200]}"
                logger.error(
                    f"Unexpected error sending agent callback: {event_type}",
                    extra={
                        "request_id": request.request_id,
                        "event_type": event_type,
                        "error": str(e),
                        "attempt": attempt,
                    },
                    exc_info=True,
                )

        # All retries failed
        total_latency_ms = (time.time() - total_start_time) * 1000
        logger.warning(
            f"Agent callback failed after {len(self.RETRY_DELAYS)} attempts: {event_type}",
            extra={
                "request_id": request.request_id,
                "event_type": event_type,
                "last_error": last_error,
                "total_latency_ms": total_latency_ms,
            },
        )

        # Save delivery record for failure
        delivery_repo.save(create_delivery_record(
            request_id=request.request_id,
            channel="agent_callback",
            recipient=masked_url,
            status="failed",
            latency_ms=total_latency_ms,
            status_code=last_status_code,
            error_message=last_error,
            attempt=len(self.RETRY_DELAYS),
        ))

        return False

    def send_decision_callback(self, request: DecisionRequest, decision: str, decided_by: str, decided_at: str) -> bool:
        """
        Send callback for request.decided event.

        Integration point for DecisionService.record_decision().

        Args:
            request: DecisionRequest that was decided
            decision: Decision value ("approve" or "deny")
            decided_by: User who made the decision
            decided_at: ISO 8601 timestamp of decision

        Returns:
            True if callback succeeded
        """
        if not request.callback_url:
            logger.debug(f"No callback_url configured for request {request.request_id}")
            return False

        additional_data = {"decision": decision, "decidedBy": decided_by, "decidedAt": decided_at}

        # Include rejection comment if present (mandatory for rejections)
        if request.rejection_comment:
            additional_data["comment"] = request.rejection_comment

        # Include notification history if available
        if request.notification_channels:
            additional_data["notification_history"] = [
                self._parse_notification_channel(ch) for ch in request.notification_channels
            ]

        return self.send_callback(
            callback_url=request.callback_url,
            callback_secret=request.callback_secret,
            event_type="request.decided",
            request=request,
            additional_data=additional_data,
        )

    def send_expired_callback(self, request: DecisionRequest, expired_at: str) -> bool:
        """
        Send callback for request.expired event.

        Integration point for TimeoutService.expire_request().

        Args:
            request: DecisionRequest that expired
            expired_at: ISO 8601 timestamp when request expired

        Returns:
            True if callback succeeded
        """
        if not request.callback_url:
            logger.debug(f"No callback_url configured for request {request.request_id}")
            return False

        additional_data = {"expiredAt": expired_at, "reason": "timeout"}

        return self.send_callback(
            callback_url=request.callback_url,
            callback_secret=request.callback_secret,
            event_type="request.expired",
            request=request,
            additional_data=additional_data,
        )

    def send_escalated_callback(self, request: DecisionRequest, escalated_to: str, escalated_at: str) -> bool:
        """
        Send callback for request.escalated event.

        Integration point for EscalationService.escalate_to_secondary().

        Args:
            request: DecisionRequest that was escalated
            escalated_to: Secondary approver identifier
            escalated_at: ISO 8601 timestamp of escalation

        Returns:
            True if callback succeeded
        """
        if not request.callback_url:
            logger.debug(f"No callback_url configured for request {request.request_id}")
            return False

        additional_data = {"escalatedTo": escalated_to, "escalatedAt": escalated_at}

        return self.send_callback(
            callback_url=request.callback_url,
            callback_secret=request.callback_secret,
            event_type="request.escalated",
            request=request,
            additional_data=additional_data,
        )

    def send_cancelled_callback(
        self,
        request: DecisionRequest,
        decided_by: str,
        decided_at: str,
        reason: str | None = None,
    ) -> bool:
        """
        Send callback for request.cancelled event.

        Integration point for admin cancel action.

        Args:
            request: DecisionRequest that was cancelled
            decided_by: Who cancelled (e.g., "admin:email")
            decided_at: ISO 8601 timestamp of cancellation
            reason: Optional cancellation reason

        Returns:
            True if callback succeeded
        """
        if not request.callback_url:
            logger.debug(f"No callback_url configured for request {request.request_id}")
            return False

        additional_data = {
            "decidedBy": decided_by,
            "decidedAt": decided_at,
        }
        if reason:
            additional_data["reason"] = reason

        return self.send_callback(
            callback_url=request.callback_url,
            callback_secret=request.callback_secret,
            event_type="request.cancelled",
            request=request,
            additional_data=additional_data,
        )

    def send_failed_callback(
        self,
        request: DecisionRequest,
        failed_at: str,
        failure_reason: str,
    ) -> bool:
        """
        Send callback for request.failed event.

        Notifies agent that the request could not be delivered
        (all channels failed, no escalation configured or escalation also failed).

        Args:
            request: DecisionRequest that failed
            failed_at: ISO 8601 timestamp when request was marked as failed
            failure_reason: Reason for failure (e.g., "all_channels_failed", "escalation_failed")

        Returns:
            True if callback succeeded
        """
        if not request.callback_url:
            logger.debug(f"No callback_url configured for request {request.request_id}")
            return False

        additional_data = {
            "failedAt": failed_at,
            "failureReason": failure_reason,
        }

        return self.send_callback(
            callback_url=request.callback_url,
            callback_secret=request.callback_secret,
            event_type="request.failed",
            request=request,
            additional_data=additional_data,
        )

    # Private helper methods

    def _build_payload(
        self, event_type: str, request: DecisionRequest, additional_data: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """
        Build callback payload with request details.

        Payload structure:
        {
            "event": "request.decided",
            "timestamp": "2025-10-28T12:00:00Z",
            "request": {
                "requestId": "req_abc123",
                "companyId": "company_001",
                "projectId": "proj_456",
                "projectName": "Production API",
                "environment": "production",
                "title": "Approve deployment",
                "description": "Deploy v2.0 to production",
                "urgency": "standard",
                "status": "approved",
                "contextPayload": { ... original payload from POST /v1/pause ... }
            },
            "notificationHistory": [
                {"channel": "slack", "recipientId": "C1234567890", "sentAt": "2025-10-28T12:00:00Z"},
                {"channel": "email", "recipientId": "user@example.com", "sentAt": "2025-10-28T12:05:00Z"}
            ],
            ... event-specific fields (decision, decidedBy, etc.)
        }

        Args:
            event_type: Event name
            request: DecisionRequest
            additional_data: Event-specific data (may include notification_history)

        Returns:
            Payload dict
        """
        payload = {
            "event": event_type,
            "timestamp": datetime.now(UTC).isoformat(),
            "request": {
                "requestId": request.request_id,
                "companyId": request.company_id,
                "projectId": request.project_id,
                "projectName": request.project_name,
                "environment": request.environment,
                "title": request.title,
                "description": request.description,
                "urgency": request.urgency,
                "status": request.status,
                # Include original payload so agent knows what was approved
                "contextPayload": request.context_payload,
            },
            # Include notification history showing which channels were notified
            "notificationHistory": [],
        }

        # Add event-specific data
        if additional_data:
            # Extract notification_history if provided
            notification_history = additional_data.pop("notification_history", None)
            if notification_history:
                payload["notificationHistory"] = notification_history

            # Add remaining additional data
            payload.update(additional_data)

        return payload

    def _parse_notification_channel(self, channel_str: str) -> dict[str, str]:
        """
        Parse notification channel string into channel type and recipient.

        Handles various formats from HumanApprover.user_id:
            "user@example.com" -> {"channel": "email", "recipientId": "user@example.com"}
            "slack_user:U1234567890" -> {"channel": "slack", "recipientId": "U1234567890"}
            "webhook:hook_abc123" -> {"channel": "webhook", "recipientId": "hook_abc123"}
            "email" -> {"channel": "email"} (legacy, no recipient)

        Args:
            channel_str: Channel string - email address, prefixed ID, or channel type

        Returns:
            Dict with channel and optionally recipientId
        """
        # Handle Slack user IDs (slack_user:U1234567890)
        if channel_str.startswith("slack_user:"):
            return {"channel": "slack", "recipientId": channel_str[11:]}

        # Handle webhook IDs (webhook:hook_abc123)
        if channel_str.startswith("webhook:"):
            return {"channel": "webhook", "recipientId": channel_str[8:]}

        # Handle plain email addresses (user@example.com)
        if "@" in channel_str and ":" not in channel_str:
            return {"channel": "email", "recipientId": channel_str}

        # Handle explicit prefix format (type:recipient)
        if ":" in channel_str:
            channel_type, recipient = channel_str.split(":", 1)
            return {"channel": channel_type, "recipientId": recipient}

        # Legacy: just channel type, no recipient
        return {"channel": channel_str}

    def _compute_signature(self, payload: str, secret: str) -> str:
        """
        Compute HMAC-SHA256 signature for callback payload.

        Uses the same signature scheme as webhooks for consistency.

        Args:
            payload: JSON-serialized payload
            secret: Callback secret

        Returns:
            Hex-encoded signature
        """
        return hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
