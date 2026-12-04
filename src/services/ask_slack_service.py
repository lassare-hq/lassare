"""Slack message sending for ask tool.

Sends question DMs to users via the workspace Bot OAuth token (xoxb-*).
Uses Block Kit inline text input + Submit button pattern.

Updated 2026-01-17: Changed from User OAuth (self-DM, no notifications) to
Bot OAuth (bot DM to user, triggers notifications).

Migrated from src/archive/questions-api/slack_handlers/sender.py for
WebSocket-based ask flow in Gateway.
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


async def send_question_dm(
    company_id: str,
    user_slack_id: str,
    request_id: str,
    question_text: str,
    context: str | None = None,
    metadata: dict | None = None,
) -> dict:
    """Send a question DM to a Slack user via bot token.

    Uses the workspace Bot OAuth token (xoxb-*) to send DM to user.
    This triggers Slack notifications (unlike self-DM with user token).

    Args:
        company_id: Company ID to look up workspace bot token
        user_slack_id: Slack user ID to DM
        request_id: Request ID for reference
        question_text: The question text
        context: Optional context
        metadata: Optional metadata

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
        blocks = _build_question_blocks(
            request_id=request_id,
            question_text=question_text,
            context=context,
            metadata=metadata,
        )

        # Build message metadata (includes environment for routing)
        message_metadata = {
            "event_type": "lassare_question",
            "event_payload": {
                "request_id": request_id,
                "environment": ENVIRONMENT,
            }
        }

        # Send message
        response = client.chat_postMessage(
            channel=channel_id,
            blocks=blocks,
            text=f"AI Agent Question: {_sanitize(question_text[:100])}...",
            metadata=message_metadata,
        )

        logger.info(f"Sent ask DM for request {request_id} to user {user_slack_id}")

        return {
            "ok": True,
            "channel": response["channel"],
            "ts": response["ts"],
        }

    except SlackApiError as e:
        logger.error(f"Slack API error sending ask DM: {e.response['error']}")
        return {"ok": False, "error": e.response["error"]}


def send_question_dm_sync(
    company_id: str,
    user_slack_id: str,
    request_id: str,
    question_text: str,
    context: str | None = None,
    metadata: dict | None = None,
) -> dict:
    """Synchronous version of send_question_dm for Lambda handlers.

    Uses workspace Bot OAuth token to send DM (triggers notifications).

    Args:
        company_id: Company ID to look up workspace bot token
        user_slack_id: Slack user ID to DM
        request_id: Request ID for reference
        question_text: The question text
        context: Optional context
        metadata: Optional metadata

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
        blocks = _build_question_blocks(
            request_id=request_id,
            question_text=question_text,
            context=context,
            metadata=metadata,
        )

        # Build message metadata
        message_metadata = {
            "event_type": "lassare_question",
            "event_payload": {
                "request_id": request_id,
                "environment": ENVIRONMENT,
            }
        }

        # Send message
        response = client.chat_postMessage(
            channel=channel_id,
            blocks=blocks,
            text=f"AI Agent Question: {_sanitize(question_text[:100])}...",
            metadata=message_metadata,
        )

        logger.info(f"Sent ask DM for request {request_id} to user {user_slack_id}")

        return {
            "ok": True,
            "channel": response["channel"],
            "ts": response["ts"],
        }

    except SlackApiError as e:
        logger.error(f"Slack API error sending ask DM: {e.response['error']}")
        return {"ok": False, "error": e.response["error"]}


def _build_question_blocks(
    request_id: str,
    question_text: str,
    context: str | None = None,
    metadata: dict | None = None,
) -> list:
    """Build Block Kit blocks for question message.

    Uses inline text input + Submit button pattern (same as approval workflow
    rejection comments). This approach works with User OAuth self-DMs where
    the bot doesn't receive message.im events.

    Args:
        request_id: Request ID
        question_text: Question text
        context: Optional context
        metadata: Optional metadata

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
                "text": "*lassare* | AI Agent Question"
            }
        ]
    })

    # Question text in inline code style (sanitized for Slack injection - M4)
    blocks.append({
        "type": "section",
        "text": {
            "type": "mrkdwn",
            "text": f"`{_sanitize(question_text)}`"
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

    # Metadata fields
    if metadata:
        # Filter out internal metadata like request_type
        display_metadata = {k: v for k, v in metadata.items() if k != "request_type"}
        if display_metadata:
            blocks.append({"type": "divider"})
            fields = []
            for key, value in list(display_metadata.items())[:5]:
                fields.append({
                    "type": "mrkdwn",
                    "text": f"`{_sanitize(str(key))}`: {_sanitize(str(value))}"
                })
            blocks.append({
                "type": "section",
                "fields": fields
            })

    # Divider before input
    blocks.append({"type": "divider"})

    # Inline text input for response
    # Note: initial_value="" explicitly set to prevent Slack mobile from showing
    # cached text from previous inputs in the conversation preview
    blocks.append({
        "type": "input",
        "block_id": f"ask_response_block_{request_id}",
        "optional": True,
        "element": {
            "type": "plain_text_input",
            "action_id": f"ask_response_input_{request_id}",
            "initial_value": "",
            "placeholder": {
                "type": "plain_text",
                "text": "type your answer...",
            },
            "multiline": True,
            "max_length": 3000,
        },
        "label": {"type": "plain_text", "text": "> reply"},
    })

    # Submit button
    blocks.append({
        "type": "actions",
        "block_id": f"ask_actions_{request_id}",
        "elements": [{
            "type": "button",
            "text": {"type": "plain_text", "text": "send", "emoji": False},
            "style": "primary",
            "value": request_id,
            "action_id": f"ask_response_{request_id}",
        }],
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


def build_answered_blocks(
    request_id: str,
    question_text: str,
    answer_text: str,
) -> list:
    """Build Block Kit blocks for answered message.

    Replaces the input/button with confirmation that answer was sent.

    Args:
        request_id: Request ID
        question_text: Original question text
        answer_text: The submitted answer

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
                "text": "*lassare* | answer sent"
            }
        ]
    })

    # Original question in italics (sanitized - M4)
    question_display = question_text[:500] + "..." if len(question_text) > 500 else question_text
    blocks.append({
        "type": "context",
        "elements": [{
            "type": "mrkdwn",
            "text": f"_{_sanitize(question_display)}_"
        }]
    })

    # Answer as blockquote - prefix each line for multiline answers (sanitized - M4)
    answer_display = answer_text[:2000] + "..." if len(answer_text) > 2000 else answer_text
    answer_quoted = "\n".join(f"> {line}" for line in _sanitize(answer_display).split("\n"))
    blocks.append({
        "type": "section",
        "text": {
            "type": "mrkdwn",
            "text": answer_quoted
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


def update_message_with_bot_token(
    company_id: str,
    channel_id: str,
    message_ts: str,
    blocks: list,
    text: str,
) -> dict:
    """Update a Slack message using the company's bot token.

    Args:
        company_id: Company ID to look up workspace bot token
        channel_id: Slack channel ID where the message was posted
        message_ts: Slack message timestamp
        blocks: New Block Kit blocks for the message
        text: Fallback text for notifications

    Returns:
        dict with ok=True on success; ok=False, error on failure
    """
    bot_token = _get_bot_token(company_id)
    if not bot_token:
        return {"ok": False, "error": "slack_not_connected"}

    client = WebClient(token=bot_token)

    try:
        client.chat_update(
            channel=channel_id,
            ts=message_ts,
            blocks=blocks,
            text=text,
        )
        logger.info(f"Updated Slack message {message_ts} in channel {channel_id}")
        return {"ok": True}

    except SlackApiError as e:
        error_code = e.response.get("error", "unknown")
        logger.error(f"Slack API error updating message: {error_code}")
        return {"ok": False, "error": error_code}


def build_timeout_blocks(
    request_id: str,
    question_text: str,
) -> list:
    """Build Block Kit blocks for timed out message.

    Args:
        request_id: Request ID
        question_text: Original question text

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

    # Original question with strikethrough (sanitized - M4)
    question_display = question_text[:500] + "..." if len(question_text) > 500 else question_text
    blocks.append({
        "type": "context",
        "elements": [{
            "type": "mrkdwn",
            "text": f"~{_sanitize(question_display)}~"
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
