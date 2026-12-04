"""
Notification Service

Business logic for dispatching notifications to configured channels.

- NotificationService.enqueue_notification (SQS integration)
- NotificationService.dispatch_to_channel (route to Slack/Email, format content)
- Include policy_id in SQS message for worker

Responsibilities:
- Enqueue notifications to SQS for async processing
- Route notifications to appropriate connectors (Slack, Email)
- Format notification content for cross-channel consistency
- Emit CloudWatch metrics for notification delivery

Phase 19 Changes:
- Include policy_id in SQS message for audit trail
- Channels inferred from assignees (no legacy ProjectChannelConfig)
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import boto3
from botocore.exceptions import ClientError

from src.models.decision_request import DecisionRequest
from src.services.config_service import ConfigService
from src.utils.config import get_settings
from src.utils.exceptions import ServiceError

if TYPE_CHECKING:
    from src.connectors.base import NotificationTarget

logger = logging.getLogger(__name__)


class NotificationService:
    """Service for dispatching notifications to configured channels."""

    def __init__(self, config_service: ConfigService, sqs_client: Any | None = None):
        self.config_service = config_service
        self.sqs_client = sqs_client or boto3.client("sqs")
        self.settings = get_settings()

    def enqueue_notification(
        self,
        request: DecisionRequest,
        notification_type: str = "initial",
        channels: list[str] | None = None,
        project_config: Any | None = None,  # Deprecated, kept for backward compatibility
    ) -> None:
        """
        Enqueue notification to SQS for async delivery.

        OPTIMIZATION: Defer all work to worker. Send minimal data to SQS,
        worker fetches DecisionRequest and company settings from DynamoDB.

        Args:
            request: DecisionRequest to notify about
            notification_type: Type of notification (initial/reminder/escalation)
            channels: Optional override of notification channels
            project_config: DEPRECATED - no longer used (approvers configured via Portal)

        Raises:
            ServiceError: If enqueue fails
        """
        try:
            # Optimization: Don't fetch channels/settings here
            # Worker will fetch them asynchronously
            # This reduces API latency by 200-500ms per request

            project_id = request.project_id if hasattr(request, "project_id") else None

            # Extract policy_id from request
            policy_id = getattr(request, "policy_id", None)

            # Enqueue minimal data to SQS (worker will fetch full request + settings)
            self._enqueue_to_channel_queue_minimal(
                request_id=request.request_id,
                company_id=request.company_id,
                project_id=project_id,
                notification_type=notification_type,
                channels_override=channels,
                channel_config=None,  # No longer using ProjectChannelConfig
                policy_id=policy_id,  # Include policy_id for audit
            )

            logger.info(
                f"Enqueued notification for request {request.request_id} (minimal mode)",
                extra={
                    "request_id": request.request_id,
                    "notification_type": notification_type,
                    "optimization": "T127a_defer_to_worker",
                },
            )

        except Exception as e:
            logger.error(
                f"Failed to enqueue notification for request {request.request_id}: {e}",
                extra={"request_id": request.request_id},
                exc_info=True,
            )
            raise ServiceError(f"Failed to enqueue notification: {e}") from e

    def _enqueue_to_channel_queue(
        self, request_id: str, company_id: str, channel: str, content: dict[str, Any], notification_type: str
    ) -> None:
        """
        Enqueue notification message to unified notification queue.

        Args:
            request_id: Decision request ID
            company_id: Company ID for multi-tenancy
            channel: Channel name (slack/email)
            content: Formatted notification content
            notification_type: Type of notification
        """
        # Get unified notification queue URL from environment
        queue_url = self.settings.notification_queue_url
        if not queue_url:
            logger.error("NOTIFICATION_QUEUE_URL environment variable not set")
            raise ServiceError("Notification queue URL not configured")

        # Prepare message
        message_body = {
            "request_id": request_id,
            "company_id": company_id,
            "channel": channel,
            "notification_type": notification_type,
            "content": content,
            "enqueued_at": datetime.now(UTC).isoformat(),
        }

        # Send message to SQS
        try:
            self.sqs_client.send_message(QueueUrl=queue_url, MessageBody=json.dumps(message_body))

            logger.debug(
                f"Sent message to {queue_url} for request {request_id}",
                extra={"queue_url": queue_url, "request_id": request_id, "channel": channel},
            )

        except ClientError as e:
            logger.error(
                f"Failed to send message to {queue_url}: {e}",
                extra={"queue_url": queue_url, "request_id": request_id, "channel": channel},
                exc_info=True,
            )
            raise ServiceError(f"Failed to send message to SQS: {e}") from e

    def _enqueue_to_channel_queue_minimal(
        self,
        request_id: str,
        company_id: str,
        project_id: str | None,
        notification_type: str,
        channels_override: list[str] | None,
        channel_config: dict[str, Any] | None = None,
        policy_id: str | None = None,  # Policy ID for audit
    ) -> None:
        """
        Enqueue notification with minimal data.

        Worker will fetch DecisionRequest and company settings from DynamoDB.

        Accept channel_config to include project channel settings
        in the message, avoiding extra DynamoDB reads in worker.

        Accept policy_id to include in audit entries.

        Args:
            request_id: Decision request ID
            company_id: Company ID for multi-tenancy
            project_id: Optional project ID
            notification_type: Type of notification
            channels_override: Optional channel override
            channel_config: Optional ProjectChannelConfig data
            policy_id: Optional policy ID from Approver Directory
        """
        # Get unified notification queue URL
        queue_url = self.settings.notification_queue_url
        if not queue_url:
            logger.error("NOTIFICATION_QUEUE_URL environment variable not set")
            raise ServiceError("Notification queue URL not configured")

        # Prepare minimal message (worker fetches full request + settings)
        message_body = {
            "request_id": request_id,
            "company_id": company_id,
            "project_id": project_id,
            "notification_type": notification_type,
            "channels_override": channels_override,  # None if not provided
            "channel_config": channel_config,  # Project channel config
            "policy_id": policy_id,  # Policy ID for audit trail
            "enqueued_at": datetime.now(UTC).isoformat(),
            "optimization": "T127a_minimal",  # Track optimization mode
        }

        # Send single message to unified queue (worker will fan out to channels)
        try:
            self.sqs_client.send_message(QueueUrl=queue_url, MessageBody=json.dumps(message_body))

            logger.debug(
                f"Sent minimal message to {queue_url} for request {request_id}",
                extra={
                    "queue_url": queue_url,
                    "request_id": request_id,
                    "has_channel_config": channel_config is not None,
                },
            )

        except ClientError as e:
            logger.error(
                f"Failed to send minimal message to {queue_url}: {e}",
                extra={"queue_url": queue_url, "request_id": request_id},
                exc_info=True,
            )
            raise ServiceError(f"Failed to send message to SQS: {e}") from e

    def _format_notification_content(
        self, request: DecisionRequest, notification_type: str, timezone_str: str
    ) -> dict[str, Any]:
        """
        Format notification content for cross-channel consistency.

        All channels MUST present the same core information:
        - Request title, description, request ID
        - Initiator identity, urgency level, expiry timestamp
        - Available actions (Approve, Reject, Comment/View)

        Notification type indicators:
        - Initial: No prefix
        - Reminder: "⏰ REMINDER:" prefix
        - Escalation: "🔺 ESCALATED:" prefix

        Args:
            request: DecisionRequest
            notification_type: Type of notification (initial/reminder/escalation)
            timezone_str: IANA timezone for timestamp formatting

        Returns:
            Dict with formatted content fields
        """
        # Notification type prefix
        prefix = ""
        if notification_type == "reminder":
            prefix = "⏰ REMINDER: "
        elif notification_type == "escalation":
            prefix = "🔺 ESCALATED: "

        # Urgency indicator
        urgency_indicator = {"critical": "🔴 Critical", "standard": "🟡 Standard", "extended": "🟢 Extended"}.get(
            request.urgency, "🟡 Standard"
        )

        # Core information (consistent across all channels)
        content = {
            "request_id": request.request_id,
            "title": prefix + (request.title or f"Decision Request {request.request_id[:8]}"),
            "description": request.description or "Please review and approve/reject this request.",
            "urgency": request.urgency,
            "urgency_indicator": urgency_indicator,
            "created_at": request.created_at,
            "expires_at": request.expires_at,
            "timezone": timezone_str,
            "notification_type": notification_type,
            "actions": ["Approve", "Reject", "Comment"],
            # Metadata (optional)
            "metadata": request.context_payload.get("metadata", {}),
            "payload_preview": self._get_payload_preview(request.context_payload),
        }

        return content

    def _get_payload_preview(self, context_payload: dict[str, Any]) -> dict[str, Any]:
        """
        Get first 3 fields from context_payload for preview.

        Args:
            context_payload: Full context payload

        Returns:
            Dict with first 3 key-value pairs (excluding title/description/metadata)
        """
        preview = {}
        excluded_keys = {"title", "description", "metadata"}

        for key, value in context_payload.items():
            if key not in excluded_keys and len(preview) < 3:
                preview[key] = value

        return preview

    def dispatch_to_channel(self, channel: str, content: dict[str, Any], request_id: str) -> None:
        """
        Dispatch notification directly to a channel connector.

        This is used by Lambda notification workers that consume from SQS.
        The actual connector implementation is in src/connectors/.

        Args:
            channel: Channel name (slack/email)
            content: Formatted notification content
            request_id: Decision request ID

        Raises:
            ServiceError: If dispatch fails
        """
        # This method is called by notification worker Lambda
        # Actual connector dispatch happens in notification_worker.py
        logger.info(
            f"Dispatching notification for request {request_id} to {channel}",
            extra={"request_id": request_id, "channel": channel},
        )

        # Connector dispatch logic will be in:
        # - src/connectors/slack.py
        # - src/connectors/email.py
        # - src/lambdas/notification_worker.py

    def send_reminder_notification(self, request: DecisionRequest) -> bool:
        """
        Send reminder notification for a pending request.

        Re-sends notification to original assignees with "reminder" type.
        Called by TimeoutService when reminder_at is reached.

        Args:
            request: DecisionRequest to remind about

        Returns:
            True if reminder enqueued successfully
        """
        try:
            logger.info(
                f"Sending reminder notification for request {request.request_id}",
                extra={
                    "request_id": request.request_id,
                    "company_id": request.company_id,
                    "urgency": request.urgency,
                },
            )

            # Enqueue reminder notification (worker will handle channel dispatch)
            self._enqueue_to_channel_queue_minimal(
                request_id=request.request_id,
                company_id=request.company_id,
                project_id=request.project_id,
                notification_type="reminder",
                channels_override=None,  # Use original channels
                policy_id=getattr(request, "policy_id", None),
            )

            return True

        except Exception as e:
            logger.error(
                f"Failed to send reminder notification for request {request.request_id}: {e}",
                extra={"request_id": request.request_id},
                exc_info=True,
            )
            return False

    def send_escalation_notification(
        self,
        request: DecisionRequest,
        target: NotificationTarget,
    ) -> bool:
        """
        Send escalation notification to secondary approver.

        Sends notification to the escalation target with "escalation" type.
        Called by EscalationService when escalate_at is reached.

        Args:
            request: DecisionRequest being escalated
            target: NotificationTarget for the secondary approver

        Returns:
            True if escalation notification enqueued successfully
        """
        try:
            logger.info(
                f"Sending escalation notification for request {request.request_id}",
                extra={
                    "request_id": request.request_id,
                    "company_id": request.company_id,
                    "target_type": target.target_type,
                    "target_id": target.target_id,
                },
            )

            # Convert target to channel override format
            # The worker will use this target directly instead of fetching from HumanApprover records
            if target.target_type == "email":
                channel_override = [target.target_id]  # email address
            elif target.target_type == "slack_user":
                channel_override = [f"slack_user:{target.target_id}"]
            elif target.target_type == "slack_channel":
                channel_override = [f"slack:{target.target_id}"]
            elif target.target_type == "webhook":
                channel_override = [f"webhook:{target.target_id}"]
            else:
                channel_override = [target.target_id]

            # Enqueue escalation notification with specific target
            self._enqueue_to_channel_queue_minimal(
                request_id=request.request_id,
                company_id=request.company_id,
                project_id=request.project_id,
                notification_type="escalation",
                channels_override=channel_override,
                policy_id=getattr(request, "policy_id", None),
            )

            return True

        except Exception as e:
            logger.error(
                f"Failed to send escalation notification for request {request.request_id}: {e}",
                extra={"request_id": request.request_id},
                exc_info=True,
            )
            return False
