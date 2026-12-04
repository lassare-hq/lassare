"""Slack message sending for approve tool.

Sends permission request DMs to users via the workspace Bot OAuth token (xoxb-*).
Uses Block Kit Approve/Deny buttons (no text input).

Unlike ask_slack_service.py which uses text input for freeform answers,
this service provides binary Approve/Deny buttons for permission hooks.
"""

import json
import logging
import os

import boto3
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from src.repositories.slack_repo import SlackWorkspaceAuthRepository

logger = logging.getLogger(__name__)

# Environment for routing Slack events back to correct handler
ENVIRONMENT = os.environ.get("ENVIRONMENT", "dev")


def _sanitize(text: str) -> str:
    """Neutralize Slack mrkdwn special syntax to prevent injection (M4 fix).

    Blocks: <!channel>, <!here>, <@U123>, <http://evil.com|fake text>, etc.
    Replaces angle brackets with square brackets so Slack doesn't parse them.
    """
    return text.replace("<", "[").replace(">", "]")


def _get_bot_token(company_id: str) -> str | None:
    """Get bot token from Secrets Manager for a company's Slack workspace.

    Args:
        company_id: Company ID to look up workspace auth

    Returns:
        Bot token string, or None if not found/error
    """
    slack_repo = SlackWorkspaceAuthRepository()
    workspace_auth = slack_repo.get_by_company(company_id)

    if not workspace_auth:
        logger.warning(
            f"No Slack workspace found for company {company_id}",
            extra={"company_id": company_id},
        )
        return None

    if not workspace_auth.is_active():
        logger.warning(
            f"Slack workspace {workspace_auth.workspace_id} is deauthorized",
            extra={"company_id": company_id, "workspace_id": workspace_auth.workspace_id},
        )
        return None

    try:
        secrets_client = boto3.client("secretsmanager")
        response = secrets_client.get_secret_value(SecretId=workspace_auth.bot_token_arn)
        secret_data = json.loads(response["SecretString"])
        bot_token = secret_data.get("bot_token")

        if not bot_token:
            logger.error(
                f"Bot token not found in secret {workspace_auth.bot_token_arn}",
                extra={"company_id": company_id},
            )
            return None

        return bot_token

    except Exception as e:
        logger.error(
            f"Failed to get bot token for company {company_id}: {e}",
            extra={"company_id": company_id},
            exc_info=True,
        )
        return None


def send_approval_dm_sync(
    company_id: str,
    user_slack_id: str,
    request_id: str,
    action: str,
    context: str | None = None,
) -> dict:
    """Send an approval request DM with Approve/Deny buttons.

    Uses the workspace Bot OAuth token (xoxb-*) to send DM to user.
    This triggers Slack notifications (unlike self-DM with user token).

    Args:
        company_id: Company ID to look up workspace bot token
        user_slack_id: Slack user ID to DM
        request_id: Request ID for reference
        action: The action requiring approval
        context: Optional context

    Returns:
        dict with ok, channel, ts on success; ok=False, error on failure
    """
    # Get bot token for the workspace
    bot_token = _get_bot_token(company_id)
    if not bot_token:
        return {"ok": False, "error": "slack_not_connected"}

    client = WebClient(token=bot_token)

    try:
        # Open DM channel with user (bot DMs user, triggers notification)
        conv_response = client.conversations_open(users=user_slack_id)
        channel_id = conv_response["channel"]["id"]

        # Build blocks
        blocks = _build_approval_blocks(
            request_id=request_id,
            action=action,
            context=context,
        )

        # Build message metadata (includes environment for routing)
        message_metadata = {
            "event_type": "lassare_approve",
            "event_payload": {
                "request_id": request_id,
                "environment": ENVIRONMENT,
            }
        }

        # Send message
        response = client.chat_postMessage(
            channel=channel_id,
            blocks=blocks,
            text=f"Permission Request: {_sanitize(action[:100])}...",
            metadata=message_metadata,
        )

        logger.info(f"Sent approval DM for request {request_id} to user {user_slack_id}")

        return {
            "ok": True,
            "channel": response["channel"],
            "ts": response["ts"],
        }

    except SlackApiError as e:
        logger.error(f"Slack API error sending approval DM: {e.response['error']}")
        return {"ok": False, "error": e.response["error"]}


def _build_approval_blocks(
    request_id: str,
    action: str,
    context: str | None = None,
) -> list:
    """Build Block Kit blocks for approval message with buttons.

    Args:
        request_id: Request ID
        action: Action requiring approval
        context: Optional context

    Returns:
        List of Block Kit blocks
    """
    blocks = []

    # Lassare branding with icon
    blocks.append({
        "type": "context",
        "elements": [
            {
                "type": "image",
                "image_url": "https://assets-dev.lassare.com/icons/lassare-icon-512x512-slack.png",
                "alt_text": "Lassare"
            },
            {
                "type": "mrkdwn",
                "text": "*lassare* | Permission Request"
            }
        ]
    })

    # Action text in inline code style (sanitized for Slack injection - M4)
    blocks.append({
        "type": "section",
        "text": {
            "type": "mrkdwn",
            "text": f"`{_sanitize(action)}`"
        }
    })

    # Context (if provided)
    if context:
        blocks.append({"type": "divider"})
        blocks.append({
            "type": "context",
            "elements": [{
                "type": "mrkdwn",
                "text": "*context:*"
            }]
        })

        context_display = context[:2000] + "..." if len(context) > 2000 else context
        blocks.append({
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"```{_sanitize(context_display)}```"
            }
        })

    # Divider before buttons
    blocks.append({"type": "divider"})

    # Approve and Deny buttons
    blocks.append({
        "type": "actions",
        "block_id": f"permission_actions_{request_id}",
        "elements": [
            {
                "type": "button",
                "text": {"type": "plain_text", "text": "Approve", "emoji": False},
                "style": "primary",
                "value": request_id,
                "action_id": f"permission_approve_{request_id}",
            },
            {
                "type": "button",
                "text": {"type": "plain_text", "text": "Deny", "emoji": False},
                "value": request_id,
                "action_id": f"permission_deny_{request_id}",
            },
        ],
    })

    # Footer with reference
    blocks.append({
        "type": "context",
        "elements": [{
            "type": "mrkdwn",
            "text": f"_Reference: {request_id}_ | <https://lassare.com|lassare.com>"
        }]
    })

    return blocks


def build_approved_blocks(
    request_id: str,
    action: str,
) -> list:
    """Build Block Kit blocks for approved message.

    Replaces the buttons with confirmation that request was approved.

    Args:
        request_id: Request ID
        action: Original action text

    Returns:
        List of Block Kit blocks
    """
    blocks = []

    # Lassare branding with status
    blocks.append({
        "type": "context",
        "elements": [
            {
                "type": "image",
                "image_url": "https://assets-dev.lassare.com/icons/lassare-icon-512x512-slack.png",
                "alt_text": "Lassare"
            },
            {
                "type": "mrkdwn",
                "text": "*lassare* | approved"
            }
        ]
    })

    # Original action in italics (sanitized - M4)
    action_display = action[:500] + "..." if len(action) > 500 else action
    blocks.append({
        "type": "context",
        "elements": [{
            "type": "mrkdwn",
            "text": f"_{_sanitize(action_display)}_"
        }]
    })

    # Status confirmation
    blocks.append({
        "type": "section",
        "text": {
            "type": "mrkdwn",
            "text": "> approved"
        }
    })

    # Footer
    blocks.append({
        "type": "context",
        "elements": [{
            "type": "mrkdwn",
            "text": "<https://lassare.com|lassare.com>"
        }]
    })

    return blocks


def build_denied_blocks(
    request_id: str,
    action: str,
) -> list:
    """Build Block Kit blocks for denied message.

    Replaces the buttons with confirmation that request was denied.

    Args:
        request_id: Request ID
        action: Original action text

    Returns:
        List of Block Kit blocks
    """
    blocks = []

    # Lassare branding with status
    blocks.append({
        "type": "context",
        "elements": [
            {
                "type": "image",
                "image_url": "https://assets-dev.lassare.com/icons/lassare-icon-512x512-slack.png",
                "alt_text": "Lassare"
            },
            {
                "type": "mrkdwn",
                "text": "*lassare* | denied"
            }
        ]
    })

    # Original action in italics (sanitized - M4)
    action_display = action[:500] + "..." if len(action) > 500 else action
    blocks.append({
        "type": "context",
        "elements": [{
            "type": "mrkdwn",
            "text": f"_{_sanitize(action_display)}_"
        }]
    })

    # Status confirmation
    blocks.append({
        "type": "section",
        "text": {
            "type": "mrkdwn",
            "text": "> denied"
        }
    })

    # Footer
    blocks.append({
        "type": "context",
        "elements": [{
            "type": "mrkdwn",
            "text": "<https://lassare.com|lassare.com>"
        }]
    })

    return blocks


def build_timeout_blocks(
    request_id: str,
    action: str,
) -> list:
    """Build Block Kit blocks for timed out message.

    Args:
        request_id: Request ID
        action: Original action text

    Returns:
        List of Block Kit blocks
    """
    blocks = []

    # Lassare branding with status
    blocks.append({
        "type": "context",
        "elements": [
            {
                "type": "image",
                "image_url": "https://assets-dev.lassare.com/icons/lassare-icon-512x512-slack.png",
                "alt_text": "Lassare"
            },
            {
                "type": "mrkdwn",
                "text": "*lassare* | expired"
            }
        ]
    })

    # Original action with strikethrough (sanitized - M4)
    action_display = action[:500] + "..." if len(action) > 500 else action
    blocks.append({
        "type": "context",
        "elements": [{
            "type": "mrkdwn",
            "text": f"~{_sanitize(action_display)}~"
        }]
    })

    # Status note
    blocks.append({
        "type": "context",
        "elements": [{
            "type": "mrkdwn",
            "text": "_timeout - agent notified_"
        }]
    })

    # Footer
    blocks.append({
        "type": "context",
        "elements": [{
            "type": "mrkdwn",
            "text": "<https://lassare.com|lassare.com>"
        }]
    })

    return blocks


def delete_message_sync(
    company_id: str,
    channel_id: str,
    message_ts: str,
) -> dict:
    """Delete a Slack message.

    Args:
        company_id: Company ID to look up workspace bot token
        channel_id: Slack channel ID where the message was posted
        message_ts: Slack message timestamp

    Returns:
        dict with ok=True on success; ok=False, error on failure
    """
    bot_token = _get_bot_token(company_id)
    if not bot_token:
        return {"ok": False, "error": "slack_not_connected"}

    client = WebClient(token=bot_token)

    try:
        client.chat_delete(channel=channel_id, ts=message_ts)
        logger.info(f"Deleted Slack message {message_ts} in channel {channel_id}")
        return {"ok": True}

    except SlackApiError as e:
        error_code = e.response.get("error", "unknown")
        # message_not_found is OK - message was already deleted
        if error_code == "message_not_found":
            logger.info(f"Message {message_ts} already deleted")
            return {"ok": True}
        logger.error(f"Slack API error deleting message: {error_code}")
        return {"ok": False, "error": error_code}
