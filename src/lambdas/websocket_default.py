"""
WebSocket $default Handler

- Create src/lambdas/websocket_default.py

Responsibilities:
- Route by message type: pause_for_human, ask, approve, get_status, cancel, timeout
- Call existing services (decision_service, request_service, timeout_service)
- Store connection_id with request for later push
- Send acknowledgment messages back to client

Message Types:
- pause_for_human: Create approval request with policy routing
- ask: Create freeform question request (Slack text input)
- approve: Create binary decision request (Slack Approve/Deny buttons)
- get_status: Check request status
- cancel: Cancel pending request
- timeout: Mark request as expired (sent by SDK on client-side timeout)

Protocol:
- Client sends JSON: {"type": "pause_for_human", "id": "msg_123", "payload": {...}}
- Server responds: {"type": "created", "id": "msg_123", "payload": {...}}
- Later pushes: {"type": "resolved", "id": "msg_123", "payload": {...}}
"""

import json
import logging
import os
from datetime import UTC, datetime, timedelta

import boto3
from botocore.exceptions import ClientError

from src.repositories.audit_repo import AuditRepository
from src.repositories.request_repo import DecisionRequestRepository, HumanApproverRepository
from src.repositories.settings_repo import CompanySettingsRepository, ProjectSettingsRepository
from src.services.approver_resolver import ApproverNotFoundError, ApproverNotVerifiedError, get_approver_resolver
from src.services.audit_service import AuditService
from src.services.config_service import ConfigService
from src.services.limit_service import get_limit_service
from src.services.notification_service import NotificationService
from src.services.policy_resolver import PolicyResolver
from src.services.request_service import RequestService
from src.utils.observability import MetricUnit, get_metrics_service, initialize_xray_tracing

# Configure logging
logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Initialize X-Ray tracing
if os.environ.get("AWS_XRAY_DAEMON_ADDRESS"):
    initialize_xray_tracing(service_name="Lassare-WebSocket-Default")

# Lazy-load AWS clients
_dynamodb = None
_table = None
_api_gateway_management = None


def _get_table():
    """Lazy-load DynamoDB table."""
    global _dynamodb, _table
    if _table is None:
        _dynamodb = boto3.resource("dynamodb")
        table_name = os.environ.get("DYNAMODB_TABLE", "lassare-gateway-dev")
        _table = _dynamodb.Table(table_name)
    return _table


def _get_api_gateway_client(endpoint_url: str):
    """Get API Gateway Management API client for pushing messages."""
    global _api_gateway_management
    if _api_gateway_management is None:
        _api_gateway_management = boto3.client(
            "apigatewaymanagementapi",
            endpoint_url=endpoint_url,
        )
    return _api_gateway_management


# Global metrics service
metrics = get_metrics_service()

# Lazy-load services
_request_service = None
_notification_service = None
_policy_resolver = None


def _get_services():
    """Lazy-load services for request creation and notification."""
    global _request_service, _notification_service, _policy_resolver

    if _request_service is None:
        request_repo = DecisionRequestRepository()
        approver_repo = HumanApproverRepository()
        audit_repo = AuditRepository()
        audit_service = AuditService(audit_repo=audit_repo)
        _request_service = RequestService(
            request_repo=request_repo,
            approver_repo=approver_repo,
            audit_repo=audit_repo,
            audit_service=audit_service,
        )

    if _notification_service is None:
        company_settings_repo = CompanySettingsRepository()
        project_settings_repo = ProjectSettingsRepository()
        config_service = ConfigService(
            company_settings_repo=company_settings_repo,
            project_settings_repo=project_settings_repo,
        )
        _notification_service = NotificationService(config_service=config_service)

    if _policy_resolver is None:
        _policy_resolver = PolicyResolver()

    return _request_service, _notification_service, _policy_resolver


def handler(event: dict, context) -> dict:
    """
    Handle WebSocket $default route (all messages).

    Routes by message type:
    - pause_for_human: Create approval request
    - ask: Create question request
    - get_status: Check request status
    - cancel: Cancel pending request

    Event structure:
    {
        "requestContext": {
            "connectionId": "abc123",
            "domainName": "xxx.execute-api.us-east-1.amazonaws.com",
            "stage": "dev"
        },
        "body": "{\"type\": \"pause_for_human\", \"id\": \"msg_123\", \"payload\": {...}}"
    }

    Returns:
        {"statusCode": 200} on success (response sent via WebSocket)
        {"statusCode": 400} on malformed message
        {"statusCode": 500} on internal error
    """
    connection_id = event.get("requestContext", {}).get("connectionId")

    # Use WEBSOCKET_ENDPOINT env var for management API (works with custom domains)
    # Fall back to building from request context if not set
    endpoint_url = os.environ.get("WEBSOCKET_ENDPOINT")
    if not endpoint_url:
        domain_name = event.get("requestContext", {}).get("domainName")
        stage = event.get("requestContext", {}).get("stage")
        endpoint_url = f"https://{domain_name}/{stage}"

    logger.info(f"WebSocket message received: connection_id={connection_id}")

    # Parse message body
    body = event.get("body")
    if not body:
        return _send_error(connection_id, endpoint_url, None, "empty_message", "Message body required")

    try:
        message = json.loads(body)
    except json.JSONDecodeError as e:
        logger.warning(f"Invalid JSON: {e}")
        return _send_error(connection_id, endpoint_url, None, "invalid_json", "Invalid JSON message")

    # Extract message fields
    message_type = message.get("type")
    message_id = message.get("id")
    payload = message.get("payload", {})

    if not message_type:
        return _send_error(connection_id, endpoint_url, message_id, "missing_type", "Message type required")

    logger.info(f"Processing message: type={message_type}, id={message_id}")

    # Route by message type
    try:
        if message_type == "pause_for_human":
            return _handle_pause_for_human(connection_id, endpoint_url, message_id, payload)
        elif message_type == "ask":
            return _handle_ask(connection_id, endpoint_url, message_id, payload)
        elif message_type == "approve":
            return _handle_approve(connection_id, endpoint_url, message_id, payload)
        elif message_type == "get_status":
            return _handle_get_status(connection_id, endpoint_url, message_id, payload)
        elif message_type == "cancel":
            return _handle_cancel(connection_id, endpoint_url, message_id, payload)
        elif message_type == "timeout":
            return _handle_timeout(connection_id, endpoint_url, message_id, payload)
        else:
            return _send_error(
                connection_id, endpoint_url, message_id,
                "unknown_type", f"Unknown message type: {message_type}"
            )
    except Exception as e:
        logger.error(f"Error handling message: {e}", exc_info=True)
        return _send_error(
            connection_id, endpoint_url, message_id,
            "internal_error", "Internal server error"
        )


def _handle_pause_for_human(connection_id: str, endpoint_url: str, message_id: str, payload: dict) -> dict:
    """
    Handle pause_for_human request.

    Creates a decision request via RequestService, resolves policy for approvers,
    and enqueues notifications. Stores connection_id for WebSocket push on decision.

    Payload:
    {
        "project_id": "proj_abc",
        "policy_id": "pol_123",
        "payload": {...},
        "title": "Deploy to production",
        "description": "Feature X ready for prod",
        "metadata": {...}
    }
    """
    # Get company_id from connection
    connection_info = _get_connection_info(connection_id)
    if not connection_info:
        return _send_error(
            connection_id, endpoint_url, message_id,
            "connection_not_found", "Connection not found - reconnect required"
        )

    company_id = connection_info.get("company_id")

    # Validate required fields (accept both camelCase and snake_case)
    project_id = payload.get("project_id") or payload.get("projectId")
    policy_id = payload.get("policy_id") or payload.get("policyId")
    if not project_id:
        return _send_error(connection_id, endpoint_url, message_id, "missing_project_id", "project_id required")
    limit_result = get_limit_service().check_limits(company_id)
    if not limit_result.allowed:
        logger.warning(
            f"Rate limit exceeded for {company_id}",
            extra={"company_id": company_id, "error_code": limit_result.error_code, "usage": limit_result.usage},
        )
        return _send_error(
            connection_id, endpoint_url, message_id,
            limit_result.error_code or "RATE_LIMIT_EXCEEDED",
            limit_result.reason or "Rate limit exceeded",
        )

    try:
        # Get services
        request_service, notification_service, policy_resolver = _get_services()

        # Resolve policy to get approvers
        # If policy_id is not provided, fall back to project's default policy
        if policy_id:
            resolved_policy = policy_resolver.resolve_policy(
                project_id=project_id,
                policy_id=policy_id,
                company_id=company_id,
            )
        else:
            resolved_policy = policy_resolver.resolve_default_policy(
                project_id=project_id,
                company_id=company_id,
            )
            if resolved_policy:
                policy_id = resolved_policy.policy_id
                logger.info(
                    f"Using default policy '{policy_id}' for project {project_id}",
                    extra={"project_id": project_id, "policy_id": policy_id},
                )
            else:
                return _send_error(
                    connection_id, endpoint_url, message_id,
                    "no_default_policy",
                    "No policy_id provided and no default policy configured for this project",
                )

        if not resolved_policy:
            return _send_error(
                connection_id, endpoint_url, message_id,
                "policy_not_found", f"Policy not found: {policy_id}"
            )

        # Check API key environment scope against project environment
        key_environment = connection_info.get("key_environment", "all")
        project_environment = resolved_policy.environment
        if key_environment != "all" and project_environment and key_environment != project_environment:
            logger.warning(
                f"API key environment mismatch: key={key_environment}, project={project_environment}",
                extra={"company_id": company_id, "project_id": project_id},
            )
            return _send_error(
                connection_id, endpoint_url, message_id,
                "environment_mismatch",
                f"API key scoped to '{key_environment}' cannot access '{project_environment}' project",
            )

        # Extract resolved values from policy
        policy_approver_ids = resolved_policy.approver_ids
        policy_escalation_approver_ids = resolved_policy.escalation_approver_ids
        resolved_urgency = resolved_policy.urgency or "standard"
        reminder_enabled = resolved_policy.reminder_enabled

        # Resolve approver IDs to notification targets via ApproverResolver
        resolved_assignees = []
        resolved_assignees_with_priority = None
        if policy_approver_ids:
            try:
                approver_resolver = get_approver_resolver()
                resolved_assignees_with_priority = approver_resolver.resolve_notification_targets_with_priority(
                    company_id=company_id,
                    approver_ids=policy_approver_ids,
                    skip_invalid=True,
                )
                resolved_assignees = [a["user_id"] for a in resolved_assignees_with_priority]
                logger.info(f"Resolved {len(resolved_assignees)} notification targets from policy approvers")
            except (ApproverNotFoundError, ApproverNotVerifiedError) as e:
                logger.warning(f"Failed to resolve approvers: {e}")

        # Resolve fallback_approver (escalation) from policy
        resolved_fallback_approver = None
        if policy_escalation_approver_ids:
            try:
                approver_resolver = get_approver_resolver()
                escalation_targets = approver_resolver.resolve_notification_targets(
                    company_id=company_id,
                    approver_ids=policy_escalation_approver_ids,
                    skip_invalid=True,
                )
                if escalation_targets:
                    resolved_fallback_approver = escalation_targets[0]
                    logger.info(f"Resolved fallback approver: {resolved_fallback_approver}")
            except (ApproverNotFoundError, ApproverNotVerifiedError) as e:
                logger.warning(f"Failed to resolve escalation approvers: {e}")

        # Extract optional fields from payload
        context_payload = payload.get("payload") or payload.get("context_payload") or {}
        title = payload.get("title")
        description = payload.get("description")
        metadata = payload.get("metadata")
        pii_fields = payload.get("pii_fields") or payload.get("piiFields")
        callback_url = payload.get("callback_url") or payload.get("callbackUrl")
        callback_secret = payload.get("callback_secret") or payload.get("callbackSecret")
        callback_events = payload.get("callback_events") or payload.get("callbackEvents")

        # Create decision request with connection_id for WebSocket push
        decision_request = request_service.create_decision_request(
            project_id=project_id,
            project_name=resolved_policy.project_name,
            environment=resolved_policy.environment,
            company_id=company_id,
            context_payload=context_payload,
            urgency=resolved_urgency,
            assignees=resolved_assignees,
            assignees_with_priority=resolved_assignees_with_priority,
            title=title,
            description=description,
            metadata=metadata,
            pii_fields=pii_fields,
            fallback_approver=resolved_fallback_approver,
            callback_url=callback_url,
            callback_secret=callback_secret,
            callback_events=callback_events,
            policy_id=policy_id,
            reminder_enabled=reminder_enabled,
            connection_id=connection_id,  # Store for WebSocket push
        )

        # Infer channels from resolved assignees
        channels_set = set()
        for assignee in resolved_assignees:
            if assignee.startswith("slack:") or assignee.startswith("slack_user:"):
                channels_set.add("slack")
            elif "@" in assignee:
                channels_set.add("email")
        resolved_channels = list(channels_set) if channels_set else ["email"]

        # Enqueue notification for async delivery
        notification_service.enqueue_notification(
            request=decision_request,
            notification_type="initial",
            channels=resolved_channels,
            project_config=None,
        )

        # Send acknowledgment
        response = {
            "type": "created",
            "id": message_id,
            "payload": {
                "request_id": decision_request.request_id,
                "status": "pending",
                "expires_at": decision_request.expires_at,
            },
        }
        _send_message(connection_id, endpoint_url, response)

        _emit_message_metric("pause_for_human", success=True)
        logger.info(f"Created pause_for_human request: {decision_request.request_id}")

        return {"statusCode": 200}

    except Exception as e:
        logger.error(f"Error creating pause_for_human request: {e}", exc_info=True)
        return _send_error(
            connection_id, endpoint_url, message_id,
            "create_failed", f"Failed to create request: {str(e)}"
        )


def _handle_ask(connection_id: str, endpoint_url: str, message_id: str, payload: dict) -> dict:
    """
    Handle ask request (question to human via Slack DM).

    Creates a question request and sends it to the user's Slack DM using their
    Bot OAuth token. The user responds via inline text input + Submit button.
    User receives Slack notification because message is from bot (not self-DM).

    Payload:
    {
        "question": "What is the deployment strategy?",
        "context": "We need to deploy to production...",
        "metadata": {"project": "api-gateway", "file": "main.py"},
        "timeout_seconds": 3600
    }

    Requires the workspace to have Lassare bot installed and user's slack_user_id to be set.
    """
    from src.services.ask_slack_service import send_question_dm_sync

    # Get company_id and Slack info from connection
    connection_info = _get_connection_info(connection_id)
    if not connection_info:
        return _send_error(
            connection_id, endpoint_url, message_id,
            "connection_not_found", "Connection not found - reconnect required"
        )

    # Lazy-load Slack info from Portal DynamoDB if not already on the connection
    connection_info = _ensure_slack_info(connection_id, connection_info)

    company_id = connection_info.get("company_id")
    slack_user_id = connection_info.get("slack_user_id")
    ask_message_cleanup = connection_info.get("ask_message_cleanup", "daily")
    timezone = connection_info.get("timezone", "UTC")

    # Check if Slack user ID is configured (bot token is looked up by company_id)
    if not slack_user_id:
        return _send_error(
            connection_id, endpoint_url, message_id,
            "slack_not_configured",
            "Slack user ID not set. Please ensure your Slack is connected in Portal settings."
        )

    # Validate required fields
    question = payload.get("question")
    if not question:
        return _send_error(connection_id, endpoint_url, message_id, "missing_question", "question is required")

    if len(question) > 3000:
        return _send_error(connection_id, endpoint_url, message_id, "question_too_long", "question exceeds 3000 characters (Slack limit)")

    # Extract optional fields
    context = payload.get("context")
    if context and len(context) > 3000:
        return _send_error(connection_id, endpoint_url, message_id, "context_too_long", "context exceeds 3000 characters (Slack limit)")

    metadata = payload.get("metadata", {})
    # Default to 15 minutes (aligned with MCP/Lambda timeout - don't encourage override)
    timeout_seconds = payload.get("timeout_seconds", 900)

    # Validate timeout
    if timeout_seconds < 60:
        timeout_seconds = 60
    elif timeout_seconds > 86400:
        timeout_seconds = 86400

    limit_result = get_limit_service().check_limits(company_id)
    if not limit_result.allowed:
        logger.warning(
            f"Rate limit exceeded for {company_id}",
            extra={"company_id": company_id, "error_code": limit_result.error_code, "usage": limit_result.usage},
        )
        return _send_error(
            connection_id, endpoint_url, message_id,
            limit_result.error_code or "RATE_LIMIT_EXCEEDED",
            limit_result.reason or "Rate limit exceeded",
        )

    try:
        # Generate request ID
        request_id = _generate_request_id("ask")

        # Get services for request creation
        request_service, _, _ = _get_services()

        # Create a minimal decision request for ask (reusing approval infrastructure)
        # The request_type marker in payload distinguishes ask from approval
        ask_metadata = metadata.copy() if metadata else {}
        ask_metadata["request_type"] = "ask"

        # Calculate expiration based on timeout_seconds (aligns with Lambda timeout)
        custom_expires_at = (datetime.now(UTC) + timedelta(seconds=timeout_seconds)).isoformat()

        # Truncate question for title field (100 char limit)
        title = question[:97] + "..." if len(question) > 100 else question

        decision_request = request_service.create_decision_request(
            project_id=ask_metadata.get("project_id", "ask"),
            project_name=ask_metadata.get("project", "Ask Tool"),
            environment="production",
            company_id=company_id,
            context_payload=ask_metadata,
            urgency="standard",
            assignees=[f"slack_user:{slack_user_id}"],
            title=title,
            description=context,
            metadata=ask_metadata,
            connection_id=connection_id,
            request_id=request_id,  # Use our generated ID
            custom_expires_at=custom_expires_at,  # Align with client timeout
        )

        # Send Slack DM with question (via bot token, triggers notification)
        slack_result = send_question_dm_sync(
            company_id=company_id,
            user_slack_id=slack_user_id,
            request_id=request_id,
            question_text=question,
            context=context,
            metadata=metadata,
        )

        if not slack_result.get("ok"):
            # Slack send failed - clean up and return error
            logger.error(f"Failed to send Slack DM for ask request {request_id}: {slack_result.get('error')}")
            return _send_error(
                connection_id, endpoint_url, message_id,
                "slack_send_failed",
                f"Failed to send Slack message: {slack_result.get('error', 'unknown error')}"
            )

        # Store Slack message reference for timeout updates
        # Use DynamoDB attribute names (camelCase aliases from model)
        try:
            request_repo = DecisionRequestRepository()

            # Calculate cleanup_after based on preference (set at creation, not at answer/expiry)
            # - never: no cleanup
            # - immediate/hourly: created_at + 1h (immediate deletes on answer, hourly job catches expired)
            # - daily: created_at + 24h
            cleanup_after = None
            if ask_message_cleanup in ("immediate", "hourly"):
                cleanup_after = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
            elif ask_message_cleanup == "daily":
                cleanup_after = (datetime.now(UTC) + timedelta(hours=24)).isoformat()
            # "never" -> cleanup_after stays None

            updates = {
                "askSlackChannel": slack_result.get("channel"),
                "askSlackTs": slack_result.get("ts"),
                "askSlackUserId": slack_user_id,
                "askMessageCleanup": ask_message_cleanup,
                "askTimezone": timezone,
                # Bot token looked up by company_id when updating message (no longer store user token)
            }
            if cleanup_after:
                updates["askCleanupAfter"] = cleanup_after

            request_repo.update(
                request_id=request_id,
                company_id=company_id,
                updates=updates,
            )
            logger.info(f"Stored Slack reference for ask {request_id}: channel={slack_result.get('channel')}, cleanup_after={cleanup_after}")

            # Strip sensitive metadata after successful Slack delivery
            # context_payload and askSlackTokenEncrypted are no longer needed
            # (title/description kept for timeout messages and Portal UI)
            try:
                request_repo.table.update_item(
                    Key={"PK": f"REQ#{request_id}", "SK": "METADATA"},
                    UpdateExpression="REMOVE context_payload, askSlackTokenEncrypted",
                )
            except Exception as strip_err:
                logger.warning(f"Failed to strip ask metadata for {request_id}: {strip_err}")
        except Exception as e:
            # Non-fatal - log and continue (timeout won't update Slack but flow works)
            logger.warning(f"Failed to store Slack message reference for ask {request_id}: {e}")

        # Send acknowledgment
        response = {
            "type": "created",
            "id": message_id,
            "payload": {
                "request_id": request_id,
                "status": "pending",
                "expires_at": decision_request.expires_at,
            },
        }
        _send_message(connection_id, endpoint_url, response)

        _emit_message_metric("ask", success=True)
        logger.info(f"Created ask request: {request_id}, sent to Slack user {slack_user_id}")

        return {"statusCode": 200}

    except Exception as e:
        logger.error(f"Error creating ask request: {e}", exc_info=True)
        return _send_error(
            connection_id, endpoint_url, message_id,
            "create_failed", f"Failed to create ask request: {str(e)}"
        )


def _handle_approve(connection_id: str, endpoint_url: str, message_id: str, payload: dict) -> dict:
    """
    Handle approve request (binary decision via Slack Approve/Deny buttons).

    Creates an approval request and sends it to the user's Slack DM with
    Approve/Deny buttons. Unlike ask, this doesn't require text input.
    Messages are deleted immediately after decision (no cleanup settings).

    Payload:
    {
        "action": "The action requiring approval",
        "context": "Additional context about the action",
        "timeout_seconds": 900
    }

    Requires the workspace to have Lassare bot installed and user's slack_user_id to be set.
    """
    from src.services.approve_slack_service import send_approval_dm_sync

    # Get company_id and Slack info from connection
    connection_info = _get_connection_info(connection_id)
    if not connection_info:
        return _send_error(
            connection_id, endpoint_url, message_id,
            "connection_not_found", "Connection not found - reconnect required"
        )

    # Lazy-load Slack info from Portal DynamoDB if not already on the connection
    connection_info = _ensure_slack_info(connection_id, connection_info)

    company_id = connection_info.get("company_id")
    slack_user_id = connection_info.get("slack_user_id")

    # Check if Slack user ID is configured
    if not slack_user_id:
        return _send_error(
            connection_id, endpoint_url, message_id,
            "slack_not_configured",
            "Slack user ID not set. Please ensure your Slack is connected in Portal settings."
        )

    # Validate required fields
    action = payload.get("action")
    if not action:
        return _send_error(connection_id, endpoint_url, message_id, "missing_action", "action is required")

    if len(action) > 500:
        return _send_error(connection_id, endpoint_url, message_id, "action_too_long", "action exceeds 500 characters")

    # Extract optional fields
    context = payload.get("context")
    if context and len(context) > 3000:
        return _send_error(connection_id, endpoint_url, message_id, "context_too_long", "context exceeds 3000 characters")

    # Default to 15 minutes (aligned with MCP/Lambda timeout)
    timeout_seconds = payload.get("timeout_seconds", 900)

    # Validate timeout
    if timeout_seconds < 60:
        timeout_seconds = 60
    elif timeout_seconds > 86400:
        timeout_seconds = 86400

    limit_result = get_limit_service().check_limits(company_id)
    if not limit_result.allowed:
        logger.warning(
            f"Rate limit exceeded for {company_id}",
            extra={"company_id": company_id, "error_code": limit_result.error_code, "usage": limit_result.usage},
        )
        return _send_error(
            connection_id, endpoint_url, message_id,
            limit_result.error_code or "RATE_LIMIT_EXCEEDED",
            limit_result.reason or "Rate limit exceeded",
        )

    try:
        # Generate request ID
        request_id = _generate_request_id("aprv")

        # Get services for request creation
        request_service, _, _ = _get_services()

        # Create metadata marking this as an approve request
        approve_metadata = {"request_type": "approve"}

        # Calculate expiration based on timeout_seconds
        custom_expires_at = (datetime.now(UTC) + timedelta(seconds=timeout_seconds)).isoformat()

        # Truncate action for title field (100 char limit)
        title = action[:97] + "..." if len(action) > 100 else action

        decision_request = request_service.create_decision_request(
            project_id="approve",
            project_name="Permission Request",
            environment="production",
            company_id=company_id,
            context_payload=approve_metadata,
            urgency="standard",
            assignees=[f"slack_user:{slack_user_id}"],
            title=title,
            description=context,
            metadata=approve_metadata,
            connection_id=connection_id,
            request_id=request_id,
            custom_expires_at=custom_expires_at,
        )

        # Send Slack DM with Approve/Deny buttons
        slack_result = send_approval_dm_sync(
            company_id=company_id,
            user_slack_id=slack_user_id,
            request_id=request_id,
            action=action,
            context=context,
        )

        if not slack_result.get("ok"):
            # Slack send failed - clean up and return error
            logger.error(f"Failed to send Slack DM for approve request {request_id}: {slack_result.get('error')}")
            return _send_error(
                connection_id, endpoint_url, message_id,
                "slack_send_failed",
                f"Failed to send Slack message: {slack_result.get('error', 'unknown error')}"
            )

        # Store Slack message reference for timeout updates
        try:
            request_repo = DecisionRequestRepository()
            request_repo.update(
                request_id=request_id,
                company_id=company_id,
                updates={
                    "approveSlackChannel": slack_result.get("channel"),
                    "approveSlackTs": slack_result.get("ts"),
                    "approveSlackUserId": slack_user_id,
                },
            )
            logger.info(f"Stored Slack reference for approve {request_id}: channel={slack_result.get('channel')}")
        except Exception as e:
            # Non-fatal - log and continue
            logger.warning(f"Failed to store Slack message reference for approve {request_id}: {e}")

        # Send acknowledgment
        response = {
            "type": "created",
            "id": message_id,
            "payload": {
                "request_id": request_id,
                "status": "pending",
                "expires_at": decision_request.expires_at,
            },
        }
        _send_message(connection_id, endpoint_url, response)

        _emit_message_metric("approve", success=True)
        logger.info(f"Created approve request: {request_id}, sent to Slack user {slack_user_id}")

        return {"statusCode": 200}

    except Exception as e:
        logger.error(f"Error creating approve request: {e}", exc_info=True)
        return _send_error(
            connection_id, endpoint_url, message_id,
            "create_failed", f"Failed to create approve request: {str(e)}"
        )


def _handle_get_status(connection_id: str, endpoint_url: str, message_id: str, payload: dict) -> dict:
    """
    Handle get_status request.

    Returns current status of a request.

    Payload:
    {
        "request_id": "req_abc123"
    }
    """
    request_id = payload.get("request_id")
    if not request_id:
        return _send_error(connection_id, endpoint_url, message_id, "missing_request_id", "request_id required")

    # Get request from DynamoDB
    request = _get_request(request_id)
    if not request:
        return _send_error(connection_id, endpoint_url, message_id, "not_found", f"Request not found: {request_id}")

    # Send status response
    response = {
        "type": "status",
        "id": message_id,
        "payload": {
            "request_id": request_id,
            "status": request.get("status", "pending"),
            "expires_at": request.get("expires_at"),
        },
    }

    # Include decision if resolved
    if request.get("status") in ("approved", "rejected", "answered"):
        response["payload"]["decision"] = request.get("decision")

    _send_message(connection_id, endpoint_url, response)

    _emit_message_metric("get_status", success=True)
    return {"statusCode": 200}


def _handle_cancel(connection_id: str, endpoint_url: str, message_id: str, payload: dict) -> dict:
    """
    Handle cancel request.

    Cancels a pending request. Mirrors admin cancel endpoint (admin_requests.py)
    with Slack updates, agent callback, and audit logging.

    Payload:
    {
        "request_id": "req_abc123"
    }
    """
    request_id = payload.get("request_id")
    if not request_id:
        return _send_error(connection_id, endpoint_url, message_id, "missing_request_id", "request_id required")

    # Get company_id from connection info
    connection_info = _get_connection_info(connection_id)
    if not connection_info:
        return _send_error(connection_id, endpoint_url, message_id, "not_found", "Connection not found")

    company_id = connection_info.get("company_id")
    if not company_id:
        return _send_error(connection_id, endpoint_url, message_id, "not_found", "No company_id in connection")

    # Use repository with correct keys (REQ#/METADATA)
    request_repo = DecisionRequestRepository()
    decision_request = request_repo.get(request_id, company_id)

    if not decision_request:
        return _send_error(connection_id, endpoint_url, message_id, "not_found", f"Request not found: {request_id}")

    # Check if already resolved
    if decision_request.status != "pending":
        return _send_error(
            connection_id, endpoint_url, message_id,
            "already_resolved", f"Request already resolved: {decision_request.status}"
        )

    # Cancel the request
    decided_at = datetime.now(UTC).isoformat()
    decided_by = f"sdk:{company_id}"

    request_repo.update(
        request_id=request_id,
        company_id=company_id,
        updates={
            "status": "cancelled",
            "decided_by": decided_by,
            "decided_at": decided_at,
            "failure_reason": "cancelled_by_sdk",
        },
    )

    # Trigger agent callback if configured (best-effort)
    if decision_request.callback_url:
        try:
            from src.services.agent_callback_service import AgentCallbackService

            callback_service = AgentCallbackService()
            callback_service.send_cancelled_callback(
                request=decision_request,
                decided_by=decided_by,
                decided_at=decided_at,
                reason="cancelled_by_sdk",
            )
        except Exception as e:
            logger.warning(f"Failed to send cancelled callback: {e}")

    # Update Slack messages (best-effort)
    try:
        from src.services.slack_message_service import update_all_slack_messages

        update_all_slack_messages(
            request_id=request_id,
            company_id=company_id,
            status="cancelled",
            title=decision_request.title,
            environment=decision_request.environment,
        )
    except Exception as e:
        logger.warning(f"Failed to update Slack messages for cancelled request {request_id}: {e}")

    # Log audit event (best-effort)
    try:
        from src.services.audit_service import EventType

        audit_service = AuditService()
        audit_service.log_event(
            request_id=request_id,
            company_id=company_id,
            event_type=EventType.CANCELLED,
            actor=decided_by,
            details={
                "reason": "cancelled_by_sdk",
                "decided_at": decided_at,
                "previous_status": "pending",
            },
            project_id=decision_request.project_id,
        )
    except Exception as e:
        logger.warning(f"Failed to log cancellation audit event: {e}")

    # Send confirmation
    response = {
        "type": "cancelled",
        "id": message_id,
        "payload": {
            "request_id": request_id,
            "status": "cancelled",
        },
    }
    _send_message(connection_id, endpoint_url, response)

    _emit_message_metric("cancel", success=True)
    logger.info(f"Cancelled request: {request_id}")

    return {"statusCode": 200}


def _handle_timeout(connection_id: str, endpoint_url: str, message_id: str, payload: dict) -> dict:
    """
    Handle timeout notification from SDK.

    Called by SDK when the client-side timeout (870s) triggers before Lambda dies (900s).
    This allows immediate Slack message update instead of waiting for timeout_monitor.

    Payload:
    {
        "request_id": "ask_abc123"
    }
    """
    request_id = payload.get("request_id")
    if not request_id:
        return _send_error(connection_id, endpoint_url, message_id, "missing_request_id", "request_id required")

    # Get company_id from connection info
    connection_info = _get_connection_info(connection_id)
    if not connection_info:
        logger.warning(f"Connection not found for timeout: {connection_id}")
        return {"statusCode": 200}

    company_id = connection_info.get("company_id")
    if not company_id:
        logger.warning(f"No company_id in connection for timeout: {connection_id}")
        return {"statusCode": 200}

    # Use repository to get properly converted DecisionRequest
    request_repo = DecisionRequestRepository()
    decision_request = request_repo.get(request_id, company_id)

    if not decision_request:
        # Request not found - might already be expired by timeout_monitor
        logger.info(f"Timeout request not found (may already be processed): {request_id}")
        return {"statusCode": 200}

    # Check if already resolved
    if decision_request.status != "pending":
        # Already resolved - nothing to do
        logger.info(f"Timeout for already resolved request: {request_id}, status={decision_request.status}")
        return {"statusCode": 200}

    try:
        # Update status to expired
        request_repo.update_status(request_id, "expired", company_id)
        logger.info(f"Marked request as expired: {request_id}")

        # Update/delete Slack message based on request type
        is_ask_request = request_id.startswith("ask_")
        is_approve_request = request_id.startswith("approve_")

        if is_ask_request and decision_request.ask_slack_channel and decision_request.ask_slack_ts:
            from src.services.ask_slack_service import build_timeout_blocks, update_message_with_bot_token

            timeout_blocks = build_timeout_blocks(
                request_id=request_id,
                question_text=decision_request.title or "Question",
            )
            result = update_message_with_bot_token(
                company_id=company_id,
                channel_id=decision_request.ask_slack_channel,
                message_ts=decision_request.ask_slack_ts,
                blocks=timeout_blocks,
                text="Question expired",
            )
            if result.get("ok"):
                logger.info(f"Updated Slack message for expired ask: {request_id}")
            else:
                logger.warning(f"Failed to update Slack for expired ask: {request_id}, error={result.get('error')}")

        elif is_approve_request:
            # Approve Slack fields aren't on the model — read raw DynamoDB item
            try:
                table = _get_table()
                raw = table.get_item(Key={"PK": f"REQ#{request_id}", "SK": "METADATA"}).get("Item", {})
                approve_channel = raw.get("approveSlackChannel")
                approve_ts = raw.get("approveSlackTs")
                if approve_channel and approve_ts:
                    from src.services.approve_slack_service import delete_message_sync
                    result = delete_message_sync(company_id, approve_channel, approve_ts)
                    if result.get("ok"):
                        logger.info(f"Deleted Slack message for expired approve: {request_id}")
                    else:
                        logger.warning(f"Failed to delete Slack for expired approve: {request_id}, error={result.get('error')}")
            except Exception as e:
                logger.warning(f"Failed to clean up approve Slack message for {request_id}: {e}")

        # Send acknowledgment to SDK
        response = {
            "type": "expired",
            "id": message_id,
            "payload": {
                "request_id": request_id,
                "status": "expired",
            },
        }
        _send_message(connection_id, endpoint_url, response)

        _emit_message_metric("timeout", success=True)
        logger.info(f"Expired request via SDK timeout: {request_id}")

        return {"statusCode": 200}

    except Exception as e:
        logger.error(f"Error processing timeout for {request_id}: {e}", exc_info=True)
        # Don't fail - SDK is about to disconnect anyway
        return {"statusCode": 200}


# Helper functions

def _get_connection_info(connection_id: str) -> dict | None:
    """Get connection info from DynamoDB."""
    try:
        table = _get_table()
        response = table.get_item(
            Key={
                "PK": f"CONNECTION#{connection_id}",
                "SK": "META",
            }
        )
        return response.get("Item")
    except ClientError as e:
        logger.warning(f"Failed to get connection info: {e}")
        return None


# Lazy-load Portal table for Slack info resolution
_portal_table = None


def _get_portal_table():
    """Lazy-load Portal DynamoDB table."""
    global _portal_table
    if _portal_table is None:
        env = os.getenv("ENVIRONMENT", "dev")
        portal_table_name = os.getenv("PORTAL_TABLE_NAME", f"lassare-portal-{env}")
        _portal_table = boto3.resource("dynamodb").Table(portal_table_name)
    return _portal_table


def _resolve_slack_info(company_id: str, key_id: str) -> dict | None:
    """
    Resolve Slack info by reading Portal's DynamoDB table directly.

    Reads three records:
    1. APIKEY record → created_by (user who owns the key)
    2. USER record → slackUserId, askMessageCleanup
    3. METADATA record → timezone (company-level)

    Returns dict with slack_user_id, ask_message_cleanup, timezone or None.
    """
    portal_table = _get_portal_table()

    try:
        # 1. Get API key record to find the user who created it
        key_response = portal_table.get_item(
            Key={"PK": f"COMPANY#{company_id}", "SK": f"APIKEY#{key_id}"},
            ProjectionExpression="created_by",
        )
        key_item = key_response.get("Item")
        if not key_item or not key_item.get("created_by"):
            logger.warning(f"API key {key_id} has no created_by for company {company_id}")
            return None

        user_id = key_item["created_by"]

        # 2. Get user record for Slack info
        user_response = portal_table.get_item(
            Key={"PK": f"COMPANY#{company_id}", "SK": f"USER#{user_id}"},
            ProjectionExpression="slackUserId, askMessageCleanup",
        )
        user_item = user_response.get("Item")
        if not user_item or not user_item.get("slackUserId"):
            logger.info(f"User {user_id} has no Slack configured for company {company_id}")
            return None

        # 3. Get company metadata for timezone
        meta_response = portal_table.get_item(
            Key={"PK": f"COMPANY#{company_id}", "SK": "METADATA"},
            ProjectionExpression="#tz",
            ExpressionAttributeNames={"#tz": "timezone"},
        )
        meta_item = meta_response.get("Item", {})

        return {
            "slack_user_id": user_item["slackUserId"],
            "ask_message_cleanup": user_item.get("askMessageCleanup", "daily"),
            "timezone": meta_item.get("timezone", "UTC"),
        }

    except ClientError as e:
        logger.error(f"Failed to resolve Slack info from Portal table: {e}")
        return None


def _ensure_slack_info(connection_id: str, connection_info: dict) -> dict:
    """
    Ensure connection_info has Slack fields, lazy-loading from Portal if needed.

    If slack_user_id is already present (e.g. from a previous call on this connection),
    returns connection_info as-is (fast path).

    If missing, resolves from Portal DynamoDB and updates the CONNECTION record
    so subsequent messages on the same connection skip the lookup.

    Returns enriched connection_info dict (may still lack slack_user_id if user
    has no Slack configured).
    """
    if connection_info.get("slack_user_id"):
        return connection_info

    company_id = connection_info.get("company_id")
    key_id = connection_info.get("key_id")
    if not company_id or not key_id:
        return connection_info

    slack_info = _resolve_slack_info(company_id, key_id)
    if not slack_info:
        return connection_info

    # Update CONNECTION record so subsequent messages skip this lookup
    try:
        table = _get_table()
        table.update_item(
            Key={"PK": f"CONNECTION#{connection_id}", "SK": "META"},
            UpdateExpression="SET slack_user_id = :sid, ask_message_cleanup = :amc, #tz = :tz",
            ExpressionAttributeNames={"#tz": "timezone"},
            ExpressionAttributeValues={
                ":sid": slack_info["slack_user_id"],
                ":amc": slack_info["ask_message_cleanup"],
                ":tz": slack_info["timezone"],
            },
        )
        logger.info(f"Cached Slack info on connection {connection_id}")
    except ClientError as e:
        logger.warning(f"Failed to cache Slack info on connection: {e}")

    # Merge into connection_info for this call
    connection_info["slack_user_id"] = slack_info["slack_user_id"]
    connection_info["ask_message_cleanup"] = slack_info["ask_message_cleanup"]
    connection_info["timezone"] = slack_info["timezone"]
    return connection_info


def _generate_request_id(prefix: str = "req") -> str:
    """Generate a unique request ID."""
    import uuid
    short_uuid = uuid.uuid4().hex[:12]
    return f"{prefix}_{short_uuid}"



def _get_request(request_id: str) -> dict | None:
    """Get request from DynamoDB."""
    try:
        table = _get_table()
        response = table.get_item(
            Key={
                "PK": f"REQ#{request_id}",
                "SK": "METADATA",
            }
        )
        return response.get("Item")
    except ClientError as e:
        logger.warning(f"Failed to get request: {e}")
        return None



def _send_message(connection_id: str, endpoint_url: str, message: dict) -> bool:
    """
    Send message to WebSocket connection.

    Returns True if successful, False if connection is gone.
    """
    try:
        client = _get_api_gateway_client(endpoint_url)
        client.post_to_connection(
            ConnectionId=connection_id,
            Data=json.dumps(message).encode("utf-8"),
        )
        return True
    except ClientError as e:
        error_code = e.response.get("Error", {}).get("Code")
        if error_code == "GoneException":
            logger.info(f"Connection gone: {connection_id}")
            return False
        logger.error(f"Failed to send message: {e}")
        return False


def _send_error(
    connection_id: str,
    endpoint_url: str,
    message_id: str | None,
    error_code: str,
    error_message: str,
) -> dict:
    """Send error message to client."""
    response = {
        "type": "error",
        "id": message_id,
        "payload": {
            "code": error_code,
            "message": error_message,
        },
    }
    _send_message(connection_id, endpoint_url, response)
    _emit_message_metric("error", success=False, error_code=error_code)
    return {"statusCode": 400}


def _emit_message_metric(message_type: str, success: bool, error_code: str | None = None) -> None:
    """Emit CloudWatch metric for WebSocket messages."""
    try:
        dimensions = {"MessageType": message_type}
        if error_code:
            dimensions["ErrorCode"] = error_code

        metrics.put_metric(
            metric_name="WebSocketMessages",
            value=1,
            unit=MetricUnit.COUNT,
            dimensions=dimensions,
        )

        if success:
            metrics.put_metric(
                metric_name="WebSocketMessageSuccess",
                value=1,
                unit=MetricUnit.COUNT,
                dimensions={"MessageType": message_type},
            )
    except Exception as e:
        logger.warning(f"Failed to emit metrics: {e}")
