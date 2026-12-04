"""
Slack Message Service

Handles updating Slack messages when decisions are made or requests expire.
Queries DeliveryRecords and updates all Slack notifications for a request.

Update Slack messages when request expires or is decided.
"""

import json
import logging
from typing import Literal

import boto3
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from src.repositories.delivery_repo import get_delivery_repo
from src.repositories.slack_repo import SlackWorkspaceAuthRepository

logger = logging.getLogger(__name__)


def update_all_slack_messages(
    request_id: str,
    company_id: str,
    status: Literal["approved", "rejected", "expired", "decided", "cancelled"],
    title: str | None = None,
    decided_by: str | None = None,
    comment: str | None = None,
    environment: str | None = None,
) -> int:
    """
    Update all Slack messages for a request with the decision status.

    Queries DeliveryRecords for Slack notifications and updates each message
    to show the final status (approved/rejected/expired/decided/cancelled).

    Called when request is decided via any channel or expires.

    Args:
        request_id: Decision request ID
        company_id: Company ID for workspace lookup
        status: Final status to display
        title: Request title (optional, for display)
        decided_by: User who made decision (optional)
        comment: Decision comment (optional)
        environment: Environment (staging/production) for badge display

    Returns:
        Number of messages successfully updated
    """
    # Get all delivery records for this request
    delivery_repo = get_delivery_repo()
    records = delivery_repo.get_by_request(request_id)

    # Filter to Slack records with successful delivery
    slack_records = [
        r for r in records
        if r.channel == "slack" and r.status == "sent" and r.message_id
    ]

    if not slack_records:
        logger.debug(
            f"No Slack messages to update for request {request_id}",
            extra={"request_id": request_id},
        )
        return 0

    # Log details of each record for debugging
    for idx, r in enumerate(slack_records):
        logger.info(
            f"Slack record {idx+1}: channel={r.recipient}, ts={r.message_id}",
            extra={"request_id": request_id, "channel": r.recipient, "message_ts": r.message_id},
        )

    logger.info(
        f"Updating {len(slack_records)} Slack messages for request {request_id}",
        extra={"request_id": request_id, "status": status, "message_count": len(slack_records)},
    )

    # Get Slack workspace auth for the company
    slack_repo = SlackWorkspaceAuthRepository()
    workspace_auth = slack_repo.get_by_company(company_id)

    if not workspace_auth:
        logger.warning(
            f"No Slack workspace found for company {company_id}, cannot update messages",
            extra={"request_id": request_id, "company_id": company_id},
        )
        return 0

    if not workspace_auth.is_active():
        logger.warning(
            f"Slack workspace {workspace_auth.workspace_id} is deauthorized, cannot update messages",
            extra={"request_id": request_id, "workspace_id": workspace_auth.workspace_id},
        )
        return 0

    # Get bot token from Secrets Manager
    try:
        secrets_client = boto3.client("secretsmanager")
        response = secrets_client.get_secret_value(SecretId=workspace_auth.bot_token_arn)
        secret_data = json.loads(response["SecretString"])
        bot_token = secret_data.get("bot_token")

        if not bot_token:
            logger.error(
                f"Bot token not found in secret {workspace_auth.bot_token_arn}",
                extra={"request_id": request_id},
            )
            return 0

    except Exception as e:
        logger.error(
            f"Failed to get bot token for workspace: {e}",
            extra={"request_id": request_id},
            exc_info=True,
        )
        return 0

    # Create Slack client
    slack_client = WebClient(token=bot_token)

    # Update each message
    updated_count = 0
    for record in slack_records:
        success = _update_single_message(
            slack_client=slack_client,
            channel_id=record.recipient,
            message_ts=record.message_id,
            status=status,
            title=title,
            decided_by=decided_by,
            comment=comment,
            request_id=request_id,
            environment=environment,
        )
        if success:
            updated_count += 1

    logger.info(
        f"Updated {updated_count}/{len(slack_records)} Slack messages for request {request_id}",
        extra={"request_id": request_id, "updated": updated_count, "total": len(slack_records)},
    )

    return updated_count


def _update_single_message(
    slack_client: WebClient,
    channel_id: str,
    message_ts: str,
    status: str,
    title: str | None,
    decided_by: str | None,
    comment: str | None,
    request_id: str | None,
    environment: str | None = None,
) -> bool:
    """
    Update a single Slack message with decision status.

    Args:
        slack_client: Slack WebClient instance
        channel_id: Slack channel ID
        message_ts: Message timestamp to update
        status: Decision status (approved/rejected/expired/decided/cancelled)
        title: Request title
        decided_by: User who made decision
        comment: Decision comment
        request_id: Request ID for display
        environment: Environment (staging/production) for badge display

    Returns:
        True if update succeeded, False otherwise
    """
    # Status styling
    status_config = {
        "approved": {"emoji": ":white_check_mark:", "label": "Approved", "color": "good"},
        "rejected": {"emoji": ":x:", "label": "Rejected", "color": "danger"},
        "expired": {"emoji": ":no_entry_sign:", "label": "Expired", "color": "warning"},
        "cancelled": {"emoji": ":no_entry:", "label": "Cancelled", "color": "warning"},
        "decided": {"emoji": ":lock:", "label": "Already Decided", "color": "warning"},
    }
    config = status_config.get(status, {"emoji": ":grey_question:", "label": status.title(), "color": None})

    # Build message blocks
    blocks = []

    # Keep staging badge on decided messages for tracking
    if environment == "staging":
        blocks.append({
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": " "}],
        })
        blocks.append({
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": "`STAGING ENVIRONMENT`"}],
        })

    # Header with status and emoji
    header_text = f"{config['emoji']} {config['label']}"
    blocks.append({
        "type": "header",
        "text": {"type": "plain_text", "text": header_text, "emoji": True},
    })

    # Title section
    if title:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*{title}*"}})

    # Comment in a quote block (if provided)
    if comment:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"_{comment}_"}})

    # Decided by (skip for expired/cancelled requests)
    if decided_by:
        blocks.append({
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*Decided by*\n{decided_by}"},
        })
    elif status == "expired":
        blocks.append({
            "type": "section",
            "text": {"type": "mrkdwn", "text": "*Status*\nExpired automatically (no response received)"},
        })
    elif status == "cancelled":
        blocks.append({
            "type": "section",
            "text": {"type": "mrkdwn", "text": "*Status*\nCancelled by an administrator"},
        })

    # Request ID context
    if request_id:
        blocks.append({
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": f"Request ID: `{request_id}`"}],
        })

    # Footer with branding
    blocks.append({
        "type": "context",
        "elements": [{
            "type": "mrkdwn",
            "text": "Processed by *Lassare* • <https://lassare.com|lassare.com>",
        }],
    })

    # Spacing
    blocks.append({
        "type": "context",
        "elements": [{"type": "mrkdwn", "text": " "}],
    })

    # End divider
    blocks.append({"type": "divider"})

    # Update message
    fallback_text = f"{config['label']}: {title}" if title else config['label']

    try:
        # IMPORTANT: Set attachments=[] to clear any color badge from original message
        # Original messages may use attachments for staging/production color coding
        slack_client.chat_update(
            channel=channel_id,
            ts=message_ts,
            text=fallback_text,
            blocks=blocks,
            attachments=[],  # Clear any attachments from original message
        )
        logger.info(
            f"Successfully updated message {message_ts} in channel {channel_id}",
            extra={"channel_id": channel_id, "message_ts": message_ts, "status": status},
        )
        return True

    except SlackApiError as e:
        error_code = e.response.get("error", "unknown")
        logger.warning(
            f"Failed to update Slack message {message_ts}: {error_code}",
            extra={
                "channel_id": channel_id,
                "message_ts": message_ts,
                "error_code": error_code,
                "request_id": request_id,
            },
        )
        return False

    except Exception as e:
        logger.error(
            f"Unexpected error updating Slack message {message_ts}: {e}",
            extra={"channel_id": channel_id, "message_ts": message_ts},
            exc_info=True,
        )
        return False
