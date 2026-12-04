"""
Microsoft Teams Interactive Events Handler Lambda

- Teams event handler Lambda for Bot Framework activities
- Bot Framework token validation (JWT from Microsoft)
- Approve/reject handler using DecisionService
- Task module for rejection comment
- Button click handler for deauthorized tenants

Responsibilities:
- Handle Bot Framework activity POST requests
- Validate JWT tokens from Bot Framework (issuer, audience, expiry)
- Handle approve/reject button clicks from Adaptive Cards
- Handle task module submissions for rejection comments
- Update Adaptive Cards after decision
- Return 200 OK within 5 seconds (Bot Framework requirement)

Bot Framework Activity Types:
- message: Regular messages (not used for approvals)
- invoke: Interactive card actions (Action.Submit)
- conversationUpdate: Bot installed/removed

Invoke Activity Names:
- adaptiveCard/action: Adaptive Card button click
- task/fetch: Task module fetch request
- task/submit: Task module submission
"""

import json
import logging
import os
from datetime import UTC, datetime
from typing import Any

import boto3
import httpx
import jwt
from jwt import PyJWKClient

from src.models.teams_auth import TeamsAuthStatus
from src.repositories.request_repo import DecisionRequestRepository, HumanApproverRepository
from src.repositories.teams_repo import get_teams_repo
from src.services.agent_callback_service import AgentCallbackService
from src.services.audit_service import AuditService
from src.services.decision_service import DecisionService
from src.utils.exceptions import (
    DecisionAlreadyMadeError,
    ForbiddenError,
    RequestExpiredError,
    ValidationError,
)

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Bot Framework OpenID configuration URL
BOT_FRAMEWORK_OPENID_CONFIG = "https://login.botframework.com/v1/.well-known/openidconfiguration"

# Valid issuers for Bot Framework tokens
VALID_ISSUERS = [
    "https://api.botframework.com",
    "https://sts.windows.net/d6d49420-f39b-4df7-a1dc-d59a935871db/",  # Bot Framework tenant
    "https://login.microsoftonline.com/d6d49420-f39b-4df7-a1dc-d59a935871db/v2.0",
]

# Cache for JWKS client
_jwks_client = None

# Initialize AWS clients
secrets_client = boto3.client("secretsmanager")
cloudwatch_client = boto3.client("cloudwatch")

# Initialize repositories and services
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
    Lambda handler for Teams Bot Framework activities.

    Must return 200 OK within 5 seconds (Bot Framework requirement).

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

        # Parse activity
        activity = json.loads(body) if body else {}

        # Extract headers for token validation
        headers = event.get("headers", {})
        auth_header = headers.get("Authorization") or headers.get("authorization")

        if not auth_header:
            logger.warning("Missing Authorization header")
            return {
                "statusCode": 401,
                "body": json.dumps({"error": "Missing Authorization header"}),
            }

        # Validate Bot Framework token
        token_validation_result = validate_bot_framework_token(auth_header, activity)
        if not token_validation_result["valid"]:
            logger.error(
                "Token validation failed",
                extra={
                    "error": token_validation_result.get("error"),
                    "activity_type": activity.get("type"),
                },
            )
            return {
                "statusCode": 401,
                "body": json.dumps({"error": token_validation_result.get("error", "Invalid token")}),
            }

        # Log activity receipt
        activity_type = activity.get("type")
        activity_name = activity.get("name")

        logger.info(
            json.dumps({
                "log_type": "teams_activity_received",
                "activity_type": activity_type,
                "activity_name": activity_name,
                "conversation_id": activity.get("conversation", {}).get("id"),
                "from_id": activity.get("from", {}).get("id"),
            })
        )

        # Publish metric
        _publish_metric("InteractionReceived", 1)

        # Route based on activity type
        if activity_type == "invoke":
            return handle_invoke_activity(activity)
        elif activity_type == "message":
            # Regular messages - acknowledge but don't process
            return {
                "statusCode": 200,
                "body": json.dumps({"type": "message", "text": ""}),
            }
        elif activity_type == "conversationUpdate":
            # Bot added/removed - store conversation reference for proactive messaging
            return handle_conversation_update(activity)
        else:
            logger.info(f"Unhandled activity type: {activity_type}")
            return {"statusCode": 200, "body": json.dumps({})}

    except Exception as e:
        logger.error(f"Error handling Teams activity: {e}", exc_info=True)
        return {
            "statusCode": 500,
            "body": json.dumps({"error": "Internal server error"}),
        }


def validate_bot_framework_token(auth_header: str, activity: dict) -> dict:
    """
    Validate Bot Framework JWT token.

    Validates:
    - Token signature using Bot Framework JWKS
    - Issuer: https://api.botframework.com or related
    - Audience: Lassare app client_id
    - Expiry: Token not expired

    Args:
        auth_header: Authorization header (Bearer token)
        activity: Bot Framework activity (for serviceUrl validation)

    Returns:
        Dict with 'valid' boolean and optional 'error' message
    """
    try:
        # Extract token from Bearer header
        if not auth_header.startswith("Bearer "):
            return {"valid": False, "error": "Invalid Authorization header format"}

        token = auth_header[7:]

        # Get app credentials for audience validation
        app_credentials = _get_app_credentials()
        if not app_credentials:
            return {"valid": False, "error": "Failed to get app credentials"}

        expected_audience = app_credentials["client_id"]

        # Get JWKS client
        jwks_client = _get_jwks_client()

        # Get signing key
        signing_key = jwks_client.get_signing_key_from_jwt(token)

        # Decode and validate token
        decoded = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=expected_audience,
            issuer=VALID_ISSUERS,
            options={
                "verify_exp": True,
                "verify_aud": True,
                "verify_iss": True,
            },
        )

        # Validate serviceUrl claim matches activity
        service_url = activity.get("serviceUrl")
        token_service_url = decoded.get("serviceurl")

        # Note: serviceUrl validation is optional but recommended
        # Some tokens may not include this claim
        if token_service_url and service_url:
            if not service_url.startswith(token_service_url.rstrip("/")):
                logger.warning(
                    f"serviceUrl mismatch: token={token_service_url}, activity={service_url}"
                )
                # Log but don't fail - this can vary in practice

        logger.debug(
            "Token validated successfully",
            extra={
                "issuer": decoded.get("iss"),
                "audience": decoded.get("aud"),
            },
        )

        return {"valid": True, "decoded": decoded}

    except jwt.ExpiredSignatureError:
        return {"valid": False, "error": "Token expired"}
    except jwt.InvalidAudienceError:
        return {"valid": False, "error": "Invalid audience"}
    except jwt.InvalidIssuerError:
        return {"valid": False, "error": "Invalid issuer"}
    except jwt.PyJWKClientError as e:
        logger.error(f"JWKS client error: {e}")
        return {"valid": False, "error": "Failed to get signing key"}
    except Exception as e:
        logger.error(f"Token validation error: {e}", exc_info=True)
        return {"valid": False, "error": str(e)}


def _get_jwks_client() -> PyJWKClient:
    """
    Get cached JWKS client for Bot Framework.

    Returns:
        PyJWKClient configured for Bot Framework
    """
    global _jwks_client

    if _jwks_client is None:
        # Fetch OpenID configuration to get JWKS URI
        try:
            with httpx.Client() as client:
                response = client.get(BOT_FRAMEWORK_OPENID_CONFIG)
                config = response.json()
                jwks_uri = config["jwks_uri"]

            _jwks_client = PyJWKClient(jwks_uri)
        except Exception as e:
            logger.error(f"Failed to get Bot Framework JWKS: {e}")
            # Fallback to default JWKS URI
            _jwks_client = PyJWKClient(
                "https://login.botframework.com/v1/.well-known/keys"
            )

    return _jwks_client


def _get_app_credentials() -> dict | None:
    """
    Get Teams app credentials from Secrets Manager.

    Returns:
        Dict with client_id, client_secret, bot_id or None
    """
    try:
        env = os.environ.get("ENVIRONMENT", "dev")
        secret_name = f"lassare/{env}/teams-app-credentials"

        response = secrets_client.get_secret_value(SecretId=secret_name)
        return json.loads(response["SecretString"])

    except Exception as e:
        logger.error(f"Failed to get Teams app credentials: {e}")
        return None


def handle_invoke_activity(activity: dict) -> dict[str, Any]:
    """
    Handle invoke activities from Adaptive Card interactions.

    Invoke Names:
    - adaptiveCard/action: Button click from Adaptive Card
    - task/fetch: Request to open task module
    - task/submit: Task module submission

    Args:
        activity: Bot Framework activity

    Returns:
        API Gateway response with invoke response
    """
    invoke_name = activity.get("name")

    if invoke_name == "adaptiveCard/action":
        return handle_adaptive_card_action(activity)
    elif invoke_name == "task/fetch":
        return handle_task_fetch(activity)
    elif invoke_name == "task/submit":
        return handle_task_submit(activity)
    else:
        logger.info(f"Unhandled invoke name: {invoke_name}")
        return {"statusCode": 200, "body": json.dumps({})}


def handle_adaptive_card_action(activity: dict) -> dict[str, Any]:
    """
    Handle Adaptive Card Action.Submit.

    Processes approve/reject button clicks from Adaptive Cards.

    Args:
        activity: Bot Framework activity with Action.Submit data

    Returns:
        API Gateway response with updated card
    """
    try:
        # Extract action data from activity.value
        value = activity.get("value", {})
        action_data = value.get("action", {})

        # Handle both nested and flat action data structures
        if isinstance(action_data, dict):
            action = action_data.get("action")
            request_id = action_data.get("request_id")
        else:
            # Flat structure: action and request_id at top level of value
            action = value.get("action")
            request_id = value.get("request_id")

        if not action or not request_id:
            logger.warning(
                "Missing action or request_id in invoke value",
                extra={"value": value},
            )
            return _create_invoke_response(
                status_code=400,
                body={"error": "Missing action or request_id"},
            )

        # Extract user info
        from_user = activity.get("from", {})
        user_id = from_user.get("id")
        user_name = from_user.get("name", "Teams User")

        # Extract conversation info
        conversation = activity.get("conversation", {})
        tenant_id = conversation.get("tenantId")

        # Get rejection comment from input field (if present)
        rejection_comment = value.get("rejection_comment", "")

        logger.info(
            f"Teams button click: action={action}, request_id={request_id}, user={user_name}",
            extra={
                "tenant_id": tenant_id,
                "user_id": user_id,
            },
        )

        # Check tenant authorization status
        teams_repo = get_teams_repo()
        teams_auth = teams_repo.get_by_tenant_id(tenant_id) if tenant_id else None

        if not teams_auth or teams_auth.status != TeamsAuthStatus.ACTIVE:
            # Tenant deauthorized - log and return error card
            logger.warning(
                "Teams interaction after deauthorization",
                extra={
                    "tenant_id": tenant_id,
                    "request_id": request_id,
                    "user_id": user_id,
                },
            )

            _publish_metric("InteractionAfterDeauth", 1)

            # Return error card
            error_card = _build_error_card(
                title="Teams Integration Disconnected",
                message="This Teams workspace has been disconnected from Lassare. "
                "Your decision cannot be recorded via Teams. "
                "Please use the web portal or check your email for an approval link.",
            )

            return _create_invoke_response(
                status_code=200,
                body={
                    "statusCode": 200,
                    "type": "application/vnd.microsoft.card.adaptive",
                    "value": error_card,
                },
            )

        # Get company_id from teams_auth
        company_id = teams_auth.company_id

        # Handle action
        if action == "approve":
            return handle_approve_action(
                request_id=request_id,
                user_id=user_id,
                user_name=user_name,
                tenant_id=tenant_id,
                company_id=company_id,
            )
        elif action == "reject":
            # Check if rejection comment is provided
            if not rejection_comment or not rejection_comment.strip():
                # Return task module to get comment
                return _create_task_fetch_response(
                    request_id=request_id,
                    title="Rejection Comment Required",
                )

            return handle_reject_action(
                request_id=request_id,
                user_id=user_id,
                user_name=user_name,
                tenant_id=tenant_id,
                company_id=company_id,
                comment=rejection_comment.strip(),
            )
        else:
            logger.warning(f"Unknown action: {action}")
            return _create_invoke_response(
                status_code=400,
                body={"error": f"Unknown action: {action}"},
            )

    except Exception as e:
        logger.error(f"Error handling adaptive card action: {e}", exc_info=True)
        return _create_invoke_response(
            status_code=500,
            body={"error": str(e)},
        )


def handle_approve_action(
    request_id: str,
    user_id: str,
    user_name: str,
    tenant_id: str,
    company_id: str,
) -> dict[str, Any]:
    """
    Handle approve button click.

    Args:
        request_id: DecisionRequest ID
        user_id: Teams user ID
        user_name: Teams user display name
        tenant_id: Microsoft tenant ID
        company_id: Lassare company ID

    Returns:
        Invoke response with updated card
    """
    try:
        # Format approver ID for Teams
        approver_id = f"teams_user:{user_id}"

        # Submit decision
        decision_service.submit_decision(
            request_id=request_id,
            decision="approved",
            decided_by=approver_id,
            decided_by_name=user_name,
            comment=None,
            company_id=company_id,
        )

        logger.info(
            f"Teams approval submitted: request={request_id}, by={user_name}",
            extra={"tenant_id": tenant_id, "company_id": company_id},
        )

        # Build success card
        success_card = _build_decision_card(
            status="approved",
            decided_by=user_name,
            decided_at=datetime.now(UTC).isoformat(),
        )

        return _create_invoke_response(
            status_code=200,
            body={
                "statusCode": 200,
                "type": "application/vnd.microsoft.card.adaptive",
                "value": success_card,
            },
        )

    except DecisionAlreadyMadeError:
        # Request already decided
        card = _build_decision_card(
            status="already_decided",
            message="This request has already been decided.",
        )
        return _create_invoke_response(
            status_code=200,
            body={
                "statusCode": 200,
                "type": "application/vnd.microsoft.card.adaptive",
                "value": card,
            },
        )

    except RequestExpiredError:
        # Request expired
        card = _build_decision_card(
            status="expired",
            message="This request has expired.",
        )
        return _create_invoke_response(
            status_code=200,
            body={
                "statusCode": 200,
                "type": "application/vnd.microsoft.card.adaptive",
                "value": card,
            },
        )

    except (ForbiddenError, ValidationError) as e:
        # Not authorized or validation error
        card = _build_error_card(
            title="Error",
            message=str(e),
        )
        return _create_invoke_response(
            status_code=200,
            body={
                "statusCode": 200,
                "type": "application/vnd.microsoft.card.adaptive",
                "value": card,
            },
        )

    except Exception as e:
        logger.error(f"Error submitting approval: {e}", exc_info=True)
        card = _build_error_card(
            title="Error",
            message="Failed to submit approval. Please try again.",
        )
        return _create_invoke_response(
            status_code=200,
            body={
                "statusCode": 200,
                "type": "application/vnd.microsoft.card.adaptive",
                "value": card,
            },
        )


def handle_reject_action(
    request_id: str,
    user_id: str,
    user_name: str,
    tenant_id: str,
    company_id: str,
    comment: str,
) -> dict[str, Any]:
    """
    Handle reject button click with comment.

    Args:
        request_id: DecisionRequest ID
        user_id: Teams user ID
        user_name: Teams user display name
        tenant_id: Microsoft tenant ID
        company_id: Lassare company ID
        comment: Rejection comment

    Returns:
        Invoke response with updated card
    """
    try:
        # Format approver ID for Teams
        approver_id = f"teams_user:{user_id}"

        # Submit decision
        decision_service.submit_decision(
            request_id=request_id,
            decision="rejected",
            decided_by=approver_id,
            decided_by_name=user_name,
            comment=comment,
            company_id=company_id,
        )

        logger.info(
            f"Teams rejection submitted: request={request_id}, by={user_name}",
            extra={"tenant_id": tenant_id, "company_id": company_id},
        )

        # Build success card
        success_card = _build_decision_card(
            status="rejected",
            decided_by=user_name,
            decided_at=datetime.now(UTC).isoformat(),
            comment=comment,
        )

        return _create_invoke_response(
            status_code=200,
            body={
                "statusCode": 200,
                "type": "application/vnd.microsoft.card.adaptive",
                "value": success_card,
            },
        )

    except DecisionAlreadyMadeError:
        card = _build_decision_card(
            status="already_decided",
            message="This request has already been decided.",
        )
        return _create_invoke_response(
            status_code=200,
            body={
                "statusCode": 200,
                "type": "application/vnd.microsoft.card.adaptive",
                "value": card,
            },
        )

    except RequestExpiredError:
        card = _build_decision_card(
            status="expired",
            message="This request has expired.",
        )
        return _create_invoke_response(
            status_code=200,
            body={
                "statusCode": 200,
                "type": "application/vnd.microsoft.card.adaptive",
                "value": card,
            },
        )

    except (ForbiddenError, ValidationError) as e:
        card = _build_error_card(
            title="Error",
            message=str(e),
        )
        return _create_invoke_response(
            status_code=200,
            body={
                "statusCode": 200,
                "type": "application/vnd.microsoft.card.adaptive",
                "value": card,
            },
        )

    except Exception as e:
        logger.error(f"Error submitting rejection: {e}", exc_info=True)
        card = _build_error_card(
            title="Error",
            message="Failed to submit rejection. Please try again.",
        )
        return _create_invoke_response(
            status_code=200,
            body={
                "statusCode": 200,
                "type": "application/vnd.microsoft.card.adaptive",
                "value": card,
            },
        )


def handle_task_fetch(activity: dict) -> dict[str, Any]:
    """
    Handle task/fetch to show rejection comment modal.

    Args:
        activity: Bot Framework activity

    Returns:
        Invoke response with task module configuration
    """
    value = activity.get("value", {})
    data = value.get("data", {})
    request_id = data.get("request_id", "")

    # Build task module card for rejection comment
    task_card = {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.4",
        "body": [
            {
                "type": "TextBlock",
                "text": "Please provide a reason for rejection:",
                "weight": "Bolder",
            },
            {
                "type": "Input.Text",
                "id": "rejection_comment",
                "placeholder": "Enter rejection reason...",
                "isMultiline": True,
                "maxLength": 500,
                "isRequired": True,
            },
        ],
        "actions": [
            {
                "type": "Action.Submit",
                "title": "Submit Rejection",
                "data": {
                    "action": "reject_with_comment",
                    "request_id": request_id,
                },
            },
        ],
    }

    return _create_invoke_response(
        status_code=200,
        body={
            "task": {
                "type": "continue",
                "value": {
                    "title": "Rejection Comment",
                    "height": "medium",
                    "width": "medium",
                    "card": {
                        "contentType": "application/vnd.microsoft.card.adaptive",
                        "content": task_card,
                    },
                },
            },
        },
    )


def handle_task_submit(activity: dict) -> dict[str, Any]:
    """
    Handle task/submit from rejection comment modal.

    Args:
        activity: Bot Framework activity

    Returns:
        Invoke response
    """
    value = activity.get("value", {})
    data = value.get("data", {})

    action = data.get("action")
    request_id = data.get("request_id")
    rejection_comment = data.get("rejection_comment", "")

    if action != "reject_with_comment" or not request_id:
        return _create_invoke_response(
            status_code=400,
            body={"error": "Invalid task submission"},
        )

    # Get user info
    from_user = activity.get("from", {})
    user_id = from_user.get("id")
    user_name = from_user.get("name", "Teams User")

    # Get tenant info
    conversation = activity.get("conversation", {})
    tenant_id = conversation.get("tenantId")

    # Get company_id from teams auth
    teams_repo = get_teams_repo()
    teams_auth = teams_repo.get_by_tenant_id(tenant_id) if tenant_id else None
    company_id = teams_auth.company_id if teams_auth else ""

    # Submit rejection
    return handle_reject_action(
        request_id=request_id,
        user_id=user_id,
        user_name=user_name,
        tenant_id=tenant_id,
        company_id=company_id,
        comment=rejection_comment,
    )


def _create_invoke_response(status_code: int, body: dict) -> dict[str, Any]:
    """
    Create API Gateway response for invoke activity.

    Args:
        status_code: HTTP status code
        body: Response body

    Returns:
        API Gateway response dict
    """
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
        },
        "body": json.dumps(body),
    }


def _create_task_fetch_response(request_id: str, title: str) -> dict[str, Any]:
    """
    Create response that triggers task/fetch to show modal.

    Args:
        request_id: Request ID to include in modal
        title: Modal title

    Returns:
        Invoke response
    """
    return _create_invoke_response(
        status_code=200,
        body={
            "task": {
                "type": "continue",
                "value": {
                    "title": title,
                    "height": "medium",
                    "width": "medium",
                    "url": None,  # Use card instead of URL
                },
            },
        },
    )


def _build_decision_card(
    status: str,
    decided_by: str | None = None,
    decided_at: str | None = None,
    comment: str | None = None,
    message: str | None = None,
) -> dict:
    """
    Build Adaptive Card showing decision result.

    Args:
        status: Decision status (approved/rejected/expired/already_decided)
        decided_by: User who made decision
        decided_at: ISO timestamp
        comment: Optional comment
        message: Optional message to display

    Returns:
        Adaptive Card JSON
    """
    status_config = {
        "approved": {"icon": "✅", "color": "Good", "text": "APPROVED"},
        "rejected": {"icon": "❌", "color": "Attention", "text": "REJECTED"},
        "expired": {"icon": "⏰", "color": "Warning", "text": "EXPIRED"},
        "already_decided": {"icon": "🔒", "color": "Light", "text": "ALREADY DECIDED"},
    }

    config = status_config.get(status, status_config["already_decided"])

    body = [
        {
            "type": "TextBlock",
            "text": f"{config['icon']} **{config['text']}**",
            "size": "Large",
            "color": config["color"],
        }
    ]

    if decided_by:
        body.append({
            "type": "TextBlock",
            "text": f"by {decided_by}",
            "spacing": "None",
        })

    if decided_at:
        body.append({
            "type": "TextBlock",
            "text": f"at {decided_at}",
            "size": "Small",
            "color": "Light",
        })

    if comment:
        body.append({
            "type": "TextBlock",
            "text": f"_Comment: {comment}_",
            "wrap": True,
            "spacing": "Medium",
        })

    if message:
        body.append({
            "type": "TextBlock",
            "text": message,
            "wrap": True,
            "spacing": "Medium",
        })

    return {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.4",
        "body": body,
    }


def _build_error_card(title: str, message: str) -> dict:
    """
    Build Adaptive Card showing error.

    Args:
        title: Error title
        message: Error message

    Returns:
        Adaptive Card JSON
    """
    return {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.4",
        "body": [
            {
                "type": "TextBlock",
                "text": f"⚠️ **{title}**",
                "size": "Medium",
                "color": "Attention",
            },
            {
                "type": "TextBlock",
                "text": message,
                "wrap": True,
                "spacing": "Medium",
            },
        ],
    }


def _publish_metric(metric_name: str, value: float) -> None:
    """
    Publish CloudWatch metric for Teams interactions.

    Args:
        metric_name: Metric name
        value: Metric value
    """
    try:
        cloudwatch_client.put_metric_data(
            Namespace="Lassare/Teams",
            MetricData=[
                {
                    "MetricName": metric_name,
                    "Value": value,
                    "Unit": "Count",
                }
            ],
        )
    except Exception as e:
        logger.warning(f"Failed to publish metric: {e}")


def handle_conversation_update(activity: dict) -> dict[str, Any]:
    """
    Handle conversationUpdate events when bot is installed/uninstalled.

    When a user or admin installs the bot, we receive a conversationUpdate
    with membersAdded. We store the conversation reference to enable
    proactive messaging later.

    Args:
        activity: Bot Framework conversationUpdate activity

    Returns:
        HTTP response dict
    """
    try:
        members_added = activity.get("membersAdded", [])
        members_removed = activity.get("membersRemoved", [])
        recipient = activity.get("recipient", {})
        bot_id = recipient.get("id", "")

        # Check if bot was added (not a user being added to conversation)
        bot_was_added = any(
            member.get("id") == bot_id for member in members_added
        )
        bot_was_removed = any(
            member.get("id") == bot_id for member in members_removed
        )

        if bot_was_added:
            # Bot was installed - store conversation reference
            return _handle_bot_installed(activity)
        elif bot_was_removed:
            # Bot was uninstalled - optionally clean up
            return _handle_bot_uninstalled(activity)
        else:
            # User added/removed from conversation - acknowledge
            logger.info("User membership change, not bot installation")
            return {"statusCode": 200, "body": json.dumps({})}

    except Exception as e:
        logger.error(f"Error handling conversationUpdate: {e}", exc_info=True)
        return {"statusCode": 200, "body": json.dumps({})}


def _handle_bot_installed(activity: dict) -> dict[str, Any]:
    """
    Handle bot installation - store conversation reference for proactive messaging.

    The conversation reference contains everything needed to send messages later:
    - serviceUrl: Bot Framework endpoint to send messages
    - conversationId: Unique ID for this conversation
    - userId: Azure AD user ID

    Args:
        activity: Bot Framework activity

    Returns:
        HTTP response dict
    """
    try:
        conversation = activity.get("conversation", {})
        from_user = activity.get("from", {})
        service_url = activity.get("serviceUrl", "")

        conversation_id = conversation.get("id", "")
        tenant_id = conversation.get("tenantId", "")
        user_id = from_user.get("id", "")
        user_name = from_user.get("name", "")
        aad_object_id = from_user.get("aadObjectId", "")

        # Build conversation reference
        conversation_reference = {
            "serviceUrl": service_url,
            "conversationId": conversation_id,
            "tenantId": tenant_id,
            "userId": user_id,
            "userAadId": aad_object_id,
            "userName": user_name,
            "bot": activity.get("recipient", {}),
            "channelId": activity.get("channelId", "msteams"),
            "installedAt": datetime.now(UTC).isoformat(),
        }

        logger.info(
            json.dumps({
                "log_type": "teams_bot_installed",
                "tenant_id": tenant_id,
                "user_id": user_id,
                "aad_object_id": aad_object_id,
                "conversation_id": conversation_id,
            })
        )

        # Store in DynamoDB for later proactive messaging
        # Key: TEAMS_CONV#{tenant_id}#{user_aad_id}
        # This allows lookup by Azure AD user ID when sending notifications
        if aad_object_id and tenant_id:
            _store_conversation_reference(
                tenant_id=tenant_id,
                user_aad_id=aad_object_id,
                conversation_reference=conversation_reference,
            )

        _publish_metric("BotInstalled", 1)

        return {"statusCode": 200, "body": json.dumps({})}

    except Exception as e:
        logger.error(f"Error handling bot installation: {e}", exc_info=True)
        return {"statusCode": 200, "body": json.dumps({})}


def _handle_bot_uninstalled(activity: dict) -> dict[str, Any]:
    """
    Handle bot uninstallation - optionally clean up stored references.

    Args:
        activity: Bot Framework activity

    Returns:
        HTTP response dict
    """
    conversation = activity.get("conversation", {})
    from_user = activity.get("from", {})

    tenant_id = conversation.get("tenantId", "")
    aad_object_id = from_user.get("aadObjectId", "")

    logger.info(
        json.dumps({
            "log_type": "teams_bot_uninstalled",
            "tenant_id": tenant_id,
            "aad_object_id": aad_object_id,
        })
    )

    # Optionally remove conversation reference
    # For now, we keep it (user might reinstall)
    _publish_metric("BotUninstalled", 1)

    return {"statusCode": 200, "body": json.dumps({})}


def _store_conversation_reference(
    tenant_id: str,
    user_aad_id: str,
    conversation_reference: dict,
) -> None:
    """
    Store conversation reference in DynamoDB for proactive messaging.

    The reference is stored with a composite key that allows lookup by
    tenant_id + user's Azure AD Object ID.

    Args:
        tenant_id: Microsoft tenant ID
        user_aad_id: User's Azure AD Object ID
        conversation_reference: Full conversation reference dict
    """
    try:
        table_name = os.environ.get("PORTAL_TABLE_NAME", "lassare-portal-dev")
        dynamodb = boto3.resource("dynamodb")
        table = dynamodb.Table(table_name)

        # Store with composite key for efficient lookup
        item = {
            "PK": f"TEAMS_CONV#{tenant_id}",
            "SK": f"USER#{user_aad_id}",
            "conversation_reference": json.dumps(conversation_reference),
            "tenant_id": tenant_id,
            "user_aad_id": user_aad_id,
            "service_url": conversation_reference.get("serviceUrl"),
            "conversation_id": conversation_reference.get("conversationId"),
            "installed_at": conversation_reference.get("installedAt"),
            "updated_at": datetime.now(UTC).isoformat(),
            "entity_type": "teams_conversation",
        }

        table.put_item(Item=item)

        logger.info(
            f"Stored Teams conversation reference for user {user_aad_id} in tenant {tenant_id}"
        )

    except Exception as e:
        logger.error(f"Failed to store conversation reference: {e}", exc_info=True)
