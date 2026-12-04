"""
Notification Worker Lambda

- Notification worker Lambda (SQS consumer, dispatch notifications)
- Error handling and retry logic for notification worker
- X-Ray tracing integration for Lambda functions
- Include policy_id in audit entries
- Ordered delivery with fallback (try primary channel first)
- Webhook channel support
- System approver support
- Phase 22 - Immediate escalation on all-channel-failure

Responsibilities:
- Consume notification messages from SQS queues
- Dispatch notifications to appropriate connectors (Slack, Email, Webhook)
- Handle delivery failures and retry logic
- Emit CloudWatch metrics for delivery tracking
- X-Ray distributed tracing for notification delivery
- Include policy_id in logs and audit trail
- Order channels by priority and fallback to secondary on failure
- Dispatch to webhook channel for system approvers
- Immediate escalation when all channels fail (Person approvers)
"""

import asyncio
import json
import logging
from typing import Any

import os

from src.connectors.base import NotificationContent, NotificationTarget, NotificationType, UrgencyLevel
from src.connectors.email import create_email_connector
from src.connectors.slack import create_slack_connector
from src.connectors.webhook import create_webhook_connector
from src.models.delivery_record import create_delivery_record
from src.repositories.delivery_repo import get_delivery_repo
from src.repositories.request_repo import DecisionRequestRepository, HumanApproverRepository
from src.repositories.settings_repo import CompanySettingsRepository, ProjectSettingsRepository
from src.services.audit_service import AuditService
from src.services.config_service import ConfigService
from src.utils.observability import (
    initialize_xray_tracing,
)

# Constants for delivery failure reasons
FAILURE_REASON_ALL_CHANNELS_FAILED = "all_channels_failed"
FAILURE_REASON_WEBHOOK_ALL_RETRIES_FAILED = "webhook_all_retries_failed"
FAILURE_REASON_ESCALATION_FAILED = "escalation_failed"

# Cache for company email configs (cleared per Lambda invocation)
_company_email_config_cache: dict[str, dict | None] = {}


def _get_company_email_config(company_id: str) -> dict | None:
    """
    Fetch company's custom email domain config from Portal table.

    Returns the default verified domain's from_address if configured,
    otherwise returns None (use default lassare.com).

    Args:
        company_id: Company ID

    Returns:
        Dict with 'from_email' and 'from_name' if custom domain configured,
        None otherwise
    """
    # Check cache first
    if company_id in _company_email_config_cache:
        return _company_email_config_cache[company_id]

    try:
        import boto3
        from boto3.dynamodb.conditions import Key

        # Query Portal table for email domains
        portal_table_name = os.environ.get(
            "PORTAL_TABLE_NAME", f"lassare-portal-{os.environ.get('ENVIRONMENT', 'dev')}"
        )

        dynamodb = boto3.resource("dynamodb")
        table = dynamodb.Table(portal_table_name)

        # Query all email domains for this company
        response = table.query(
            KeyConditionExpression=Key("PK").eq(f"COMPANY#{company_id}")
            & Key("SK").begins_with("EMAIL_DOMAIN#")
        )

        items = response.get("Items", [])

        # Find default verified domain
        for item in items:
            if item.get("isDefault") and item.get("status") == "verified":
                from_prefix = item.get("fromPrefix", "notifications")
                domain = item.get("domain")
                from_email = f"{from_prefix}@{domain}"
                from_name = "Lassare"  # Keep consistent branding

                config = {"from_email": from_email, "from_name": from_name}
                _company_email_config_cache[company_id] = config

                logger.info(
                    f"Using custom email domain for company {company_id}: {from_email}",
                    extra={"company_id": company_id, "from_email": from_email},
                )
                return config

        # No custom domain - cache None to avoid repeated lookups
        _company_email_config_cache[company_id] = None
        return None

    except Exception as e:
        logger.warning(
            f"Failed to fetch custom email config for company {company_id}: {e}",
            extra={"company_id": company_id, "error": str(e)},
        )
        # Cache None to avoid repeated failed lookups
        _company_email_config_cache[company_id] = None
        return None

# Singleton for approver repository
_approver_repo: HumanApproverRepository | None = None


def _get_approver_repo() -> HumanApproverRepository:
    """Get or create singleton HumanApproverRepository."""
    global _approver_repo
    if _approver_repo is None:
        _approver_repo = HumanApproverRepository()
    return _approver_repo


def _update_approver_delivery_status(
    request_id: str,
    approvers: list,
    success: bool,
    tried_channels: list[str],
) -> None:
    """
    Update delivery status for approver channels when delivery fails.

    Only updates on failure - success is implied by default "pending" status
    (approver was notified = delivery worked).

    Args:
        request_id: Decision request ID
        approvers: List of HumanApprover records for this approver
        success: Whether at least one channel succeeded
        tried_channels: List of user_ids that were tried
    """
    # Only update on failure
    if success:
        return

    try:
        repo = _get_approver_repo()

        # Mark all tried channels as failed
        for approver in approvers:
            if approver.user_id in tried_channels:
                channel_type = _get_channel_type_from_user_id(approver.user_id)
                repo.update_delivery_status(
                    request_id=request_id,
                    user_id=approver.user_id,
                    delivery_status="failed",
                    delivery_error=f"delivery_failed:{channel_type}",
                )

        logger.info(
            f"Marked {len(tried_channels)} channels as failed",
            extra={
                "request_id": request_id,
                "tried_channels": tried_channels,
            },
        )

    except Exception as e:
        # Don't fail the whole operation if status update fails
        logger.warning(
            f"Failed to update delivery status: {e}",
            extra={"request_id": request_id, "error": str(e)},
        )

# Configure logging
logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Initialize X-Ray tracing
initialize_xray_tracing(service_name="Lassare-NotificationWorker")


def lambda_handler(event: dict, context: dict) -> dict:
    """
    AWS Lambda handler for SQS notification processing.

    Args:
        event: SQS event with notification messages
        context: Lambda context object

    Returns:
        SQS batch response with success/failure status

    Event Structure:
        {
            "Records": [
                {
                    "messageId": "...",
                    "body": "{...}",
                    "attributes": {...}
                }
            ]
        }

    Response Structure:
        {
            "batchItemFailures": [
                {"itemIdentifier": "message_id"}
            ]
        }
    """
    logger.info(f"Processing {len(event.get('Records', []))} notification messages")

    # Track failed messages for retry
    batch_item_failures = []

    # Initialize services
    company_settings_repo = CompanySettingsRepository()
    project_settings_repo = ProjectSettingsRepository()
    config_service = ConfigService(company_settings_repo, project_settings_repo)

    # Initialize email connector (Slack connectors are created dynamically per workspace)
    email_connector = None

    try:
        email_connector = create_email_connector()
    except Exception as e:
        logger.warning(f"Failed to initialize Email connector: {e}")

    # Initialize request repository for minimal message mode
    request_repo = DecisionRequestRepository()

    # Process each message
    for record in event.get("Records", []):
        message_id = record["messageId"]

        try:
            # Parse message body
            message = json.loads(record["body"])

            request_id = message.get("request_id")
            company_id = message.get("company_id")
            notification_type = message.get("notification_type", "initial")

            # T127a optimization: Check if minimal message format
            optimization_mode = message.get("optimization")
            is_minimal = optimization_mode == "T127a_minimal"

            # Extract policy_id for audit trail
            policy_id = message.get("policy_id")

            if is_minimal:
                # Minimal mode: Fetch DecisionRequest and settings, then fan out to channels
                logger.info(
                    f"Processing minimal notification for request {request_id}",
                    extra={
                        "request_id": request_id,
                        "company_id": company_id,
                        "notification_type": notification_type,
                        "message_id": message_id,
                        "optimization": "T127a_minimal",
                        "policy_id": policy_id,  # Include policy_id in logs
                    },
                )

                # Fetch DecisionRequest from DynamoDB
                decision_request = request_repo.get(request_id, company_id)

                # Resolve channels (use override or fetch from settings)
                channels_override = message.get("channels_override")
                if channels_override:
                    channels = channels_override
                else:
                    # Fetch from company/project settings
                    project_id = message.get("project_id")
                    channels = config_service.get_channels(project_id, company_id)

                # Get timezone for formatting
                timezone_str = config_service.get_timezone(company_id)

                # Build notification content from DecisionRequest
                content = _build_notification_content_from_request(
                    request=decision_request, notification_type=notification_type, timezone_str=timezone_str
                )

                # For escalation/reminder notifications with channels_override, send to those
                # specific targets directly (not to original approvers from HumanApprover records)
                use_direct_channels = (
                    notification_type in ("escalation", "reminder") and channels_override
                )

                if use_direct_channels:
                    # Escalation/reminder: Send directly to the specified channels_override
                    # (e.g., fallback approver for escalation, original approvers for reminder)
                    logger.info(
                        f"Using direct channels for {notification_type}",
                        extra={"request_id": request_id, "channels": channels},
                    )
                    # Fall through to legacy fan-out to channels below
                    has_priority_info = False
                    approvers_list = []
                else:
                    # Check if we should use ordered delivery with fallback
                    # Ordered delivery is used when HumanApprover records have approver_id set
                    from src.repositories.request_repo import HumanApproverRepository
                    approver_repo_check = HumanApproverRepository()
                    approvers_list = approver_repo_check.get_by_request(request_id)

                    # Check if any approver has approver_id (indicating Portal policy routing with priority)
                    has_priority_info = any(
                        getattr(a, 'approver_id', None) for a in approvers_list
                    )

                if has_priority_info and approvers_list:
                    # Use ordered delivery with fallback per approver
                    # Pass project_id for webhook dispatch support
                    project_id = message.get("project_id")
                    logger.info(
                        f"Using ordered delivery with fallback for request {request_id}",
                        extra={"request_id": request_id, "approver_count": len(approvers_list)},
                    )
                    # Collect ALL user_ids from approvers for notification_channels display
                    # (we want to show all intended approvers, not just successful ones)
                    all_user_ids = [a.user_id for a in approvers_list if a.user_id]

                    approver_results, successful_user_ids = asyncio.run(
                        _dispatch_with_ordered_fallback(
                            approvers=approvers_list,
                            content=content,
                            company_id=company_id,
                            request_id=request_id,
                            email_connector=email_connector,
                            project_id=project_id,
                        )
                    )
                    # Update notification_channels with ALL intended approvers (for UI display)
                    # Delivery history shows actual success/failure status
                    if all_user_ids:
                        _update_notification_channels(request_repo, request_id, company_id, all_user_ids)

                    # Handle success/failure and continue to next record
                    if any(approver_results.values()):
                        logger.info(
                            f"Successfully notified approvers for request {request_id}",
                            extra={"request_id": request_id, "successful_user_ids": successful_user_ids},
                        )
                    else:
                        # All channels failed - trigger immediate escalation
                        logger.error(
                            f"All channels failed for request {request_id}, triggering immediate escalation",
                            extra={"request_id": request_id},
                        )
                        project_id = message.get("project_id")
                        _trigger_immediate_escalation(
                            request_id=request_id,
                            company_id=company_id,
                            project_id=project_id,
                            failure_reason=FAILURE_REASON_ALL_CHANNELS_FAILED,
                            policy_id=policy_id,
                        )
                        # Don't retry via SQS - escalation handles the failure
                    continue
                else:
                    # Legacy: Fan out to all channels (no priority info)
                    channel_results = {}  # channel -> bool
                    project_id = message.get("project_id")

                    for channel in channels:
                        # For escalation/reminder, channels are prefixed (email:xxx, slack_user:xxx)
                        # Use _dispatch_to_single_target which handles these formats
                        if use_direct_channels:
                            channel_success = asyncio.run(
                                _dispatch_to_single_target(
                                    user_id=channel,
                                    content=content,
                                    company_id=company_id,
                                    email_connector=email_connector,
                                    project_id=project_id,
                                )
                            )
                        else:
                            # Normal initial notification: channel is "slack" or "email"
                            channel_success = asyncio.run(
                                _dispatch_notification(
                                    channel=channel,
                                    content=content,
                                    company_id=company_id,
                                    request_id=request_id,
                                    email_connector=email_connector,
                                )
                            )
                        channel_results[channel] = channel_success

                        if not channel_success:
                            logger.warning(
                                f"Failed to dispatch to {channel} for request {request_id}",
                                extra={"request_id": request_id, "channel": channel},
                            )
                            # Continue to other channels - don't break!

                # Determine overall success:
                # - If ANY channel succeeded, don't retry (prevents duplicate notifications)
                # - If ALL channels failed, mark for retry
                # This avoids the bug where email succeeds, Slack fails, and SQS retry
                # causes duplicate emails
                any_succeeded = any(channel_results.values())
                all_succeeded = all(channel_results.values())

                if not any_succeeded:
                    # All channels failed - trigger immediate escalation
                    logger.error(
                        f"All channels failed for request {request_id}, triggering immediate escalation",
                        extra={
                            "request_id": request_id,
                            "channels": channels,
                            "results": channel_results,
                        },
                    )
                    _trigger_immediate_escalation(
                        request_id=request_id,
                        company_id=company_id,
                        project_id=project_id,
                        failure_reason=FAILURE_REASON_ALL_CHANNELS_FAILED,
                        policy_id=policy_id,
                    )
                    # Don't retry via SQS - escalation handles the failure
                elif all_succeeded:
                    logger.info(
                        f"Successfully dispatched to all channels for request {request_id}",
                        extra={
                            "request_id": request_id,
                            "channels": channels,
                            "policy_id": policy_id,  # Include policy_id in success logs
                        },
                    )
                    # Record notification channels on the request for history display
                    # Prefix escalation channels for UI distinction
                    _update_notification_channels(
                        request_repo, request_id, company_id, channels,
                        is_escalation=(notification_type == "escalation")
                    )
                else:
                    # Partial success - log which channels failed but don't retry
                    # (to avoid duplicate notifications on successful channels)
                    failed_channels = [ch for ch, ok in channel_results.items() if not ok]
                    successful_channels = [ch for ch, ok in channel_results.items() if ok]
                    logger.warning(
                        f"Partial success for request {request_id}: some channels failed",
                        extra={
                            "request_id": request_id,
                            "failed_channels": failed_channels,
                            "successful_channels": successful_channels,
                            "policy_id": policy_id,
                        },
                    )
                    # Record ALL attempted channels on the request for history display
                    # This ensures approvers show in UI even if delivery failed
                    # (delivery status is shown in delivery history)
                    _update_notification_channels(
                        request_repo, request_id, company_id, channels,
                        is_escalation=(notification_type == "escalation")
                    )

            else:
                # Legacy mode: Pre-formatted content (backward compatibility)
                channel = message.get("channel")
                content_data = message.get("content", {})

                logger.info(
                    f"Processing legacy notification for request {request_id} via {channel}",
                    extra={
                        "request_id": request_id,
                        "company_id": company_id,
                        "channel": channel,
                        "notification_type": notification_type,
                        "message_id": message_id,
                    },
                )

                # Build NotificationContent from pre-formatted data
                content = _build_notification_content(content_data, notification_type, company_id)

                # Dispatch to single channel
                success = asyncio.run(
                    _dispatch_notification(
                        channel=channel,
                        content=content,
                        company_id=company_id,
                        request_id=request_id,
                        email_connector=email_connector,
                    )
                )

                if not success:
                    # Mark for retry
                    batch_item_failures.append({"itemIdentifier": message_id})
                    logger.warning(
                        f"Failed to dispatch notification for request {request_id}",
                        extra={"request_id": request_id, "message_id": message_id},
                    )
                else:
                    logger.info(
                        f"Successfully dispatched notification for request {request_id}",
                        extra={"request_id": request_id, "message_id": message_id},
                    )

        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse message body: {e}", extra={"message_id": message_id}, exc_info=True)
            # Don't retry malformed messages
            continue

        except Exception as e:
            logger.error(f"Unexpected error processing message: {e}", extra={"message_id": message_id}, exc_info=True)
            # Mark for retry
            batch_item_failures.append({"itemIdentifier": message_id})

    logger.info(
        f"Batch processing complete: {len(event['Records']) - len(batch_item_failures)} succeeded, {len(batch_item_failures)} failed"
    )

    # Return batch response
    # Failed messages will be retried by SQS
    return {"batchItemFailures": batch_item_failures}


def _build_notification_content(
    content_data: dict[str, Any], notification_type: str, company_id: str
) -> NotificationContent:
    """
    Build NotificationContent from message data (legacy format).

    Args:
        content_data: Content data from message
        notification_type: Type of notification
        company_id: Company ID for multi-tenancy context

    Returns:
        NotificationContent instance
    """
    return NotificationContent(
        request_id=content_data["request_id"],
        company_id=company_id,
        title=content_data["title"],
        description=content_data["description"],
        metadata=content_data.get("metadata", {}),
        urgency=UrgencyLevel(content_data.get("urgency", "standard")),
        notification_type=NotificationType(notification_type),
        created_at=content_data["created_at"],
        expires_at=content_data["expires_at"],
        company_timezone=content_data.get("timezone", "UTC"),
        locale=content_data.get("locale", "en-US"),
        callback_url=content_data.get("callback_url"),
        context_payload=content_data.get("context_payload"),
    )


def _build_notification_content_from_request(request, notification_type: str, timezone_str: str) -> NotificationContent:
    """
    Build NotificationContent from DecisionRequest.

    Args:
        request: DecisionRequest from DynamoDB
        notification_type: Type of notification
        timezone_str: Company timezone for formatting

    Returns:
        NotificationContent instance
    """
    return NotificationContent(
        request_id=request.request_id,
        company_id=request.company_id,
        title=request.title or "Decision Request",
        description=request.description or "A decision is required",
        metadata={},  # DecisionRequest uses context_payload, not metadata
        urgency=UrgencyLevel(request.urgency if hasattr(request, "urgency") else "standard"),
        notification_type=NotificationType(notification_type),
        created_at=request.created_at,
        expires_at=request.expires_at,
        company_timezone=timezone_str,
        locale="en-US",  # TODO: Fetch from company settings if needed
        callback_url=request.callback_url if hasattr(request, "callback_url") else None,
        context_payload=request.context_payload if hasattr(request, "context_payload") else None,
        environment=request.environment if hasattr(request, "environment") else None,
        project_name=request.project_name if hasattr(request, "project_name") else None,
    )


async def _dispatch_notification(
    channel: str, content: NotificationContent, company_id: str, request_id: str, email_connector
) -> bool:
    """
    Dispatch notification to appropriate channel connector.

    Args:
        channel: Channel name (slack/email)
        content: Notification content
        company_id: Company ID for multi-tenancy
        request_id: Decision request ID
        email_connector: Email connector instance

    Returns:
        True if dispatch succeeded, False otherwise
    """
    try:
        # Determine connector
        connector = None
        targets = []

        if channel == "slack":
            # For Slack, we need to dynamically create connector per workspace
            # Get Slack targets from HumanApprover records
            try:
                import boto3

                from src.repositories.request_repo import HumanApproverRepository
                from src.repositories.slack_repo import SlackWorkspaceAuthRepository

                approver_repo = HumanApproverRepository()
                slack_repo = SlackWorkspaceAuthRepository()
                secrets_client = boto3.client("secretsmanager")

                approvers = approver_repo.get_by_request(request_id)

                # Extract Slack targets (channels or user IDs) from approvers
                # Slack channels: "slack:C1234567890" (channel posts)
                # Slack DMs: "slack_user:U1234567890" (direct messages - preferred for notifications)
                # Note: DMs provide better notification delivery (push notifications)
                slack_targets = []
                for approver in approvers:
                    if approver.user_id.startswith("slack:"):
                        # Extract channel ID after "slack:" prefix
                        target_id = approver.user_id[6:]  # Remove "slack:" prefix
                        slack_targets.append(target_id)
                    elif approver.user_id.startswith("slack_user:"):
                        # Extract user ID after "slack_user:" prefix for DM delivery
                        target_id = approver.user_id[11:]  # Remove "slack_user:" prefix
                        slack_targets.append(target_id)

                if not slack_targets:
                    logger.error(f"No Slack targets (channels or users) found for request {request_id}")
                    return False

                # Get workspace auth for the company
                # Note: For now, we assume one workspace per company
                # In the future, we may need to map channels to specific workspaces
                workspace_auth = slack_repo.get_by_company(company_id)

                if not workspace_auth:
                    logger.error(f"No Slack workspace found for company {company_id}")
                    return False

                if not workspace_auth.is_active():
                    logger.warning(
                        f"Slack workspace {workspace_auth.workspace_id} is deauthorized for company {company_id}"
                    )
                    return False

                # Get bot token from Secrets Manager
                response = secrets_client.get_secret_value(SecretId=workspace_auth.bot_token_arn)
                import json as json_lib

                secret_data = json_lib.loads(response["SecretString"])
                bot_token = secret_data.get("bot_token")

                if not bot_token:
                    logger.error(f"Bot token not found in secret {workspace_auth.bot_token_arn}")
                    return False

                # Create Slack connector dynamically for this workspace
                connector = create_slack_connector(bot_token=bot_token)

                # Build targets list (channels or user DMs)
                # Note: Slack API treats channels and user IDs the same in chat.postMessage
                # - Channel ID (C123...) → Posts to channel
                # - User ID (U123...) → Sends DM to user
                targets = [
                    NotificationTarget(
                        target_type="slack_channel",  # Type is "slack_channel" for both (API compatibility)
                        target_id=target_id,
                    )
                    for target_id in slack_targets
                ]

                logger.info(
                    f"Sending Slack notification to {len(targets)} targets (channels/DMs) in workspace {workspace_auth.workspace_id}"
                )

            except Exception as e:
                logger.error(f"Failed to initialize Slack connector for request {request_id}: {e}", exc_info=True)
                return False

        elif channel == "email":
            # Create email connector dynamically with company's custom domain (if configured)
            email_config = _get_company_email_config(company_id)
            if email_config:
                connector = create_email_connector(
                    from_email=email_config["from_email"],
                    from_name=email_config["from_name"],
                )
            elif email_connector:
                connector = email_connector
            else:
                # Fallback: create default connector
                connector = create_email_connector()

            # Fetch recipients from HumanApprover records
            try:
                from src.repositories.request_repo import HumanApproverRepository

                approver_repo = HumanApproverRepository()
                approvers = approver_repo.get_by_request(content.request_id)

                # Extract email addresses from approvers
                targets = []
                for approver in approvers:
                    # user_id can be an email or slack user ID
                    # For email channel, only use email addresses
                    if "@" in approver.user_id:
                        targets.append(NotificationTarget(target_type="email", target_id=approver.user_id))

                if not targets:
                    logger.error(f"No email recipients found for request {content.request_id}")
                    return False

                logger.info(f"Sending to {len(targets)} recipients: {[t.target_id for t in targets]}")

            except Exception as e:
                logger.error(f"Failed to fetch recipients for request {content.request_id}: {e}")
                return False

        else:
            logger.error(f"Unsupported channel: {channel}")
            return False

        # Dispatch notification
        results = await connector.send_notification(content, targets)

        # Check if all dispatches succeeded
        all_succeeded = all(result.success for result in results)

        if not all_succeeded:
            failed_results = [r for r in results if not r.success]
            logger.warning(
                f"Some notification deliveries failed: {len(failed_results)}/{len(results)}",
                extra={
                    "request_id": content.request_id,
                    "channel": channel,
                    "failures": [r.error for r in failed_results],
                },
            )

        return all_succeeded

    except Exception as e:
        logger.error(
            f"Failed to dispatch notification: {e}",
            extra={"request_id": content.request_id, "channel": channel},
            exc_info=True,
        )
        return False


def _update_notification_channels(
    request_repo: DecisionRequestRepository,
    request_id: str,
    company_id: str,
    channels: list[str],
    is_escalation: bool = False,
) -> None:
    """
    Update the request's notification_channels field to record which channels were used.

    This APPENDS to existing channels (for escalation/reminder) so all approvers
    who received notifications are recorded for the Portal history display.

    Args:
        request_repo: DecisionRequestRepository instance
        request_id: Request ID to update
        company_id: Company ID for tenant isolation
        channels: List of channels that received notifications
        is_escalation: If True, prefix channels with "escalation:" for UI distinction
    """
    try:
        # Get existing channels to append to (for escalation/reminder)
        request = request_repo.get(request_id, company_id)
        existing_channels = request.notification_channels or []

        # Combine and deduplicate, preserving order
        combined_channels = list(existing_channels)
        for ch in channels:
            # Prefix escalation channels for UI distinction
            prefixed_ch = f"escalation:{ch}" if is_escalation else ch
            if prefixed_ch not in combined_channels:
                combined_channels.append(prefixed_ch)

        # Update the request with combined notification_channels
        request_repo.update(
            request_id=request_id,
            company_id=company_id,
            updates={"notification_channels": combined_channels},
        )
        logger.debug(
            f"Updated notification_channels for request {request_id}",
            extra={"request_id": request_id, "channels": combined_channels},
        )
    except Exception as e:
        # Don't fail the notification if this update fails
        logger.warning(
            f"Failed to update notification_channels for request {request_id}: {e}",
            extra={"request_id": request_id, "channels": channels},
        )


def _group_approvers_by_id(approvers: list) -> dict[str, list]:
    """
    Group HumanApprover records by approver_id for ordered delivery.

    Approvers without an approver_id are grouped under a synthetic key based on user_id.
    Within each group, records are sorted with is_primary=True first.

    Args:
        approvers: List of HumanApprover records

    Returns:
        Dictionary mapping approver_id to list of HumanApprover records, sorted by priority
    """
    from collections import defaultdict

    groups: dict[str, list] = defaultdict(list)

    for approver in approvers:
        # Use approver_id if available, otherwise create a synthetic key from user_id
        key = approver.approver_id or f"_user_{approver.user_id}"
        groups[key].append(approver)

    # Sort each group by is_primary (True first)
    for key in groups:
        groups[key].sort(key=lambda a: (not getattr(a, "is_primary", False)))

    return dict(groups)


def _get_channel_type_from_user_id(user_id: str) -> str:
    """
    Determine channel type from user_id format.
    Added Teams channel types.

    Args:
        user_id: User identifier (email, slack, teams, or webhook prefixed)

    Returns:
        Channel type string: 'email', 'slack_user', 'slack_channel',
        'teams_user', 'teams_channel', or 'webhook'
    """
    if user_id.startswith("slack_user:"):
        return "slack_user"
    elif user_id.startswith("slack:"):
        return "slack_channel"
    elif user_id.startswith("teams_user:"):
        return "teams_user"
    elif user_id.startswith("teams_channel:"):
        return "teams_channel"
    elif user_id.startswith("webhook:"):
        return "webhook"
    elif "@" in user_id:
        return "email"
    return "unknown"


async def _dispatch_to_webhook(
    webhook_id: str,
    content: NotificationContent,
    company_id: str,
    project_id: str,
) -> bool:
    """
    Dispatch notification to a webhook (for system approvers).

    Args:
        webhook_id: Webhook ID from system approver
        content: Notification content
        company_id: Company ID
        project_id: Project ID

    Returns:
        True if dispatch succeeded, False otherwise
    """
    import os

    import boto3

    logger.info(
        "_dispatch_to_webhook called",
        extra={"webhook_id": webhook_id, "company_id": company_id, "project_id": project_id},
    )

    try:
        # Fetch webhook config from Portal table
        portal_table_name = os.environ.get(
            "PORTAL_TABLE_NAME", f"lassare-portal-{os.environ.get('ENVIRONMENT', 'dev')}"
        )

        dynamodb = boto3.resource("dynamodb")
        table = dynamodb.Table(portal_table_name)

        # Webhooks are now company-level (not project-level)
        response = table.get_item(
            Key={
                "PK": f"COMPANY#{company_id}",
                "SK": f"WEBHOOK#{webhook_id}",
            }
        )

        webhook = response.get("Item")
        logger.info(
            "Webhook lookup result",
            extra={"webhook_id": webhook_id, "found": webhook is not None, "table": portal_table_name},
        )
        if not webhook:
            logger.error(
                f"Webhook {webhook_id} not found for company {company_id}",
                extra={"webhook_id": webhook_id, "company_id": company_id},
            )
            return False

        # Check if webhook is enabled and circuit breaker is closed
        if not webhook.get("enabled", True):
            logger.warning(
                f"Webhook {webhook_id} is disabled",
                extra={"webhook_id": webhook_id},
            )
            return False

        if webhook.get("circuit_breaker_open", False):
            logger.warning(
                f"Webhook {webhook_id} circuit breaker is open, skipping",
                extra={"webhook_id": webhook_id},
            )
            # Save delivery record for visibility in Portal
            get_delivery_repo().save(create_delivery_record(
                request_id=content.request_id,
                channel="webhook",
                recipient=webhook_id,
                status="failed",
                error_code="CIRCUIT_BREAKER_OPEN",
                error_message="Circuit breaker is open - webhook temporarily disabled due to previous failures",
                project_id=project_id,  # Include project_id for delivery log visibility
            ))
            # Mark request as delivery_blocked
            _mark_delivery_blocked(content.request_id, company_id, "circuit_breaker_open")
            return False

        # Create webhook connector and deliver using outbound_auth_value for HMAC signing
        webhook_secret = webhook.get("outbound_auth_value")
        if not webhook_secret:
            logger.error(
                f"Webhook {webhook_id} has no outbound_auth_value configured for signing",
                extra={"webhook_id": webhook_id, "webhook_keys": list(webhook.keys())},
            )
            return False

        connector = create_webhook_connector(
            webhook_url=webhook["url"],
            webhook_secret=webhook_secret,
            webhook_id=webhook_id,
            company_id=company_id,
            project_id=project_id,
            payload_template=webhook.get("payload_template"),
        )

        # Create a dummy target (webhook URL is the actual target)
        target = NotificationTarget(
            target_type="webhook",
            target_id=webhook_id,
        )

        results = await connector.send_notification(content, [target])

        # Check result
        success = all(r.success for r in results)

        # Log webhook delivery as audit entry
        audit_service = AuditService()

        # Get first result for audit logging details
        result = results[0] if results else None
        latency_ms = int(result.latency_ms) if result and result.latency_ms else None
        error_message = result.error if result and not result.success else None

        # Redact webhook URL for audit (keep only host for identification)
        try:
            from urllib.parse import urlparse
            parsed = urlparse(webhook["url"])
            redacted_url = f"{parsed.scheme}://{parsed.netloc}/***"
        except Exception:
            redacted_url = "***"

        audit_service.log_notification_sent(
            request_id=content.request_id,
            company_id=company_id,
            project_id=project_id,
            channel="webhook",
            recipient=redacted_url,
            status="sent" if success else "failed",
            response_code=None,  # HTTP code handled by WebhookConnector circuit breaker
            latency_ms=latency_ms,
            error_message=error_message,
        )

        if success:
            logger.info(
                f"Successfully delivered to webhook {webhook_id}",
                extra={
                    "webhook_id": webhook_id,
                    "request_id": content.request_id,
                },
            )
        else:
            errors = [r.error for r in results if r.error]
            logger.warning(
                f"Webhook delivery failed for {webhook_id}: {errors}",
                extra={
                    "webhook_id": webhook_id,
                    "request_id": content.request_id,
                    "errors": errors,
                },
            )

        return success

    except Exception as e:
        logger.error(
            f"Failed to dispatch to webhook {webhook_id}: {e}",
            extra={"webhook_id": webhook_id},
            exc_info=True,
        )
        return False


async def _dispatch_to_single_target(
    user_id: str,
    content: NotificationContent,
    company_id: str,
    email_connector,
    project_id: str | None = None,
) -> bool:
    """
    Dispatch notification to a single target (user_id).
    Added webhook support for system approvers.

    Args:
        user_id: Target identifier (email, slack:xxx, slack_user:xxx, or webhook:xxx)
        content: Notification content
        company_id: Company ID
        email_connector: Email connector instance
        project_id: Project ID (required for webhook dispatch)

    Returns:
        True if dispatch succeeded, False otherwise
    """
    channel_type = _get_channel_type_from_user_id(user_id)

    try:
        # Handle webhook channel (for system approvers)
        # After all retries fail, immediate escalation is triggered by the caller
        if channel_type == "webhook":
            webhook_id = user_id[8:]  # Remove "webhook:" prefix
            logger.info(
                "Dispatching to webhook channel (System Approver)",
                extra={"user_id": user_id, "webhook_id": webhook_id, "project_id": project_id, "company_id": company_id},
            )
            if not project_id:
                logger.error(f"project_id required for webhook dispatch: {user_id}")
                return False
            result = await _dispatch_to_webhook(webhook_id, content, company_id, project_id)
            logger.info(f"Webhook dispatch result: {result}", extra={"webhook_id": webhook_id})
            # If webhook fails (after all 4 retries in WebhookConnector), caller triggers escalation
            return result

        if channel_type == "email":
            # Create email connector dynamically with company's custom domain (if configured)
            email_config = _get_company_email_config(company_id)
            if email_config:
                connector = create_email_connector(
                    from_email=email_config["from_email"],
                    from_name=email_config["from_name"],
                )
            elif email_connector:
                connector = email_connector
            else:
                connector = create_email_connector()

            target = NotificationTarget(target_type="email", target_id=user_id)
            results = await connector.send_notification(content, [target])
            return all(r.success for r in results)

        elif channel_type in ("slack_user", "slack_channel"):
            # Extract the actual Slack ID
            if channel_type == "slack_user":
                slack_id = user_id[11:]  # Remove "slack_user:" prefix
            else:
                slack_id = user_id[6:]  # Remove "slack:" prefix

            import boto3

            from src.repositories.slack_repo import SlackWorkspaceAuthRepository

            slack_repo = SlackWorkspaceAuthRepository()
            secrets_client = boto3.client("secretsmanager")

            workspace_auth = slack_repo.get_by_company(company_id)
            if not workspace_auth or not workspace_auth.is_active():
                logger.warning(f"No active Slack workspace for company {company_id}")
                return False

            response = secrets_client.get_secret_value(SecretId=workspace_auth.bot_token_arn)
            import json as json_lib
            secret_data = json_lib.loads(response["SecretString"])
            bot_token = secret_data.get("bot_token")

            if not bot_token:
                logger.error(f"Bot token not found for workspace {workspace_auth.workspace_id}")
                return False

            connector = create_slack_connector(bot_token=bot_token)
            target = NotificationTarget(target_type="slack_channel", target_id=slack_id)
            return await connector.send_notification(content, [target])

        elif channel_type in ("teams_user", "teams_channel"):
            # Handle Teams channels
            # Extract the actual Teams ID
            if channel_type == "teams_user":
                teams_id = user_id[11:]  # Remove "teams_user:" prefix
            else:
                teams_id = user_id[14:]  # Remove "teams_channel:" prefix

            from src.connectors.teams import create_teams_connector

            # Create Teams connector (fetches auth from Portal table)
            connector = await create_teams_connector(company_id)
            if not connector:
                logger.warning(f"No active Teams workspace for company {company_id}")
                return False

            target = NotificationTarget(target_type=channel_type, target_id=teams_id)
            results = await connector.send_notification(content, [target])

            # Log Teams delivery as audit entry
            # (Delivery record is saved inside the connector for consistency)
            return all(r.success for r in results) if results else False

        else:
            logger.warning(f"Unknown channel type for user_id: {user_id}")
            return False

    except Exception as e:
        logger.error(f"Failed to dispatch to {user_id}: {e}", exc_info=True)
        return False


async def _dispatch_with_ordered_fallback(
    approvers: list,
    content: NotificationContent,
    company_id: str,
    request_id: str,
    email_connector,
    project_id: str | None = None,
) -> tuple[dict[str, bool], list[str]]:
    """
    Dispatch notifications with ordered fallback per approver.
    Added project_id for webhook dispatch support.

    For each approver (grouped by approver_id):
    1. Try primary channel first
    2. If primary fails, try secondary channels in order
    3. Stop for that approver once one channel succeeds

    Args:
        approvers: List of HumanApprover records (with is_primary and approver_id)
        content: Notification content
        company_id: Company ID
        request_id: Request ID for logging
        email_connector: Email connector instance
        project_id: Project ID (required for webhook dispatch)

    Returns:
        Tuple of:
        - Dict mapping approver_id to success status (True if any channel succeeded)
        - List of successful user_ids (e.g., ["email:user@example.com", "slack:U123"])
    """
    # Group approvers by approver_id, sorted by is_primary
    groups = _group_approvers_by_id(approvers)

    results = {}
    successful_user_ids = []

    for approver_id, approver_channels in groups.items():
        approver_success = False
        tried_channels = []

        for approver in approver_channels:
            user_id = approver.user_id
            is_primary = getattr(approver, "is_primary", False)
            channel_type = _get_channel_type_from_user_id(user_id)
            tried_channels.append(user_id)

            logger.info(
                f"Trying {'primary' if is_primary else 'fallback'} channel ({channel_type}) for approver {approver_id}",
                extra={
                    "request_id": request_id,
                    "approver_id": approver_id,
                    "channel": channel_type,
                    "user_id": user_id,
                    "is_primary": is_primary,
                },
            )

            success = await _dispatch_to_single_target(
                user_id=user_id,
                content=content,
                company_id=company_id,
                email_connector=email_connector,
                project_id=project_id,
            )

            if success:
                approver_success = True
                successful_user_ids.append(user_id)
                logger.info(
                    f"Successfully notified approver {approver_id} via {channel_type}",
                    extra={
                        "request_id": request_id,
                        "approver_id": approver_id,
                        "channel": channel_type,
                        "user_id": user_id,
                        "is_primary": is_primary,
                    },
                )
                break  # Stop trying other channels for this approver
            else:
                logger.warning(
                    f"Failed to notify via {channel_type}, will try fallback",
                    extra={
                        "request_id": request_id,
                        "approver_id": approver_id,
                        "channel": channel_type,
                        "user_id": user_id,
                    },
                )

        if not approver_success:
            # Convert tried_channels to channel types for logging
            tried_channel_types = [_get_channel_type_from_user_id(ch) for ch in tried_channels]
            logger.error(
                f"All channels failed for approver {approver_id}",
                extra={
                    "request_id": request_id,
                    "approver_id": approver_id,
                    "tried_channels": tried_channel_types,
                },
            )

        results[approver_id] = approver_success

        # Update delivery status for each channel tried
        _update_approver_delivery_status(
            request_id=request_id,
            approvers=approver_channels,
            success=approver_success,
            tried_channels=tried_channels,
        )

    return results, successful_user_ids


def _mark_delivery_blocked(
    request_id: str,
    company_id: str,
    reason: str = "circuit_breaker_open",
) -> None:
    """
    Mark a request as delivery_blocked when circuit breaker is OPEN.

    This allows admins to see which requests are blocked and retry them
    after resetting the circuit breaker.

    Args:
        request_id: Decision request ID
        company_id: Company ID
        reason: Reason for blocking (e.g., "circuit_breaker_open")
    """
    try:
        from src.repositories.request_repo import DecisionRequestRepository

        logger.info(
            f"Marking request {request_id} as delivery_blocked",
            extra={"request_id": request_id, "company_id": company_id, "reason": reason},
        )

        request_repo = DecisionRequestRepository()
        request_repo.update(
            request_id=request_id,
            company_id=company_id,
            updates={
                "delivery_blocked": True,
                "failure_reason": reason,
            },
        )

    except Exception as e:
        logger.warning(
            f"Failed to mark request {request_id} as delivery_blocked: {e}",
            extra={"request_id": request_id, "error": str(e)},
        )
        # Don't fail the whole operation if marking fails


def _trigger_immediate_escalation(
    request_id: str,
    company_id: str,
    project_id: str,
    failure_reason: str,
    policy_id: str | None = None,
) -> bool:
    """
    Trigger immediate escalation when all delivery channels fail.

    Instead of waiting for timeout, immediately trigger
    escalation if all notification channels have failed. This provides faster
    fallback to escalation approvers.

    Args:
        request_id: Decision request ID
        company_id: Company ID
        project_id: Project ID
        failure_reason: Reason for failure (all_channels_failed, webhook_all_retries_failed)
        policy_id: Optional policy ID for audit logging

    Returns:
        True if escalation was triggered successfully or no escalation configured,
        False if escalation was attempted but failed
    """
    try:
        from src.repositories.request_repo import DecisionRequestRepository
        from src.repositories.settings_repo import CompanySettingsRepository, ProjectSettingsRepository
        from src.services.config_service import ConfigService
        from src.services.escalation_service import EscalationService
        from src.services.notification_service import NotificationService

        logger.info(
            f"Triggering immediate escalation for request {request_id}",
            extra={
                "request_id": request_id,
                "company_id": company_id,
                "project_id": project_id,
                "failure_reason": failure_reason,
                "policy_id": policy_id,
            },
        )

        # Initialize services
        request_repo = DecisionRequestRepository()
        company_settings_repo = CompanySettingsRepository()
        project_settings_repo = ProjectSettingsRepository()
        config_service = ConfigService(company_settings_repo, project_settings_repo)

        # Fetch the request
        request = request_repo.get(request_id, company_id)
        if not request:
            logger.error(f"Request {request_id} not found")
            return False

        # Check if escalation is already sent
        if request.escalation_sent:
            logger.info(f"Escalation already sent for request {request_id}")
            return True

        # Check if escalation is configured (has fallback_approver or escalation policy)
        secondary_approver = config_service.resolve_secondary_approver(
            project_id=project_id,
            company_id=company_id,
            request_level_fallback=request.fallback_approver,
        )

        if not secondary_approver:
            # No escalation configured - mark request as delivery_blocked so admin can retry
            logger.warning(
                f"No escalation configured for request {request_id}, marking as delivery_blocked",
                extra={"request_id": request_id, "failure_reason": failure_reason},
            )
            _mark_delivery_blocked(request_id, company_id, failure_reason)
            return True  # No escalation to trigger, but handled correctly

        # Trigger escalation
        notification_service = NotificationService(config_service=config_service)
        escalation_service = EscalationService(
            config_service=config_service,
            notification_service=notification_service,
        )

        success = escalation_service.escalate_to_secondary(request)

        if success:
            logger.info(
                f"Immediate escalation successful for request {request_id}",
                extra={"request_id": request_id, "escalated_to": secondary_approver.to_string()},
            )
        else:
            logger.error(
                f"Immediate escalation failed for request {request_id}",
                extra={"request_id": request_id, "failure_reason": failure_reason},
            )
            # Mark request as delivery_blocked so admin can retry
            _mark_delivery_blocked(request_id, company_id, FAILURE_REASON_ESCALATION_FAILED)

        return success

    except Exception as e:
        logger.error(
            f"Error triggering immediate escalation for request {request_id}: {e}",
            extra={"request_id": request_id},
            exc_info=True,
        )
        return False


# Export handler for Lambda
__all__ = ["lambda_handler"]
