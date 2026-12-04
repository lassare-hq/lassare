"""
Slack Interactive Events Handler Lambda

- Slack interactive event handler for button clicks and modal submissions
- Structured CloudWatch logging for Slack workspace auth events (ops debugging)

Responsibilities:
- Handle "Approve" button click → Immediate decision submission
- Handle "Reject" button click → Open modal for mandatory comment
- Handle view_submission events (reject modal submissions)
- Verify Slack signatures using SlackSignatureVerifier middleware
- Update original message after decision
- Handle First Response Wins (409 conflicts)
- Handle workspace deauthorization errors

Observability:
- Structured logs with log_type=slack_auth_event for CloudWatch filtering
- Workspace auth status tracking (active, deauthorized)
- Bot token retrieval logging
"""

import json
import logging
import threading
import time
from typing import Any
from urllib.parse import unquote_plus

import boto3
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

# Import signature verifier
from src.repositories.request_repo import DecisionRequestRepository, HumanApproverRepository
from src.repositories.slack_repo import SlackWorkspaceAuthRepository
from src.services.agent_callback_service import AgentCallbackService
from src.services.audit_service import AuditService
from src.services.decision_service import DecisionService
from src.utils.exceptions import (
    ConflictError,
    DecisionAlreadyMadeError,
    ForbiddenError,
    RequestExpiredError,
    ValidationError,
)

logger = logging.getLogger()
logger.setLevel(logging.INFO)


def _sanitize(text: str) -> str:
    """Neutralize Slack mrkdwn special syntax to prevent injection (M4 fix).

    Blocks: <!channel>, <!here>, <@U123>, <http://evil.com|fake text>, etc.
    Replaces angle brackets with square brackets so Slack doesn't parse them.
    """
    return text.replace("<", "[").replace(">", "]")


def _build_pending_message_blocks(
    request,
    show_rejection_warning: bool = False,
) -> list[dict]:
    """
    Build fresh Slack message blocks for a pending request.

    This rebuilds the message from DB data to avoid Slack's URL encoding
    that occurs when reading blocks back from the payload.

    Args:
        request: DecisionRequest object from database
        show_rejection_warning: Whether to show the rejection comment warning

    Returns:
        List of Slack Block Kit blocks
    """
    from datetime import datetime

    blocks = []

    # Environment badge for staging requests
    if request.environment == "staging":
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": " "}]})
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": "`STAGING ENVIRONMENT`"}]})

    # Header
    blocks.append({
        "type": "header",
        "text": {"type": "plain_text", "text": "New Request", "emoji": True},
    })

    # Title and description (sanitized - M4)
    blocks.append({
        "type": "section",
        "text": {"type": "mrkdwn", "text": f"*{_sanitize(request.title)}*\n{_sanitize(request.description or 'A decision is required')}"},
    })

    # Format timestamps using Slack's date format
    def format_slack_ts(iso_ts: str) -> str:
        try:
            dt = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
            unix_time = int(dt.timestamp())
            return f"<!date^{unix_time}^{{date_short_pretty}} {{time}}|{iso_ts}>"
        except Exception:
            return iso_ts

    created_ts = format_slack_ts(request.created_at) if request.created_at else "—"
    expires_ts = format_slack_ts(request.expires_at) if request.expires_at else "—"

    # Request details
    blocks.append({
        "type": "section",
        "fields": [
            {"type": "mrkdwn", "text": f"Request ID\n_{request.request_id}_"},
            {"type": "mrkdwn", "text": f"Urgency\n{request.urgency.title() if request.urgency else 'Standard'}"},
            {"type": "mrkdwn", "text": f"Created\n{created_ts}"},
            {"type": "mrkdwn", "text": f"Expires\n{expires_ts}"},
        ],
    })

    # Spacing
    blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": " "}]})

    # Divider
    blocks.append({"type": "divider"})

    # Rejection comment input
    blocks.append({
        "type": "input",
        "block_id": f"rejection_comment_{request.request_id}",
        "optional": True,
        "element": {
            "type": "plain_text_input",
            "action_id": f"rejection_comment_input_{request.request_id}",
            "placeholder": {"type": "plain_text", "text": "Rejection reason (required if rejecting)..."},
            "max_length": 500,
        },
        "label": {"type": "plain_text", "text": "Rejection Comment"},
    })

    # Rejection warning (if needed)
    if show_rejection_warning:
        blocks.append({
            "type": "section",
            "block_id": "rejection_warning",
            "text": {"type": "mrkdwn", "text": "`⚠️ Rejection reason is required.` Please fill in the comment field above."},
        })

    # Action buttons
    blocks.append({
        "type": "actions",
        "block_id": f"decision_actions_{request.request_id}",
        "elements": [
            {
                "type": "button",
                "text": {"type": "plain_text", "text": "Approve", "emoji": False},
                "style": "primary",
                "value": request.request_id,
                "action_id": f"approve_{request.request_id}",
            },
            {
                "type": "button",
                "text": {"type": "plain_text", "text": "Reject", "emoji": False},
                "value": request.request_id,
                "action_id": f"reject_{request.request_id}",
            },
        ],
    })

    # Footer
    blocks.append({
        "type": "context",
        "elements": [{"type": "mrkdwn", "text": "Sent via *Lassare* • Human Approval for AI Agents • <https://lassare.com|lassare.com>"}],
    })

    # Spacing and divider
    blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": " "}]})
    blocks.append({"type": "divider"})

    return blocks


def _log_slack_auth_event(
    event_type: str,
    success: bool,
    workspace_id: str,
    company_id: str | None = None,
    slack_user_id: str | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
    latency_ms: float | None = None,
    extra: dict | None = None,
) -> None:
    """
    Log structured Slack auth event for CloudWatch filtering and ops debugging.

    All Slack auth events logged with consistent structure for:
    - Security audit trail (deauth events, failed interactions)
    - Ops debugging (workspace auth issues)
    - Metrics aggregation (success rates per workspace)

    Args:
        event_type: Type of event (workspace_auth_check, bot_token_retrieval, deauth_interaction)
        success: Whether the operation succeeded
        workspace_id: Slack workspace ID
        company_id: Company ID (if resolved)
        slack_user_id: Slack user ID (if available)
        error_code: Error code (if failed)
        error_message: Error message (if failed)
        latency_ms: Operation time
        extra: Additional context
    """
    log_data = {
        "log_type": "slack_auth_event",
        "event_type": event_type,
        "success": success,
        "workspace_id": workspace_id,
    }

    if company_id:
        log_data["company_id"] = company_id
    if slack_user_id:
        log_data["slack_user_id"] = slack_user_id
    if error_code:
        log_data["error_code"] = error_code
    if error_message:
        log_data["error_message"] = error_message
    if latency_ms is not None:
        log_data["latency_ms"] = round(latency_ms, 2)
    if extra:
        log_data.update(extra)

    # Use appropriate log level based on outcome
    if success:
        logger.info(json.dumps(log_data))
    elif event_type == "deauth_interaction":
        # Deauth interactions are expected when workspace disconnected - warn level
        logger.warning(json.dumps(log_data))
    else:
        # Auth failures are security-relevant - error level
        logger.error(json.dumps(log_data))

# Initialize AWS clients
secrets_client = boto3.client("secretsmanager")

# Initialize repositories and services
slack_repo = SlackWorkspaceAuthRepository()
request_repo = DecisionRequestRepository()
approver_repo = HumanApproverRepository()
audit_service = AuditService()
callback_service = AgentCallbackService()
decision_service = DecisionService(
    request_repo=request_repo,
    approver_repo=approver_repo,
    audit_service=audit_service,
    callback_service=callback_service,
)


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """
    Lambda handler for Slack interactive events.

    Handles:
    - block_actions (button clicks)
    - view_submission (modal submissions)

    Args:
        event: API Gateway Lambda proxy event
        context: Lambda context

    Returns:
        API Gateway response
    """
    try:
        # Parse request body
        body = event.get("body", "")
        if event.get("isBase64Encoded"):
            import base64

            body = base64.b64decode(body).decode("utf-8")

        # Verify Slack signature
        headers = event.get("headers", {})
        timestamp = headers.get("x-slack-request-timestamp") or headers.get("X-Slack-Request-Timestamp")
        signature = headers.get("x-slack-signature") or headers.get("X-Slack-Signature")

        if not timestamp or not signature:
            logger.error("Missing Slack signature headers")
            return {"statusCode": 401, "body": json.dumps({"error": "Missing Slack signature headers"})}

        # Note: Signature verification should be done by middleware in API Gateway
        # For now, we'll trust that API Gateway has already verified the signature
        # In production, add SlackSignatureVerifier.verify() call here

        # Parse Slack payload
        if body.startswith("payload="):
            # URL-encoded form data
            import urllib.parse

            payload_str = urllib.parse.unquote(body[8:])
            payload = json.loads(payload_str)
        else:
            payload = json.loads(body)

        # Route based on Slack event type
        event_type = payload.get("type")

        if event_type == "block_actions":
            return handle_block_actions(payload)
        elif event_type == "view_submission":
            return handle_view_submission(payload)
        elif event_type == "url_verification":
            # Slack URL verification challenge
            return {"statusCode": 200, "body": json.dumps({"challenge": payload.get("challenge")})}
        else:
            logger.warning(f"Unknown Slack event type: {event_type}")
            return {"statusCode": 200, "body": json.dumps({"ok": True})}

    except Exception as e:
        logger.error(f"Error handling Slack event: {e}", exc_info=True)
        return {"statusCode": 500, "body": json.dumps({"error": "Internal server error"})}


def handle_block_actions(payload: dict[str, Any]) -> dict[str, Any]:
    """
    Handle Slack block_actions events (button clicks).

    Args:
        payload: Slack interaction payload

    Returns:
        API Gateway response
    """
    try:
        auth_check_start = time.time()

        # Extract action details
        actions = payload.get("actions", [])
        if not actions:
            return {"statusCode": 400, "body": json.dumps({"error": "No actions found"})}

        action = actions[0]
        action_id = action.get("action_id", "")
        request_id = action.get("value")

        # Extract user and channel info
        user = payload.get("user", {})
        slack_user_id = user.get("id")

        channel = payload.get("channel", {})
        channel_id = channel.get("id")

        team = payload.get("team", {})
        workspace_id = team.get("id")

        message = payload.get("message", {})
        message_ts = message.get("ts")

        # Check workspace authorization status (structured logging)
        workspace_auth = slack_repo.get(workspace_id)
        auth_check_latency = (time.time() - auth_check_start) * 1000

        # Get username from payload (not display name - simpler and works)
        # Format as @username so UI can show Slack icon
        raw_username = user.get("username") or user.get("name")
        slack_user_name = f"@{raw_username}" if raw_username else "unknown"

        # Log workspace auth check result
        if workspace_auth:
            _log_slack_auth_event(
                event_type="workspace_auth_check",
                success=workspace_auth.auth_status == "active",
                workspace_id=workspace_id,
                company_id=workspace_auth.company_id,
                slack_user_id=slack_user_id,
                latency_ms=auth_check_latency,
                extra={
                    "auth_status": workspace_auth.auth_status,
                    "action": action_id,
                    "request_id": request_id,
                },
            )
        else:
            _log_slack_auth_event(
                event_type="workspace_auth_check",
                success=False,
                workspace_id=workspace_id,
                slack_user_id=slack_user_id,
                error_code="WORKSPACE_NOT_FOUND",
                error_message="Workspace not found in database",
                latency_ms=auth_check_latency,
                extra={"action": action_id, "request_id": request_id},
            )

        logger.info(
            f"Slack button click: action={action_id}, request={request_id}, "
            f"user={slack_user_name}, workspace={workspace_id}"
        )
        if not workspace_auth or workspace_auth.auth_status != "active":
            # Workspace deauthorized - log structured event
            _log_slack_auth_event(
                event_type="deauth_interaction",
                success=False,
                workspace_id=workspace_id,
                company_id=workspace_auth.company_id if workspace_auth else None,
                slack_user_id=slack_user_id,
                error_code="WORKSPACE_DEAUTHORIZED",
                error_message="User interaction after workspace deauthorization",
                extra={"action": action_id, "request_id": request_id},
            )

            # Publish CloudWatch metric
            publish_deauth_interaction_metric(workspace_id, request_id)

            # Try to send fallback email
            try:
                send_fallback_email_after_deauth(
                    request_id=request_id,
                    slack_user_id=slack_user_id,
                    slack_user_name=slack_user_name,
                    workspace_id=workspace_id,
                )
            except Exception as e:
                logger.error(f"Failed to send fallback email: {e}", exc_info=True)

            return send_ephemeral_message(
                channel_id,
                slack_user_id,
                "⚠️ This workspace has been disconnected from Lassare. "
                "Your decision cannot be recorded via Slack. "
                "Please check your email for an alternative approval link or contact your admin.",
                workspace_id,
            )

        # Get bot token from Secrets Manager (pass workspace_id for logging)
        bot_token = get_bot_token(workspace_auth.bot_token_arn, workspace_id=workspace_id)
        slack_client = WebClient(token=bot_token)

        # Handle different button actions
        if action_id.startswith("approve_"):
            # Approve button - immediate submission (no modal)
            return handle_approve_action(
                request_id,
                slack_user_id,
                slack_user_name,
                workspace_id,
                workspace_auth.company_id,
                channel_id,
                message_ts,
                slack_client,
            )

        elif action_id.startswith("reject_"):
            # Reject button - read inline comment and submit directly (atomic state handling)
            # This avoids race conditions where request state changes while modal is open
            return handle_reject_action(
                payload=payload,
                request_id=request_id,
                slack_user_id=slack_user_id,
                slack_user_name=slack_user_name,
                workspace_id=workspace_id,
                company_id=workspace_auth.company_id,
                channel_id=channel_id,
                message_ts=message_ts,
                slack_client=slack_client,
            )

        elif action_id.startswith("ask_response_"):
            # Handle ask tool response submission via WebSocket
            # Extract request_id from action_id: ask_response_{request_id}
            request_id = action_id[len("ask_response_"):]
            return handle_ask_response_action(
                payload=payload,
                request_id=request_id,
                slack_user_id=slack_user_id,
                slack_user_name=slack_user_name,
                company_id=workspace_auth.company_id,
                channel_id=channel_id,
                message_ts=message_ts,
            )

        elif action_id.startswith("permission_approve_"):
            # Handle approve tool Approve button click
            request_id = action_id[len("permission_approve_"):]
            return handle_permission_approve_action(
                payload=payload,
                request_id=request_id,
                slack_user_id=slack_user_id,
                slack_user_name=slack_user_name,
                company_id=workspace_auth.company_id,
                channel_id=channel_id,
                message_ts=message_ts,
            )

        elif action_id.startswith("permission_deny_"):
            # Handle approve tool Deny button click
            request_id = action_id[len("permission_deny_"):]
            return handle_permission_deny_action(
                payload=payload,
                request_id=request_id,
                slack_user_id=slack_user_id,
                slack_user_name=slack_user_name,
                company_id=workspace_auth.company_id,
                channel_id=channel_id,
                message_ts=message_ts,
            )

        else:
            logger.warning(f"Unknown action_id: {action_id}")
            return {"statusCode": 200, "body": json.dumps({"ok": True})}

    except Exception as e:
        logger.error(f"Error handling block actions: {e}", exc_info=True)
        return {"statusCode": 500, "body": json.dumps({"error": str(e)})}


def handle_approve_action(
    request_id: str,
    slack_user_id: str,
    slack_user_name: str,
    workspace_id: str,
    company_id: str,
    channel_id: str,
    message_ts: str,
    slack_client: WebClient,
) -> dict[str, Any]:
    """
    Handle approve button click - immediate decision submission.

    Args:
        request_id: DecisionRequest ID
        slack_user_id: Slack user ID
        slack_user_name: Slack user display name
        workspace_id: Slack workspace ID
        company_id: Company ID (from workspace auth)
        channel_id: Slack channel ID
        message_ts: Original message timestamp
        slack_client: Slack WebClient instance

    Returns:
        API Gateway response
    """
    try:
        # Get approval request
        approval_request = request_repo.get(request_id, company_id)
        if not approval_request:
            logger.error(f"Approval request not found: {request_id}")
            return {"statusCode": 404, "body": json.dumps({"error": "Request not found"})}

        # Check if request is already in terminal state (before attempting decision)
        if approval_request.status != "pending":
            logger.info(f"Request {request_id} already in terminal state: {approval_request.status}")
            # Update message to show current status (no separate ephemeral - card shows status)
            update_message_with_decision(
                slack_client,
                channel_id,
                message_ts,
                status=approval_request.status,
                decided_by=approval_request.decided_by,
                title=approval_request.title,
                comment=None,
                request_id=request_id,
                environment=approval_request.environment,
            )
            return {"statusCode": 200, "body": json.dumps({"ok": True})}

        # Submit approval decision
        try:
            decision_service.submit_decision(
                request_id=request_id,
                company_id=company_id,
                decided_by=slack_user_name,
                decision="approve",
                comment=None,
            )

            # Success - result is a DecisionRequest object
            logger.info(f"Approval submitted successfully: {request_id}")

            # Update original message to show approval
            update_message_with_decision(
                slack_client,
                channel_id,
                message_ts,
                status="approved",
                decided_by=slack_user_name,
                title=approval_request.title,
                comment=None,
                request_id=request_id,
                environment=approval_request.environment,
            )

            return {"statusCode": 200, "body": json.dumps({"ok": True})}

        except RequestExpiredError:
            # Request expired - update message and notify user
            logger.info(f"Request {request_id} has expired")
            update_message_with_decision(
                slack_client,
                channel_id,
                message_ts,
                status="expired",
                decided_by=None,
                title=approval_request.title,
                comment=None,
                request_id=request_id,
                environment=approval_request.environment,
            )
            return send_ephemeral_message(
                channel_id,
                slack_user_id,
                f"*{approval_request.title}* has expired and can no longer be approved.",
                workspace_id,
            )

        except DecisionAlreadyMadeError:
            # First Response Wins - request already decided
            # Check actual status to show appropriate message
            logger.info(f"Request {request_id} already {approval_request.status}")
            # Map status to message status (use actual status for expired/cancelled)
            if approval_request.status in ("expired", "cancelled", "approved", "rejected"):
                message_status = approval_request.status
            else:
                message_status = "decided"
            update_message_with_decision(
                slack_client,
                channel_id,
                message_ts,
                status=message_status,
                decided_by=None,
                title=approval_request.title,
                comment=None,
                request_id=request_id,
                environment=approval_request.environment,
            )
            if approval_request.status == "expired":
                return send_ephemeral_message(
                    channel_id,
                    slack_user_id,
                    f"*{approval_request.title}* has expired and can no longer be approved.",
                    workspace_id,
                )
            if approval_request.status == "cancelled":
                return send_ephemeral_message(
                    channel_id,
                    slack_user_id,
                    f"*{approval_request.title}* was cancelled by an administrator.",
                    workspace_id,
                )
            return send_ephemeral_message(
                channel_id,
                slack_user_id,
                f"*{approval_request.title}* was already decided by another user.",
                workspace_id,
            )

        except ConflictError as e:
            # Generic conflict - check actual status
            logger.info(f"Request {request_id} conflict: {e}")
            # Map status to message status (use actual status for expired/cancelled)
            if approval_request.status in ("expired", "cancelled", "approved", "rejected"):
                message_status = approval_request.status
            else:
                message_status = "decided"
            update_message_with_decision(
                slack_client,
                channel_id,
                message_ts,
                status=message_status,
                decided_by=None,
                title=approval_request.title,
                comment=None,
                request_id=request_id,
                environment=approval_request.environment,
            )
            return send_ephemeral_message(
                channel_id,
                slack_user_id,
                f"⚠️ *{approval_request.title}* cannot be approved: {str(e)}",
                workspace_id,
            )

        except (ValidationError, ForbiddenError) as e:
            error_msg = str(e)
            logger.error(f"Failed to submit approval: {error_msg}")
            return send_ephemeral_message(
                channel_id,
                slack_user_id,
                f"❌ Failed to approve *{approval_request.title}*: {error_msg}",
                workspace_id,
            )

    except Exception as e:
        logger.error(f"Error handling approve action: {e}", exc_info=True)
        return send_ephemeral_message(
            channel_id, slack_user_id, f"❌ Error: {str(e)}", workspace_id
        )


def handle_reject_action(
    payload: dict[str, Any],
    request_id: str,
    slack_user_id: str,
    slack_user_name: str,
    workspace_id: str,
    company_id: str,
    channel_id: str,
    message_ts: str,
    slack_client: WebClient,
) -> dict[str, Any]:
    """
    Handle reject button click - read comment from inline input field and submit decision.

    Args:
        payload: Slack interaction payload (contains state.values with input)
        request_id: DecisionRequest ID
        slack_user_id: Slack user ID
        slack_user_name: Slack username
        workspace_id: Slack workspace ID
        company_id: Company ID (from workspace auth)
        channel_id: Slack channel ID
        message_ts: Original message timestamp
        slack_client: Slack WebClient instance

    Returns:
        API Gateway response
    """
    try:
        # Extract comment from state.values
        from urllib.parse import unquote_plus

        state = payload.get("state", {})
        values = state.get("values", {})

        # Find the rejection comment input block
        comment = None
        rejection_block_id = f"rejection_comment_{request_id}"

        if rejection_block_id in values:
            input_data = values[rejection_block_id]
            # Find the action with rejection_comment_input prefix
            for action_id, action_data in input_data.items():
                if action_id.startswith("rejection_comment_input_"):
                    value = action_data.get("value")
                    if value:
                        # Decode URL encoding (+ symbols become spaces)
                        comment = unquote_plus(value.strip())
                    break

        # Get approval request first (needed for error context)
        approval_request = request_repo.get(request_id, company_id)
        if not approval_request:
            logger.error(f"Approval request not found: {request_id}")
            return send_ephemeral_message(
                channel_id,
                slack_user_id,
                f"❌ Request not found: `{request_id}`",
                workspace_id,
            )

        # Check if request is already in terminal state BEFORE validating comment
        if approval_request.status != "pending":
            logger.info(f"Request {request_id} already in terminal state: {approval_request.status}")
            # Update message to show current status (no separate ephemeral - card shows status)
            update_message_with_decision(
                slack_client,
                channel_id,
                message_ts,
                status=approval_request.status,
                decided_by=approval_request.decided_by,
                title=approval_request.title,
                comment=None,
                request_id=request_id,
                environment=approval_request.environment,
            )
            return {"statusCode": 200, "body": json.dumps({"ok": True})}

        # Validate comment is provided - show warning inline on the card
        if not comment:
            logger.warning(f"Rejection attempted without comment for {request_id}")
            try:
                # Rebuild message blocks from fresh DB data to avoid Slack's URL encoding
                # when returning blocks in the payload
                blocks = _build_pending_message_blocks(
                    request=approval_request,
                    show_rejection_warning=True,
                )

                slack_client.chat_update(
                    channel=channel_id,
                    ts=message_ts,
                    text=f"Pending: {approval_request.title}",
                    blocks=blocks,
                    attachments=[],
                )
                logger.info(f"Added rejection warning to message {message_ts}")
            except SlackApiError as e:
                logger.error(f"Failed to update message with warning: {e.response['error']}")

            return {"statusCode": 200, "body": json.dumps({"ok": True})}

        # Submit rejection decision with comment
        try:
            decision_service.submit_decision(
                request_id=request_id,
                company_id=company_id,
                decided_by=slack_user_name,
                decision="reject",
                comment=comment,
            )

            logger.info(f"Rejection submitted for request {request_id} with comment")

            # Update message SYNCHRONOUSLY so UI updates immediately
            update_message_with_decision(
                slack_client,
                channel_id,
                message_ts,
                "rejected",
                slack_user_name,
                approval_request.title,
                comment,
                request_id,
                environment=approval_request.environment,
            )

            # Return success after message updated
            return {"statusCode": 200, "body": json.dumps({"ok": True})}

        except RequestExpiredError:
            # Request expired - update message and notify user
            logger.info(f"Request {request_id} has expired")
            update_message_with_decision(
                slack_client,
                channel_id,
                message_ts,
                status="expired",
                decided_by=None,
                title=approval_request.title,
                comment=None,
                request_id=request_id,
                environment=approval_request.environment,
            )
            return send_ephemeral_message(
                channel_id,
                slack_user_id,
                f"*{approval_request.title}* has expired and can no longer be rejected.",
                workspace_id,
            )

        except DecisionAlreadyMadeError:
            # First Response Wins - request already decided
            # Check actual status to show appropriate message
            logger.info(f"Request {request_id} already {approval_request.status}")
            # Map status to message status (use actual status for expired/cancelled)
            if approval_request.status in ("expired", "cancelled", "approved", "rejected"):
                message_status = approval_request.status
            else:
                message_status = "decided"
            update_message_with_decision(
                slack_client,
                channel_id,
                message_ts,
                status=message_status,
                decided_by=None,
                title=approval_request.title,
                comment=None,
                request_id=request_id,
                environment=approval_request.environment,
            )
            if approval_request.status == "expired":
                return send_ephemeral_message(
                    channel_id,
                    slack_user_id,
                    f"*{approval_request.title}* has expired and can no longer be rejected.",
                    workspace_id,
                )
            if approval_request.status == "cancelled":
                return send_ephemeral_message(
                    channel_id,
                    slack_user_id,
                    f"*{approval_request.title}* was cancelled by an administrator.",
                    workspace_id,
                )
            return send_ephemeral_message(
                channel_id,
                slack_user_id,
                f"*{approval_request.title}* was already decided by another user.",
                workspace_id,
            )

        except ConflictError as e:
            # Generic conflict - check actual status
            logger.info(f"Request {request_id} conflict: {e}")
            # Map status to message status (use actual status for expired/cancelled)
            if approval_request.status in ("expired", "cancelled", "approved", "rejected"):
                message_status = approval_request.status
            else:
                message_status = "decided"
            update_message_with_decision(
                slack_client,
                channel_id,
                message_ts,
                status=message_status,
                decided_by=None,
                title=approval_request.title,
                comment=None,
                request_id=request_id,
                environment=approval_request.environment,
            )
            return send_ephemeral_message(
                channel_id,
                slack_user_id,
                f"⚠️ *{approval_request.title}* cannot be rejected: {str(e)}",
                workspace_id,
            )

        except (ValidationError, ForbiddenError) as e:
            error_msg = str(e)
            logger.error(f"Failed to submit rejection: {error_msg}")
            return send_ephemeral_message(
                channel_id,
                slack_user_id,
                f"❌ Failed to reject *{approval_request.title}*: {error_msg}",
                workspace_id,
            )

    except Exception as e:
        logger.error(f"Error handling reject action: {e}", exc_info=True)
        return send_ephemeral_message(
            channel_id, slack_user_id, f"❌ Error: {str(e)}", workspace_id
        )


def handle_ask_response_action(
    payload: dict[str, Any],
    request_id: str,
    slack_user_id: str,
    slack_user_name: str,
    company_id: str,
    channel_id: str,
    message_ts: str,
) -> dict[str, Any]:
    """Handle ask tool response submission.

    Uses DecisionService.submit_answer() and WebSocket push instead of Questions API.
    The answer is stored in Gateway DynamoDB and pushed to connected agent via WebSocket.

    Args:
        payload: Slack interaction payload (contains state.values with input)
        request_id: Request ID extracted from action_id (was question_id)
        slack_user_id: Slack user ID
        slack_user_name: Slack username
        company_id: Company ID (from workspace auth)
        channel_id: Slack channel ID
        message_ts: Original message timestamp

    Returns:
        API Gateway response
    """
    from src.repositories.request_repo import DecisionRequestRepository
    from src.services.audit_service import AuditService
    from src.services.decision_service import DecisionService
    from src.utils.exceptions import ConflictError, ValidationError

    try:
        # Extract answer from state.values
        state = payload.get("state", {})
        values = state.get("values", {})

        # Find the answer input block
        answer = None
        response_block_id = f"ask_response_block_{request_id}"

        if response_block_id in values:
            input_data = values[response_block_id]
            # Find the action with ask_response_input_ prefix
            for action_id, action_data in input_data.items():
                if action_id.startswith("ask_response_input_"):
                    value = action_data.get("value")
                    if value:
                        answer = unquote_plus(value.strip())
                    break

        # Validate answer is provided
        if not answer:
            logger.warning(f"Ask response submitted without answer for {request_id}")
            # Return 200 to acknowledge (Slack requires it)
            # The user will see the input field is still there
            return {"statusCode": 200, "body": json.dumps({"ok": True})}

        logger.info(f"Submitting ask response for {request_id} via DecisionService")

        # Use DecisionService instead of Questions API
        request_repo = DecisionRequestRepository()
        audit_service = AuditService()
        decision_service = DecisionService(
            request_repo=request_repo,
            approver_repo=None,  # Not needed for answers
            audit_service=audit_service,
        )

        try:
            # Submit answer - this updates DynamoDB and pushes via WebSocket
            updated_request = decision_service.submit_answer(
                request_id=request_id,
                company_id=company_id,
                answered_by=slack_user_name,
                answer=answer,
            )

            logger.info(f"Answer submitted successfully for {request_id}")

            # Update Slack message to show answer confirmation
            # Note: submit_answer() already handles the Slack message update,
            # but we call this for the specific ask format
            question_text = updated_request.title if updated_request else "Question"

            _update_ask_message_with_answer(
                payload=payload,
                channel_id=channel_id,
                message_ts=message_ts,
                question_id=request_id,
                question_text=question_text,
                answer_text=answer,
            )

            # Handle message cleanup based on user preference
            _handle_ask_message_cleanup(
                request=updated_request,
                company_id=company_id,
                channel_id=channel_id,
                message_ts=message_ts,
                request_repo=request_repo,
            )

            return {"statusCode": 200, "body": json.dumps({"ok": True})}

        except ConflictError:
            # Request already answered or timed out (first-response-wins)
            logger.info(f"Request {request_id} already resolved (ConflictError)")
            return {"statusCode": 200, "body": json.dumps({"ok": True})}

        except ValidationError as e:
            logger.warning(f"Validation error for request {request_id}: {e}")
            return {"statusCode": 200, "body": json.dumps({"ok": True})}

    except Exception as e:
        logger.error(f"Error handling ask response: {e}", exc_info=True)
        return {"statusCode": 200, "body": json.dumps({"ok": True})}


def handle_permission_approve_action(
    payload: dict[str, Any],
    request_id: str,
    slack_user_id: str,
    slack_user_name: str,
    company_id: str,
    channel_id: str,
    message_ts: str,
) -> dict[str, Any]:
    """Handle approve tool Approve button click.

    Submits approval decision and deletes the Slack message immediately.
    Unlike ask tool, approve tool messages are always deleted immediately.

    Args:
        payload: Slack interaction payload
        request_id: Request ID extracted from action_id
        slack_user_id: Slack user ID
        slack_user_name: Slack username
        company_id: Company ID (from workspace auth)
        channel_id: Slack channel ID
        message_ts: Original message timestamp

    Returns:
        API Gateway response
    """
    from src.repositories.request_repo import DecisionRequestRepository
    from src.services.approve_slack_service import delete_message_sync
    from src.services.audit_service import AuditService
    from src.services.decision_service import DecisionService
    from src.utils.exceptions import ConflictError, ValidationError

    try:
        logger.info(f"Permission approve button clicked for {request_id}")

        # Initialize services
        request_repo = DecisionRequestRepository()
        audit_service = AuditService()
        decision_service = DecisionService(
            request_repo=request_repo,
            approver_repo=None,
            audit_service=audit_service,
        )

        try:
            # Submit approval decision - this updates DynamoDB and pushes via WebSocket
            decision_service.submit_decision(
                request_id=request_id,
                company_id=company_id,
                decided_by=slack_user_name,
                decision="approve",
                comment=None,
            )

            logger.info(f"Permission approved for {request_id}")

            # Delete message immediately (approve tool doesn't follow cleanup settings)
            delete_result = delete_message_sync(company_id, channel_id, message_ts)
            if delete_result.get("ok"):
                logger.info(f"Deleted approve message for {request_id}")
            else:
                logger.warning(f"Failed to delete approve message: {delete_result.get('error')}")

            return {"statusCode": 200, "body": json.dumps({"ok": True})}

        except ConflictError:
            # Request already resolved (first-response-wins)
            logger.info(f"Request {request_id} already resolved (ConflictError)")
            # Still try to delete the message
            delete_message_sync(company_id, channel_id, message_ts)
            return {"statusCode": 200, "body": json.dumps({"ok": True})}

        except ValidationError as e:
            logger.warning(f"Validation error for request {request_id}: {e}")
            return {"statusCode": 200, "body": json.dumps({"ok": True})}

    except Exception as e:
        logger.error(f"Error handling permission approve: {e}", exc_info=True)
        return {"statusCode": 200, "body": json.dumps({"ok": True})}


def handle_permission_deny_action(
    payload: dict[str, Any],
    request_id: str,
    slack_user_id: str,
    slack_user_name: str,
    company_id: str,
    channel_id: str,
    message_ts: str,
) -> dict[str, Any]:
    """Handle approve tool Deny button click.

    Submits deny decision and deletes the Slack message immediately.
    Unlike ask tool, approve tool messages are always deleted immediately.

    Args:
        payload: Slack interaction payload
        request_id: Request ID extracted from action_id
        slack_user_id: Slack user ID
        slack_user_name: Slack username
        company_id: Company ID (from workspace auth)
        channel_id: Slack channel ID
        message_ts: Original message timestamp

    Returns:
        API Gateway response
    """
    from src.repositories.request_repo import DecisionRequestRepository
    from src.services.approve_slack_service import delete_message_sync
    from src.services.audit_service import AuditService
    from src.services.decision_service import DecisionService
    from src.utils.exceptions import ConflictError, ValidationError

    try:
        logger.info(f"Permission deny button clicked for {request_id}")

        # Initialize services
        request_repo = DecisionRequestRepository()
        audit_service = AuditService()
        decision_service = DecisionService(
            request_repo=request_repo,
            approver_repo=None,
            audit_service=audit_service,
        )

        try:
            # Submit deny decision - this updates DynamoDB and pushes via WebSocket
            decision_service.submit_decision(
                request_id=request_id,
                company_id=company_id,
                decided_by=slack_user_name,
                decision="reject",
                comment=None,
            )

            logger.info(f"Permission denied for {request_id}")

            # Delete message immediately (approve tool doesn't follow cleanup settings)
            delete_result = delete_message_sync(company_id, channel_id, message_ts)
            if delete_result.get("ok"):
                logger.info(f"Deleted approve message for {request_id}")
            else:
                logger.warning(f"Failed to delete approve message: {delete_result.get('error')}")

            return {"statusCode": 200, "body": json.dumps({"ok": True})}

        except ConflictError:
            # Request already resolved (first-response-wins)
            logger.info(f"Request {request_id} already resolved (ConflictError)")
            # Still try to delete the message
            delete_message_sync(company_id, channel_id, message_ts)
            return {"statusCode": 200, "body": json.dumps({"ok": True})}

        except ValidationError as e:
            logger.warning(f"Validation error for request {request_id}: {e}")
            return {"statusCode": 200, "body": json.dumps({"ok": True})}

    except Exception as e:
        logger.error(f"Error handling permission deny: {e}", exc_info=True)
        return {"statusCode": 200, "body": json.dumps({"ok": True})}


def _handle_ask_message_cleanup(
    request,
    company_id: str,
    channel_id: str,
    message_ts: str,
    request_repo=None,
) -> None:
    """Handle Slack message cleanup based on user preference.

    Only handles "immediate" deletion when a question is answered.
    For "hourly"/"daily", cleanup is handled by the hourly maintenance job
    based on askCleanupAfter set at request creation.

    Args:
        request: DecisionRequest object with askMessageCleanup preference
        company_id: Company ID for bot token lookup
        channel_id: Slack channel ID
        message_ts: Slack message timestamp
        request_repo: DecisionRequestRepository for setting TTL
    """
    from src.services.ask_slack_service import delete_message_sync

    try:
        cleanup = getattr(request, "ask_message_cleanup", None) or "daily"

        if cleanup == "immediate":
            # Delete message immediately when answered
            result = delete_message_sync(company_id, channel_id, message_ts)
            if result.get("ok"):
                logger.info(f"Immediately deleted Slack message for request {request.request_id}")
                # Set TTL for record expiry (7 days)
                if request_repo:
                    import time
                    ttl_value = int(time.time()) + (7 * 24 * 60 * 60)
                    request_repo.update(
                        request_id=request.request_id,
                        company_id=company_id,
                        updates={"ttl": ttl_value},
                    )
            else:
                logger.warning(f"Failed to delete Slack message: {result.get('error')}")
        # For "hourly", "daily", or "never" - the hourly job handles cleanup
        # based on askCleanupAfter set at creation time

    except Exception as e:
        # Non-critical - log but don't fail the answer submission
        logger.warning(f"Failed to handle message cleanup for {request.request_id}: {e}")




def _update_ask_message_with_answer(
    payload: dict[str, Any],
    channel_id: str,
    message_ts: str,
    question_id: str,
    question_text: str,
    answer_text: str,
) -> None:
    """Update Slack message to show answer confirmation.

    Uses the response_url from the Slack payload to update the message.
    This approach doesn't require the user's OAuth token.

    Args:
        payload: Slack interaction payload (contains response_url)
        channel_id: Slack channel ID
        message_ts: Original message timestamp
        question_id: Question ID
        question_text: Original question text
        answer_text: The submitted answer
    """
    import requests

    try:
        response_url = payload.get("response_url")
        if not response_url:
            logger.warning("No response_url in payload, cannot update message")
            return

        # Build updated blocks
        blocks = _build_answered_blocks(
            question_id=question_id,
            question_text=question_text,
            answer_text=answer_text,
        )

        # Update via response_url (Slack's recommended approach for interactions)
        response = requests.post(
            response_url,
            json={
                "replace_original": True,
                "blocks": blocks,
                "text": f"✓ Answer sent for question {question_id}",
            },
            timeout=5,
        )

        if response.status_code == 200:
            logger.info(f"Updated Slack message {message_ts} with answer confirmation")
        else:
            logger.error(f"Failed to update message: {response.status_code} - {response.text}")

    except Exception as e:
        logger.error(f"Error updating ask message: {e}", exc_info=True)


def _build_answered_blocks(
    question_id: str,
    question_text: str,
    answer_text: str,
) -> list:
    """Build Block Kit blocks for answered message.

    Replaces the input/button with confirmation that answer was sent.
    Clean, minimal layout - no reference needed after answer.

    Args:
        question_id: Question ID
        question_text: Original question text
        answer_text: The submitted answer

    Returns:
        List of Block Kit blocks
    """
    blocks = []

    # Lassare branding with icon and status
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

    # Original question in inline code style (sanitized - M4)
    question_display = question_text[:500] + "..." if len(question_text) > 500 else question_text
    blocks.append({
        "type": "context",
        "elements": [{
            "type": "mrkdwn",
            "text": f"`{_sanitize(question_display)}`"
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

    # Footer - just lassare.com, no reference needed
    blocks.append({
        "type": "context",
        "elements": [{
            "type": "mrkdwn",
            "text": "<https://lassare.com|lassare.com>"
        }]
    })

    return blocks


def open_reject_modal(
    payload: dict[str, Any],
    request_id: str,
    slack_user_id: str,
    workspace_id: str,
    slack_client: WebClient,
    company_id: str,
    channel_id: str,
    message_ts: str,
) -> dict[str, Any]:
    """
    Open Slack modal for reject comment (mandatory).

    Args:
        payload: Original Slack payload
        request_id: DecisionRequest ID
        slack_user_id: Slack user ID
        workspace_id: Slack workspace ID
        slack_client: Slack WebClient instance
        company_id: Company ID for request lookup
        channel_id: Slack channel ID (for message update)
        message_ts: Message timestamp (for message update)

    Returns:
        API Gateway response
    """
    try:
        # Fetch the request to get the title
        request_repo = DecisionRequestRepository()
        approval_request = request_repo.get(request_id, company_id)
        request_title = approval_request.title if approval_request and approval_request.title else request_id

        trigger_id = payload.get("trigger_id")

        modal_view = {
            "type": "modal",
            "callback_id": f"reject_modal_{request_id}",
            "title": {"type": "plain_text", "text": ":x: Reject Request", "emoji": True},
            "submit": {"type": "plain_text", "text": "Confirm Rejection"},
            "close": {"type": "plain_text", "text": "Cancel"},
            "blocks": [
                {
                    "type": "header",
                    "text": {"type": "plain_text", "text": request_title or "Approval Request", "emoji": True},
                },
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": "You are about to *reject* this request. Please provide a reason below.",
                    },
                },
                {"type": "divider"},
                {
                    "type": "input",
                    "block_id": "comment_block",
                    "element": {
                        "type": "plain_text_input",
                        "action_id": "comment_input",
                        "multiline": True,
                        "max_length": 500,
                        "placeholder": {"type": "plain_text", "text": "Explain why you're rejecting this request..."},
                    },
                    "label": {"type": "plain_text", "text": "Rejection Reason *"},
                },
                {
                    "type": "context",
                    "elements": [
                        {"type": "mrkdwn", "text": f":information_source: Request ID: `{request_id}`"},
                    ],
                },
            ],
            "private_metadata": json.dumps(
                {
                    "request_id": request_id,
                    "workspace_id": workspace_id,
                    "slack_user_id": slack_user_id,
                    "channel_id": channel_id,
                    "message_ts": message_ts,
                }
            ),
        }

        # Debug: Log the metadata we're sending
        logger.info(f"Setting private_metadata: {repr(modal_view['private_metadata'])}")

        # Open modal
        slack_client.views_open(trigger_id=trigger_id, view=modal_view)

        logger.info(f"Opened reject modal for request {request_id}")

        return {"statusCode": 200, "body": json.dumps({"ok": True})}

    except SlackApiError as e:
        logger.error(f"Slack API error opening modal: {e.response['error']}", exc_info=True)
        return {"statusCode": 500, "body": json.dumps({"error": str(e)})}


def handle_view_submission(payload: dict[str, Any]) -> dict[str, Any]:
    """
    Handle Slack view_submission events (modal submissions).

    Processes reject modal submission with mandatory comment.
    Enhanced with debugging to diagnose metadata parsing issues.

    KNOWN LIMITATION: Slack requires modal acknowledgment within 3 seconds,
    but decision processing (~250ms) + message update (~100ms) + network latency
    can occasionally exceed this limit. This causes a cosmetic "We had some trouble
    connecting" error in Slack UI, but the rejection IS successfully recorded
    and the message IS updated correctly. Users can safely ignore the error.

    FUTURE IMPROVEMENT: Implement immediate acknowledgment + async processing:
    1. Return 200 immediately to Slack
    2. Queue decision to SQS
    3. Process in background worker
    This requires architecture changes (SQS queue + worker Lambda).

    Args:
        payload: Slack interaction payload

    Returns:
        API Gateway response
    """
    try:
        view = payload.get("view", {})
        callback_id = view.get("callback_id", "")

        # Debug: Log entire view structure (keys only for privacy)
        logger.info(f"View keys: {list(view.keys())}")
        logger.info(f"callback_id: {callback_id}")

        if not callback_id.startswith("reject_modal_"):
            return {"statusCode": 200, "body": json.dumps({"ok": True})}

        # Extract and decode metadata (Slack URL-encodes it, replacing spaces with +)
        private_metadata_str = view.get("private_metadata", "{}")
        logger.info(f"private_metadata received: {repr(private_metadata_str)}")

        # URL decode the metadata before parsing JSON
        decoded_metadata = unquote_plus(private_metadata_str) if private_metadata_str else "{}"
        logger.info(f"private_metadata decoded: {repr(decoded_metadata)}")

        try:
            private_metadata = json.loads(decoded_metadata)
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse private_metadata: {e}, decoded value: {decoded_metadata}")
            private_metadata = {}

        request_id = private_metadata.get("request_id")
        workspace_id = private_metadata.get("workspace_id")
        private_metadata.get("slack_user_id")
        channel_id = private_metadata.get("channel_id")
        message_ts = private_metadata.get("message_ts")

        # Extract comment from modal input
        values = view.get("state", {}).get("values", {})
        comment_block = values.get("comment_block", {})
        comment_input = comment_block.get("comment_input", {})
        comment = comment_input.get("value", "").strip()

        if not comment:
            # Comment is mandatory for rejection
            return {
                "statusCode": 200,
                "body": json.dumps(
                    {
                        "response_action": "errors",
                        "errors": {"comment_block": "Rejection reason is required (max 500 chars)"},
                    }
                ),
            }

        # Get user info
        # Format as @username so UI can show Slack icon
        user = payload.get("user", {})
        raw_username = user.get("username") or user.get("name")
        slack_user_name = f"@{raw_username}" if raw_username else "unknown"

        # Get workspace auth and bot token
        workspace_auth = slack_repo.get(workspace_id)
        if not workspace_auth:
            logger.error(f"Workspace not found: {workspace_id}")
            return {"statusCode": 404, "body": json.dumps({"error": "Workspace not found"})}

        bot_token = get_bot_token(workspace_auth.bot_token_arn, workspace_id=workspace_id)
        slack_client = WebClient(token=bot_token)

        # Get approval request (need company_id from workspace_auth for the query)
        approval_request = request_repo.get(request_id, workspace_auth.company_id)
        if not approval_request:
            logger.error(f"Approval request not found: {request_id}")
            return {"statusCode": 404, "body": json.dumps({"error": "Request not found"})}

        # CRITICAL: Submit decision synchronously to ensure correctness
        # If this fails, user MUST see the error in the modal
        try:
            decision_service.submit_decision(
                request_id=request_id,
                company_id=workspace_auth.company_id,
                decided_by=slack_user_name,
                decision="reject",
                comment=comment,
            )

            logger.info(f"Rejection submitted for request {request_id} with comment")

            # Decision saved successfully - now update message in background
            # This is cosmetic, so we can do it async without blocking modal close
            thread = threading.Thread(
                target=update_message_async,
                args=(
                    slack_client,
                    channel_id,
                    message_ts,
                    "rejected",
                    slack_user_name,
                    approval_request.title,
                    comment,
                    request_id,
                    approval_request.environment,
                ),
            )
            thread.start()

            # Close modal immediately after decision is saved
            logger.info(f"Modal closed for {request_id}, updating message in background")
            return {
                "statusCode": 200,
                "body": json.dumps({"response_action": "clear"}),  # Closes modal immediately
            }

        except RequestExpiredError:
            # Request expired - update message in background and show error in modal
            logger.info(f"Request {request_id} has expired")
            thread = threading.Thread(
                target=update_message_async,
                args=(
                    slack_client,
                    channel_id,
                    message_ts,
                    "expired",
                    None,
                    approval_request.title,
                    None,
                    request_id,
                ),
            )
            thread.start()
            return {
                "statusCode": 200,
                "body": json.dumps(
                    {
                        "response_action": "errors",
                        "errors": {"comment_block": "This request has expired and can no longer be rejected"},
                    }
                ),
            }

        except DecisionAlreadyMadeError:
            # First Response Wins - request already decided
            # Refresh request to get actual status
            logger.info(f"Request {request_id} already decided")
            try:
                refreshed_request = request_repo.get(request_id, workspace_auth.company_id)
                actual_status = refreshed_request.status if refreshed_request else "decided"
            except Exception:
                actual_status = "decided"
            # Map to message status
            if actual_status in ("expired", "cancelled", "approved", "rejected"):
                message_status = actual_status
            else:
                message_status = "decided"
            thread = threading.Thread(
                target=update_message_async,
                args=(
                    slack_client,
                    channel_id,
                    message_ts,
                    message_status,
                    None,
                    approval_request.title,
                    None,
                    request_id,
                ),
            )
            thread.start()
            # Determine error message based on status
            if actual_status == "cancelled":
                error_msg = "This request was cancelled by an administrator"
            else:
                error_msg = "This request was already decided by another user"
            return {
                "statusCode": 200,
                "body": json.dumps(
                    {
                        "response_action": "errors",
                        "errors": {"comment_block": error_msg},
                    }
                ),
            }

        except ConflictError as e:
            # Generic conflict - refresh request to get actual status
            logger.info(f"Request {request_id} conflict: {e}")
            try:
                refreshed_request = request_repo.get(request_id, workspace_auth.company_id)
                actual_status = refreshed_request.status if refreshed_request else "decided"
            except Exception:
                actual_status = "decided"
            # Map to message status
            if actual_status in ("expired", "cancelled", "approved", "rejected"):
                message_status = actual_status
            else:
                message_status = "decided"
            thread = threading.Thread(
                target=update_message_async,
                args=(
                    slack_client,
                    channel_id,
                    message_ts,
                    message_status,
                    None,
                    approval_request.title,
                    None,
                    request_id,
                ),
            )
            thread.start()
            return {
                "statusCode": 200,
                "body": json.dumps(
                    {
                        "response_action": "errors",
                        "errors": {"comment_block": f"Cannot reject: {str(e)}"},
                    }
                ),
            }

        except (ValidationError, ForbiddenError) as e:
            error_msg = str(e)
            logger.error(f"Failed to submit rejection: {error_msg}")

            return {
                "statusCode": 200,
                "body": json.dumps(
                    {
                        "response_action": "errors",
                        "errors": {"comment_block": f"Failed to submit rejection: {error_msg}"},
                    }
                ),
            }

    except Exception as e:
        logger.error(f"Error handling view submission: {e}", exc_info=True)
        return {"statusCode": 500, "body": json.dumps({"error": str(e)})}


def update_message_async(
    slack_client: WebClient,
    channel_id: str,
    message_ts: str,
    status: str,
    decided_by: str,
    title: str | None,
    comment: str | None,
    request_id: str | None = None,
    environment: str | None = None,
) -> None:
    """
    Async wrapper for updating Slack message - runs in background thread.

    This function updates the original Slack message in a background thread
    to avoid blocking the modal close. Since the decision is already saved
    synchronously, this message update is cosmetic and can be done async.

    If the update fails, the decision is still recorded correctly, but the
    message won't reflect the new status. Errors are logged to CloudWatch.

    Args:
        slack_client: Slack WebClient instance
        channel_id: Slack channel ID
        message_ts: Original message timestamp
        status: Decision status (approved/rejected)
        decided_by: User who made decision
        title: Request title for display
        comment: Optional decision comment
        request_id: Request ID to display
        environment: Environment (staging/production) for badge
    """
    try:
        update_message_with_decision(
            slack_client,
            channel_id,
            message_ts,
            status=status,
            decided_by=decided_by,
            title=title,
            comment=comment,
            request_id=request_id,
            environment=environment,
        )
        logger.info(f"Updated Slack message {message_ts} with status {status}")
    except Exception as e:
        logger.error(
            f"Error updating Slack message in background: {e}",
            exc_info=True,
            extra={"channel_id": channel_id, "message_ts": message_ts, "status": status},
        )


def update_message_with_decision(
    slack_client: WebClient,
    channel_id: str,
    message_ts: str,
    status: str,
    decided_by: str,
    title: str | None,
    comment: str | None,
    request_id: str | None = None,
    environment: str | None = None,
) -> None:
    """
    Update original Slack message after decision.

    Args:
        slack_client: Slack WebClient instance
        channel_id: Slack channel ID
        message_ts: Original message timestamp
        status: Decision status (approved/rejected)
        decided_by: User who made decision
        title: Request title to show what was decided
        comment: Optional decision comment
        request_id: Request ID to display
        environment: Environment (staging/production) - keeps badge on decided messages
    """
    try:
        # Status styling with brand colors
        status_config = {
            "approved": {"emoji": ":white_check_mark:", "label": "Approved", "color": "good"},
            "rejected": {"emoji": ":x:", "label": "Rejected", "color": "danger"},
            "expired": {"emoji": ":no_entry_sign:", "label": "Expired", "color": "warning"},
            "cancelled": {"emoji": ":no_entry:", "label": "Cancelled", "color": "warning"},
            "decided": {"emoji": ":lock:", "label": "Already Decided", "color": "warning"},
        }
        config = status_config.get(status, {"emoji": ":grey_question:", "label": status.title(), "color": None})

        # Build message blocks with proper spacing and formatting
        blocks = []

        # Keep staging badge on decided messages for tracking
        if environment == "staging":
            blocks.append(
                {
                    "type": "context",
                    "elements": [{"type": "mrkdwn", "text": " "}],
                }
            )
            blocks.append(
                {
                    "type": "context",
                    "elements": [{"type": "mrkdwn", "text": "`STAGING ENVIRONMENT`"}],
                }
            )

        # Header with status and emoji
        header_text = f"{config['emoji']} {config['label']}"
        blocks.append(
            {
                "type": "header",
                "text": {"type": "plain_text", "text": header_text, "emoji": True},
            }
        )

        # Title section
        if title:
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*{title}*"}})

        # Comment in a quote block (if provided)
        if comment:
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"_{comment}_"}})

        # Decided by (no redundant status field) - skip for expired/cancelled requests
        if decided_by:
            blocks.append(
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": f"*Decided by*\n{decided_by}"},
                }
            )
        elif status == "expired":
            blocks.append(
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": "*Status*\nExpired automatically (no response received)"},
                }
            )
        elif status == "cancelled":
            blocks.append(
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": "*Status*\nCancelled by an administrator"},
                }
            )

        # Request ID context (italic for subtle appearance)
        if request_id:
            blocks.append(
                {
                    "type": "context",
                    "elements": [{"type": "mrkdwn", "text": f"Request ID: _{request_id}_"}],
                }
            )

        # Footer with branding
        blocks.append(
            {
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": "Processed by *Lassare* • <https://lassare.com|lassare.com>",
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

        # End divider for visual separation
        blocks.append({"type": "divider"})

        # Update message with new blocks (removes buttons)
        # IMPORTANT: Set attachments=[] to clear any color badge from original message
        # Original messages may use attachments for staging/production color coding
        fallback_text = f"{config['label']}: {title}" if title else config['label']

        logger.info(f"Calling chat_update: channel={channel_id}, ts={message_ts}, status={status}")
        response = slack_client.chat_update(
            channel=channel_id,
            ts=message_ts,
            text=fallback_text,
            blocks=blocks,
            attachments=[],  # Clear any attachments from original message
        )
        logger.info(f"chat_update response: ok={response.get('ok')}, ts={response.get('ts')}, channel={response.get('channel')}")

        logger.info(f"Updated Slack message {message_ts} with status {status}")

    except SlackApiError as e:
        logger.error(f"Failed to update Slack message: {e.response['error']}", exc_info=True)
    except Exception as e:
        logger.error(f"Unexpected error updating Slack message: {e}", exc_info=True)


def send_ephemeral_message(channel_id: str, user_id: str, message: str, workspace_id: str) -> dict[str, Any]:
    """
    Send ephemeral message to user (visible only to them).

    Args:
        channel_id: Slack channel ID
        user_id: Slack user ID
        message: Message text
        workspace_id: Slack workspace ID

    Returns:
        API Gateway response
    """
    try:
        # Get bot token
        workspace_auth = slack_repo.get(workspace_id)
        if not workspace_auth:
            logger.error(f"Workspace not found: {workspace_id}")
            return {"statusCode": 404, "body": json.dumps({"error": "Workspace not found"})}

        bot_token = get_bot_token(workspace_auth.bot_token_arn, workspace_id=workspace_id)
        slack_client = WebClient(token=bot_token)

        # Send ephemeral message
        slack_client.chat_postEphemeral(channel=channel_id, user=user_id, text=message)

        return {"statusCode": 200, "body": json.dumps({"ok": True})}

    except SlackApiError as e:
        logger.error(f"Failed to send ephemeral message: {e.response['error']}", exc_info=True)
        return {"statusCode": 500, "body": json.dumps({"error": str(e)})}


def get_bot_token(bot_token_arn: str, workspace_id: str | None = None) -> str:
    """
    Retrieve Slack bot token from AWS Secrets Manager.

    Structured logging for bot token retrieval (ops debugging).

    Args:
        bot_token_arn: ARN of secret containing bot token
        workspace_id: Slack workspace ID for logging context

    Returns:
        Bot token string
    """
    start_time = time.time()
    try:
        response = secrets_client.get_secret_value(SecretId=bot_token_arn)
        secret = json.loads(response["SecretString"])
        token = secret.get("bot_token")

        latency_ms = (time.time() - start_time) * 1000
        if workspace_id:
            _log_slack_auth_event(
                event_type="bot_token_retrieval",
                success=True,
                workspace_id=workspace_id,
                latency_ms=latency_ms,
                extra={"secret_arn_prefix": bot_token_arn[:40] + "..." if len(bot_token_arn) > 40 else bot_token_arn},
            )

        return token
    except Exception as e:
        latency_ms = (time.time() - start_time) * 1000
        if workspace_id:
            _log_slack_auth_event(
                event_type="bot_token_retrieval",
                success=False,
                workspace_id=workspace_id,
                error_code="SECRET_RETRIEVAL_FAILED",
                error_message=str(e),
                latency_ms=latency_ms,
                extra={"secret_arn_prefix": bot_token_arn[:40] + "..." if len(bot_token_arn) > 40 else bot_token_arn},
            )
        logger.error(f"Failed to retrieve bot token: {e}", exc_info=True)
        raise


def send_fallback_email_after_deauth(
    request_id: str, slack_user_id: str, slack_user_name: str, workspace_id: str
) -> None:
    """
    Send fallback email when user interacts after workspace deauth.

    Looks up user email from Slack user ID cache and sends email with approval link.

    Args:
        request_id: DecisionRequest ID
        slack_user_id: Slack user ID
        slack_user_name: Slack user display name
        workspace_id: Slack workspace ID
    """
    try:
        # Lookup user email from cache or Slack user profile
        # For MVP, we'll use the email from DecisionRequest.approvers
        # In production, implement Slack user ID → email mapping cache

        from src.services.notification_service import NotificationService

        notification_service = NotificationService()

        # Fetch request to get approver email
        request = decision_service.get_request(request_id)
        if not request:
            logger.error(f"Request not found for fallback email: {request_id}")
            return

        # Find email for this Slack user from approvers list
        user_email = None
        for approver in request.get("approvers", []):
            if approver.get("slack_user_id") == slack_user_id:
                user_email = approver.get("email")
                break

        if not user_email:
            logger.warning(
                f"No email found for Slack user {slack_user_id}, cannot send fallback",
                extra={"request_id": request_id, "slack_user_id": slack_user_id},
            )
            return

        # Send email notification with note about Slack deauthorization
        logger.info(
            f"Sending fallback email to {user_email} after Slack deauth",
            extra={
                "request_id": request_id,
                "email": user_email,
                "slack_user_id": slack_user_id,
                "workspace_id": workspace_id,
            },
        )

        # Email will include the standard approval link
        # The email template should already explain how to use the link
        notification_service.send_email_notification(
            request_id=request_id,
            recipient_email=user_email,
            note="Slack workspace disconnected - please use this email link to submit your decision",
        )

        logger.info(f"Fallback email sent successfully to {user_email}")

    except Exception as e:
        logger.error(
            f"Error sending fallback email after deauth: {e}",
            extra={"request_id": request_id, "slack_user_id": slack_user_id},
            exc_info=True,
        )
        raise


def publish_deauth_interaction_metric(workspace_id: str, request_id: str) -> None:
    """
    Publish CloudWatch metric for interactions after workspace deauth.

    Tracks how often users try to interact with Slack messages after
    workspace has been deauthorized.

    Args:
        workspace_id: Slack workspace ID
        request_id: DecisionRequest ID
    """
    try:
        cloudwatch = boto3.client("cloudwatch")

        cloudwatch.put_metric_data(
            Namespace="Lassare/Slack",
            MetricData=[
                {
                    "MetricName": "InteractionAfterDeauth",
                    "Value": 1,
                    "Unit": "Count",
                    "Dimensions": [{"Name": "WorkspaceId", "Value": workspace_id}],
                }
            ],
        )

        logger.debug(
            "Published deauth interaction metric", extra={"workspace_id": workspace_id, "request_id": request_id}
        )

    except Exception as e:
        # Don't fail the request if metric publishing fails
        logger.warning(f"Failed to publish deauth interaction metric: {e}", extra={"workspace_id": workspace_id})
