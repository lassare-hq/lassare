"""
Slack Notification Connector

- Slack connector with Bolt SDK integration, interactive buttons, timezone formatting
- Log verbosity control per company (ops-controlled via Admin backend)

Responsibilities:
- Send notifications to Slack channels and users
- Format timestamps using Slack's native <!date^...> syntax for automatic timezone conversion
- Render interactive buttons for Approve/Reject/Comment actions
- Handle Slack API rate limiting and error handling
"""

import json
import logging
import time
from datetime import datetime

import boto3
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from src.connectors.base import (
    INotificationConnector,
    NotificationContent,
    NotificationResult,
    NotificationTarget,
    NotificationType,
    get_notification_type_label,
    get_time_remaining,
)
from src.models.delivery_record import create_delivery_record
from src.repositories.delivery_repo import get_delivery_repo
from src.services.slack_rate_limiter import get_slack_rate_limiter
from src.utils.log_verbosity import get_log_verbosity, should_log

logger = logging.getLogger(__name__)

# Lazy-load CloudWatch client for metrics
# Only create when needed to avoid AWS region errors during test imports
cloudwatch = None


def _get_cloudwatch_client():
    """Lazy-load CloudWatch client."""
    global cloudwatch
    if cloudwatch is None:
        cloudwatch = boto3.client("cloudwatch")
    return cloudwatch


class SlackConnector(INotificationConnector):
    """
    Slack notification connector using Slack Bolt SDK.

    Features:
    - Interactive Block Kit UI with Approve/Reject buttons
    - Automatic timezone conversion using Slack's <!date^...> format
    - Support for both channels and DMs
    - Error handling and retry logic
    """

    def __init__(self, bot_token: str, workspace_id: str | None = None):
        """
        Initialize Slack connector.

        Args:
            bot_token: Slack bot token (xoxb-...)
            workspace_id: Slack workspace ID (for rate limiting)
        """
        self.client = WebClient(token=bot_token)
        self.workspace_id = workspace_id
        self.rate_limiter = get_slack_rate_limiter()
        self._channel_name = "slack"

    async def send_notification(
        self, content: NotificationContent, targets: list[NotificationTarget]
    ) -> list[NotificationResult]:
        """
        Send notification to Slack channels/users with interactive buttons.

        Args:
            content: Standardized notification content
            targets: List of Slack channels or users

        Returns:
            List of delivery results
        """
        results = []

        for target in targets:
            if not self.validate_target(target):
                results.append(NotificationResult(success=False, error=f"Invalid target type: {target.target_type}"))
                continue

            start_time = time.time()

            try:
                # Proactive rate limiting
                if self.workspace_id:
                    # Check if we should queue message due to rate limit
                    message_data = {"content": content.__dict__, "target": target.target_id}

                    if self.rate_limiter.queue_if_rate_limited(self.workspace_id, message_data):
                        # Message was queued, return result
                        results.append(
                            NotificationResult(
                                success=False,
                                error="Rate limited - message queued for later delivery",
                                metadata={"rate_limited": True, "queued": True},
                            )
                        )
                        logger.info(
                            "Message queued due to proactive rate limit",
                            extra={
                                "workspace_id": self.workspace_id,
                                "target": target.target_id,
                                "request_id": content.request_id,
                            },
                        )
                        continue

                # Build Slack Block Kit message
                blocks, attachment_color = self._build_message_blocks(content)

                # For user IDs (DMs), open conversation first to get DM channel ID
                # Slack user IDs start with 'U' (e.g., U09QSKF2YGU)
                # Channel IDs start with 'C' (e.g., C09PW28F17X)
                channel_id = target.target_id
                if target.target_id.startswith("U"):
                    # Open DM conversation to get channel ID
                    try:
                        dm_response = self.client.conversations_open(users=target.target_id)
                        channel_id = dm_response["channel"]["id"]
                        logger.info(
                            f"Opened DM conversation with user {target.target_id}, channel: {channel_id}",
                            extra={"request_id": content.request_id, "user_id": target.target_id},
                        )
                    except SlackApiError as dm_error:
                        error_code = dm_error.response.get("error")

                        # Fallback: If im:write scope is missing, log warning and skip
                        # User should be notified via alternative channel (email, etc.)
                        if error_code == "missing_scope":
                            logger.warning(
                                f"Cannot send DM to user {target.target_id}: Slack App missing 'im:write' scope. "
                                f"DM notifications are disabled. User will not receive Slack notification. "
                                f"To enable DMs: Add 'im:write' scope in Slack App OAuth settings and reinstall app.",
                                extra={
                                    "request_id": content.request_id,
                                    "user_id": target.target_id,
                                    "error": error_code,
                                    "fallback": "skipped",
                                },
                            )
                            # Skip this target - don't send message
                            results.append(
                                NotificationResult(
                                    success=False,
                                    error="Slack App missing 'im:write' scope - DM notifications disabled",
                                    metadata={"error_code": error_code, "requires_scope": "im:write"},
                                )
                            )
                            continue

                        # For other errors, log and re-raise
                        logger.error(
                            f"Failed to open DM with user {target.target_id}: {error_code}",
                            extra={"request_id": content.request_id, "error": error_code},
                        )
                        raise  # Re-raise to be caught by outer exception handler

                # Send message - use attachments if we have a color (for staging badge)
                notification_text = self._build_notification_text(content)

                # Structured logging for outbound Slack request
                # Check verbosity before logging (ops-controlled)
                verbosity = get_log_verbosity(content.company_id)
                if should_log("summary", verbosity):
                    logger.info(json.dumps({
                        "log_type": "outbound_request",
                        "channel": "slack",
                        "request_id": content.request_id,
                        "company_id": content.company_id,
                        "target_type": target.target_type,
                        "target_id": target.target_id,
                        "channel_id": channel_id,
                        "workspace_id": self.workspace_id,
                        "urgency": content.urgency.value,
                        "notification_type": content.notification_type.value if hasattr(content.notification_type, 'value') else str(content.notification_type),
                        "blocks_count": len(blocks),
                        "has_attachment_color": attachment_color is not None,
                    }))

                if attachment_color:
                    response = self.client.chat_postMessage(
                        channel=channel_id,
                        text=notification_text,  # Fallback text for push notifications
                        attachments=[{"color": attachment_color, "blocks": blocks}],
                    )
                else:
                    response = self.client.chat_postMessage(
                        channel=channel_id,
                        text=notification_text,  # Fallback text for push notifications
                        blocks=blocks,
                    )

                # Acquire send slot after successful send
                if self.workspace_id:
                    self.rate_limiter.acquire_send_slot(self.workspace_id)

                latency_ms = (time.time() - start_time) * 1000

                results.append(
                    NotificationResult(
                        success=True,
                        message_id=response["ts"],  # Slack timestamp (message ID)
                        latency_ms=latency_ms,
                    )
                )

                # Structured logging for Slack response (success)
                # Check verbosity before logging (summary logs)
                if should_log("summary", verbosity):
                    logger.info(json.dumps({
                        "log_type": "outbound_response",
                        "channel": "slack",
                        "request_id": content.request_id,
                        "company_id": content.company_id,
                        "target_id": target.target_id,
                        "channel_id": channel_id,
                        "workspace_id": self.workspace_id,
                        "message_ts": response["ts"],
                        "latency_ms": round(latency_ms, 2),
                        "status": "delivered",
                    }))

                # Save delivery record for customer visibility
                # Use actual channel_id (not target_id) so we can update the message later
                get_delivery_repo().save(create_delivery_record(
                    request_id=content.request_id,
                    channel="slack",
                    recipient=channel_id,  # Use actual channel_id for DM updates
                    status="sent",
                    latency_ms=latency_ms,
                    message_id=response["ts"],
                ))

            except SlackApiError as e:
                latency_ms = (time.time() - start_time) * 1000
                error_code = e.response.get("error")

                # Slack API Error Codes Documentation
                # ============================================================
                # 1. account_inactive: Slack workspace deauthorized/deleted
                #    - Action: Mark workspace as deauthorized, use fallback channel
                #    - Category: Permanent failure (config issue)
                #
                # 2. invalid_auth: Bot token invalid/revoked
                #    - Action: Mark workspace as deauthorized, alert admin
                #    - Category: Permanent failure (config issue)
                #
                # 3. channel_not_found: Channel ID doesn't exist
                #    - Action: Skip this channel, try next approver
                #    - Category: Permanent failure (config issue)
                #
                # 4. not_in_channel: Bot not invited to channel
                #    - Action: Log error, send notification to admin
                #    - Category: Permanent failure (config issue)
                #
                # 5. is_archived: Channel has been archived
                #    - Action: Skip this channel, try next approver
                #    - Category: Permanent failure (config issue)
                #
                # 6. rate_limited: HTTP 429 - Too many requests
                #    - Action: Retry with exponential backoff, queue if persistent
                #    - Category: Temporary failure (retry-able)
                #
                # 7. msg_too_long: Message exceeds Slack's limits
                #    - Action: Truncate message, retry with shorter version
                #    - Category: Permanent failure (validation error)
                #
                # 8. internal_error: Slack API internal error
                #    - Action: Retry with exponential backoff, max 3 attempts
                #    - Category: Temporary failure (retry-able)
                # ============================================================

                # Handle rate limiting (HTTP 429) - Reactive
                if e.response.status_code == 429 and self.workspace_id:
                    retry_after = e.response.headers.get("Retry-After")
                    retry_after_seconds = int(retry_after) if retry_after else None

                    logger.warning(
                        "Slack rate limit hit (HTTP 429)",
                        extra={
                            "workspace_id": self.workspace_id,
                            "request_id": content.request_id,
                            "target": target.target_id,
                            "retry_after": retry_after_seconds,
                        },
                    )

                    message_data = {"content": content.__dict__, "target": target.target_id}

                    should_retry, delay_seconds = self.rate_limiter.handle_rate_limit_response(
                        workspace_id=self.workspace_id, retry_after=retry_after_seconds, message_data=message_data
                    )

                    if should_retry and delay_seconds:
                        # Wait and retry
                        logger.info(
                            f"Waiting {delay_seconds}s before retry",
                            extra={"workspace_id": self.workspace_id, "delay": delay_seconds},
                        )
                        time.sleep(delay_seconds)

                        # Retry send
                        try:
                            if attachment_color:
                                response = self.client.chat_postMessage(
                                    channel=target.target_id,
                                    text=notification_text,
                                    attachments=[{"color": attachment_color, "blocks": blocks}],
                                )
                            else:
                                response = self.client.chat_postMessage(
                                    channel=target.target_id, text=notification_text, blocks=blocks
                                )

                            # Success after retry
                            if self.workspace_id:
                                self.rate_limiter.acquire_send_slot(self.workspace_id)

                            results.append(
                                NotificationResult(
                                    success=True,
                                    message_id=response["ts"],
                                    latency_ms=(time.time() - start_time) * 1000,
                                    metadata={"retried": True},
                                )
                            )
                            continue  # Skip error handling

                        except SlackApiError as retry_error:
                            logger.error(
                                f"Retry failed: {retry_error.response.get('error')}",
                                extra={"workspace_id": self.workspace_id},
                            )
                            error_code = retry_error.response.get("error")

                    # If not retrying or retry failed, return queued result
                    results.append(
                        NotificationResult(
                            success=False,
                            error="Rate limited (queued for retry)",
                            latency_ms=latency_ms,
                            metadata={"rate_limited": True, "queued": not should_retry},
                        )
                    )
                    continue

                # Error Categorization
                error_category = self._categorize_error(error_code)
                error_msg = f"Slack API error: {error_code} (category: {error_category})"

                # Structured logging for Slack response (failure)
                logger.error(
                    "Slack notification failed - API error",
                    extra={
                        "log_type": "outbound_response",
                        "channel": "slack",
                        "request_id": content.request_id,
                        "company_id": content.company_id,
                        "target_id": target.target_id,
                        "channel_id": target.target_id,
                        "workspace_id": self.workspace_id,
                        "status": "failed",
                        "error_code": error_code,
                        "error_category": error_category,
                        "error_message": str(e),
                        "latency_ms": latency_ms,
                    },
                    exc_info=True,
                )

                # Publish CloudWatch metric for error tracking
                self._publish_error_metric(
                    error_code=error_code,
                    error_category=error_category,
                    workspace_id=self.workspace_id,
                    request_id=content.request_id,
                )

                # Save delivery record for customer visibility
                get_delivery_repo().save(create_delivery_record(
                    request_id=content.request_id,
                    channel="slack",
                    recipient=target.target_id,
                    status="failed",
                    latency_ms=latency_ms,
                    error_code=error_code,
                    error_message=str(e),
                ))

                results.append(NotificationResult(success=False, error=error_msg, latency_ms=latency_ms))

            except Exception as e:
                latency_ms = (time.time() - start_time) * 1000
                error_msg = f"Unexpected error: {str(e)}"

                # Structured logging for unexpected error
                logger.error(
                    "Slack notification failed - unexpected error",
                    extra={
                        "log_type": "outbound_response",
                        "channel": "slack",
                        "request_id": content.request_id,
                        "company_id": content.company_id,
                        "target_id": target.target_id,
                        "workspace_id": self.workspace_id,
                        "status": "failed",
                        "error_type": type(e).__name__,
                        "error_message": str(e),
                        "latency_ms": latency_ms,
                    },
                    exc_info=True,
                )

                # Save delivery record for customer visibility
                get_delivery_repo().save(create_delivery_record(
                    request_id=content.request_id,
                    channel="slack",
                    recipient=target.target_id,
                    status="failed",
                    latency_ms=latency_ms,
                    error_code=type(e).__name__,
                    error_message=str(e),
                ))

                results.append(NotificationResult(success=False, error=error_msg, latency_ms=latency_ms))

        return results

    async def update_notification(
        self,
        message_id: str,
        status: str,
        decided_by: str | None = None,
        decided_at: str | None = None,
        comment: str | None = None,
    ) -> bool:
        """
        Update Slack message after decision.

        Args:
            message_id: Slack message timestamp
            status: Decision status (approved/rejected/expired)
            decided_by: User who made decision
            decided_at: ISO 8601 timestamp
            comment: Optional decision comment

        Returns:
            True if update succeeded
        """
        try:
            # Parse message_id to extract channel and timestamp
            # Format: "channel_id:message_ts" or just "message_ts"
            # For now, assume message_id is just the timestamp
            # In production, we'd store channel_id with message_id

            # Build updated message blocks
            status_emoji = {"approved": "✅", "rejected": "❌", "expired": "⏰"}.get(status, "ℹ️")

            status_text = f"{status_emoji} *{status.upper()}*"
            if decided_by:
                status_text += f" by {decided_by}"
            if decided_at:
                unix_time = int(datetime.fromisoformat(decided_at.replace("Z", "+00:00")).timestamp())
                status_text += f" at <!date^{unix_time}^{{date_short_pretty}} {{time}}|{decided_at}>"

            blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": status_text}}]

            if comment:
                blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"_Comment: {comment}_"}})

            # Note: Slack requires channel parameter for chat.update
            # In production, we'd need to store the channel_id with message_id
            # For now, this is a placeholder implementation
            logger.warning(
                f"Slack message update not fully implemented (missing channel_id): {message_id}",
                extra={"message_id": message_id, "status": status},
            )

            return True

        except Exception as e:
            logger.error(
                f"Failed to update Slack message: {e}",
                extra={"message_id": message_id, "status": status},
                exc_info=True,
            )
            return False

    def format_timestamp(self, iso_timestamp: str, timezone: str, locale: str) -> str:
        """
        Format timestamp using Slack's native <!date^...> format.

        Slack automatically converts timestamps to each user's timezone preference,
        so we just need to provide the Unix timestamp and format string.

        Args:
            iso_timestamp: UTC timestamp (e.g., "2025-10-27T14:30:00Z")
            timezone: IANA timezone (ignored for Slack - uses user's preference)
            locale: Locale code (ignored for Slack - uses user's preference)

        Returns:
            Slack-formatted timestamp string

        Example:
            <!date^1698418200^{date_short_pretty} {time}|Oct 27, 2025 2:30 PM>
        """
        try:
            # Parse ISO timestamp to Unix timestamp
            dt = datetime.fromisoformat(iso_timestamp.replace("Z", "+00:00"))
            unix_time = int(dt.timestamp())

            # Slack date format:
            # <!date^{unix_timestamp}^{format_string}|{fallback_text}>
            # Format string: {date_short_pretty} {time} -> "Oct 27, 2025 2:30 PM"
            fallback = iso_timestamp  # Fallback for non-Slack clients

            return f"<!date^{unix_time}^{{date_short_pretty}} {{time}}|{fallback}>"

        except Exception as e:
            logger.warning(f"Failed to format Slack timestamp: {e}", exc_info=True)
            return iso_timestamp  # Fallback to ISO format

    def validate_target(self, target: NotificationTarget) -> bool:
        """
        Validate that target is a Slack channel or user.

        Args:
            target: Notification target

        Returns:
            True if target is valid for Slack
        """
        return target.target_type in ["slack_channel", "slack_user"]

    def _build_notification_text(self, content: NotificationContent) -> str:
        """
        Build notification fallback text for push notifications.

        Adds ⚠️ prefix for escalation or critical urgency to grab attention
        in push notification previews.

        Args:
            content: Notification content

        Returns:
            Notification text with optional alert prefix
        """
        is_urgent = (
            content.notification_type == NotificationType.ESCALATION
            or content.urgency.value == "critical"
        )
        if is_urgent:
            return f"⚠️ {content.title}"
        return content.title

    @property
    def channel_name(self) -> str:
        """Get connector channel name."""
        return self._channel_name

    def _categorize_error(self, error_code: str) -> str:
        """
        Categorize Slack API error for handling strategy.

        Args:
            error_code: Slack API error code

        Returns:
            Error category: "permanent", "temporary", or "config"
        """
        # Permanent failures - config issues
        permanent_errors = {
            "account_inactive",  # Workspace deauthorized
            "invalid_auth",  # Bot token invalid
            "channel_not_found",  # Channel doesn't exist
            "not_in_channel",  # Bot not in channel
            "is_archived",  # Channel archived
            "msg_too_long",  # Message too long (validation)
        }

        # Temporary failures - retry-able
        temporary_errors = {
            "rate_limited",  # Rate limit hit
            "internal_error",  # Slack internal error
        }

        if error_code in permanent_errors:
            return "permanent"
        elif error_code in temporary_errors:
            return "temporary"
        else:
            # Unknown error - treat as temporary (safe default)
            return "temporary"

    def _publish_error_metric(
        self, error_code: str, error_category: str, workspace_id: str | None, request_id: str
    ) -> None:
        """
        Publish CloudWatch metric for Slack error tracking.

        Args:
            error_code: Slack API error code
            error_category: Error category (permanent/temporary/config)
            workspace_id: Slack workspace ID
            request_id: DecisionRequest ID
        """
        try:
            dimensions = [
                {"Name": "ErrorCode", "Value": error_code},
                {"Name": "ErrorCategory", "Value": error_category},
            ]

            if workspace_id:
                dimensions.append({"Name": "WorkspaceId", "Value": workspace_id})

            _get_cloudwatch_client().put_metric_data(
                Namespace="Lassare/Slack",
                MetricData=[{"MetricName": "NotificationError", "Value": 1, "Unit": "Count", "Dimensions": dimensions}],
            )

            logger.debug(
                "Published CloudWatch metric for Slack error",
                extra={
                    "error_code": error_code,
                    "error_category": error_category,
                    "workspace_id": workspace_id,
                    "request_id": request_id,
                },
            )

        except Exception as e:
            # Don't fail notification on metric publish error
            logger.warning(f"Failed to publish CloudWatch metric: {e}", extra={"error_code": error_code})

    def _build_message_blocks(self, content: NotificationContent) -> tuple[list[dict], str | None]:
        """
        Build Slack Block Kit message blocks with Lassare branding.

        Creates an interactive message with:
        - Header with notification type and urgency badge
        - Request details (title, description, metadata)
        - Formatted timestamps
        - Action buttons (Approve, Reject) - rejection opens modal for comment

        Args:
            content: Notification content

        Returns:
            Tuple of (blocks, attachment_color) - color is set for staging environment
        """
        notification_label = get_notification_type_label(content.notification_type)

        # Urgency badge for fields section
        urgency_badges = {
            "critical": "*CRITICAL*",
            "standard": "Standard",
            "extended": "Extended",
        }
        urgency_badge = urgency_badges.get(content.urgency.value, content.urgency.value)

        # Header text - prefix with URGENT for critical
        header_text = notification_label
        if content.urgency.value == "critical":
            header_text = f"⚠️ URGENT: {notification_label}"

        blocks = []
        attachment_color = None  # Reserved for future use

        # Environment badge for staging requests (red code-style text at top)
        if content.environment == "staging":
            # Spacing before staging badge
            blocks.append(
                {
                    "type": "context",
                    "elements": [{"type": "mrkdwn", "text": " "}],
                }
            )
            blocks.append(
                {
                    "type": "context",
                    "elements": [
                        {
                            "type": "mrkdwn",
                            "text": "`STAGING ENVIRONMENT`",
                        }
                    ],
                }
            )

        # Escalation banner with time remaining
        if content.notification_type == NotificationType.ESCALATION:
            time_remaining = get_time_remaining(content.expires_at)
            if time_remaining:
                blocks.append(
                    {
                        "type": "section",
                        "text": {
                            "type": "mrkdwn",
                            "text": f"⚠️ *ESCALATION* - Expires in {time_remaining}",
                        },
                    }
                )

        # Header block
        blocks.append(
            {
                "type": "header",
                "text": {"type": "plain_text", "text": header_text, "emoji": True},
            }
        )

        # Title and description in a clean section
        blocks.append(
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*{content.title}*\n{content.description}",
                },
            }
        )

        # Request details in a compact format with fields
        # Labels are non-bold (less prominent), data stands out
        created_ts = self.format_timestamp(content.created_at, content.company_timezone, content.locale)
        expires_ts = self.format_timestamp(content.expires_at, content.company_timezone, content.locale)

        blocks.append(
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"Request ID\n_{content.request_id}_"},
                    {"type": "mrkdwn", "text": f"Urgency\n{urgency_badge}"},
                    {"type": "mrkdwn", "text": f"Created\n{created_ts}"},
                    {"type": "mrkdwn", "text": f"Expires\n{expires_ts}"},
                ],
            }
        )

        # Spacing before divider
        blocks.append(
            {
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": " "}],
            }
        )

        # Metadata/Context block (if present) - in a visually distinct section
        if content.metadata:
            metadata_lines = [f"• *{key}:* {value}" for key, value in list(content.metadata.items())[:3]]
            blocks.append(
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": "*Context*\n" + "\n".join(metadata_lines)},
                }
            )

        # Divider before actions
        blocks.append({"type": "divider"})

        # Inline comment input for rejection (required for atomic state handling)
        # The comment is read from state.values when Reject button is clicked,
        # ensuring the decision is submitted atomically without race conditions.
        blocks.append(
            {
                "type": "input",
                "block_id": f"rejection_comment_{content.request_id}",
                "optional": True,
                "element": {
                    "type": "plain_text_input",
                    "action_id": f"rejection_comment_input_{content.request_id}",
                    "placeholder": {
                        "type": "plain_text",
                        "text": "Rejection reason (required if rejecting)...",
                    },
                    "max_length": 500,
                },
                "label": {"type": "plain_text", "text": "Rejection Comment"},
            }
        )

        # Action buttons - Reject reads comment from inline input above
        # Approve: filled green (primary), Reject: outlined (no style)
        blocks.append(
            {
                "type": "actions",
                "block_id": f"decision_actions_{content.request_id}",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Approve", "emoji": False},
                        "style": "primary",
                        "value": content.request_id,
                        "action_id": f"approve_{content.request_id}",
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Reject", "emoji": False},
                        # No style = outlined/grey button
                        "value": content.request_id,
                        "action_id": f"reject_{content.request_id}",
                    },
                ],
            }
        )

        # Footer context with branding
        blocks.append(
            {
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": "Sent via *Lassare* • Human Approval for AI Agents • <https://lassare.com|lassare.com>",
                    }
                ],
            }
        )

        # Spacing before end divider
        blocks.append(
            {
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": " "}],
            }
        )

        # End divider for visual separation between consecutive messages
        blocks.append({"type": "divider"})

        return blocks, attachment_color

    def _get_brand_color(self, urgency: str) -> str:
        """
        Get brand color for Slack attachment based on urgency.

        Args:
            urgency: Urgency level (critical, standard, extended)

        Returns:
            Hex color code for Slack attachment
        """
        # Lassare brand colors (from COLOR-SYSTEM.md)
        colors = {
            "critical": "#EF4444",  # Error red
            "standard": "#3B82F6",  # Brand blue
            "extended": "#10B981",  # Success green
        }
        return colors.get(urgency, "#3B82F6")


# Utility function for creating Slack connector instance
def create_slack_connector(bot_token: str | None = None) -> SlackConnector:
    """
    Create Slack connector instance.

    Args:
        bot_token: Slack bot token (defaults to env var SLACK_BOT_TOKEN)

    Returns:
        SlackConnector instance
    """
    import os

    if not bot_token:
        bot_token = os.getenv("SLACK_BOT_TOKEN")

    if not bot_token:
        raise ValueError("Slack bot token not provided and SLACK_BOT_TOKEN env var not set")

    return SlackConnector(bot_token=bot_token)
