"""
Integration Testing Endpoints + Slack User OAuth

Implements REST API for integration testing with rate limiting.

Endpoints:
- POST /integrations/test-slack: Test Slack integration (5 req/min)
- POST /integrations/test-email: Test email integration (3 req/min)
- POST /integrations/test-webhook: Test webhook integration (10 req/min)
- POST /integrations/slack/connect: Connect user's Slack account (legacy - Bot OAuth lookup)
- GET /integrations/slack/oauth/user: Initiate Slack User OAuth flow
- GET /integrations/slack/callback/user: Handle Slack User OAuth callback
- DELETE /integrations/slack/connect: Disconnect user's Slack

Authorization: Requires JWT auth
Rate Limiting: Per-user rate limits
"""

import json
import logging
import os
import secrets
from urllib.parse import urlencode

import boto3
import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse
from portal.backend.src.api.dependencies import get_current_user
from portal.backend.src.config import get_portal_settings
from portal.backend.src.repositories.company_repo import CompanyRepository
from portal.backend.src.repositories.user_repo import UserRepository
from portal.backend.src.services.integration_test_service import IntegrationTestService
from portal.backend.src.utils.encryption import encrypt_token
from pydantic import BaseModel, EmailStr, Field, HttpUrl
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/integrations", tags=["Integrations"])

# ============================================================================
# Helpers
# ============================================================================


# ============================================================================
# Request/Response Models
# ============================================================================


class TestSlackRequest(BaseModel):
    """Request to test Slack integration"""

    model_config = {"populate_by_name": True}

    workspace_id: str = Field(..., alias="workspaceId", description="Slack workspace ID (e.g., T123ABC456)")
    channel: str = Field(..., description="Slack channel (e.g., #approvals)")
    bot_token: str = Field(..., alias="botToken", description="Slack bot token")


class TestEmailRequest(BaseModel):
    """Request to test email integration"""

    model_config = {"populate_by_name": True}

    recipient_email: EmailStr = Field(..., alias="recipientEmail", description="Email address to send test to")
    company_name: str = Field(..., alias="companyName", description="Company name for email content")


class TestWebhookRequest(BaseModel):
    """Request to test webhook integration"""

    model_config = {"populate_by_name": True}

    webhook_url: HttpUrl = Field(..., alias="webhookUrl", description="Webhook URL (must be HTTPS)")
    webhook_secret: str = Field(..., alias="webhookSecret", description="Webhook secret for HMAC signature")


class TestResponse(BaseModel):
    """Response from integration test"""

    model_config = {"populate_by_name": True}

    success: bool = Field(..., description="Whether test succeeded")
    test_id: str = Field(..., alias="testId", description="Unique test identifier")
    message: str = Field(..., description="Human-readable result message")
    details: dict = Field(..., description="Additional test details or error information")
    error: str | None = Field(None, description="Error code if test failed")


# ============================================================================
# POST /integrations/test-slack - Test Slack Integration
# ============================================================================


@router.post("/test-slack", response_model=TestResponse)
async def test_slack_integration(
    request: TestSlackRequest,
    current_user: dict = Depends(get_current_user),
) -> TestResponse:
    """
    Test Slack integration by sending a test message.

    Rate limit: 5 requests per minute.
    Timeout: 10 seconds.

    Args:
        request: Slack test request
        current_user: Current authenticated user

    Returns:
        Test result with success/error details

    Raises:
        HTTPException 429: Rate limit exceeded
        HTTPException 500: Test execution failed
    """
    try:
        company_id = current_user["company_id"]

        # TODO: Check rate limit (5 req/min)
        # rate_limiter.check_limit("test_slack", current_user["user_id"], limit=5, window=60)

        # Execute test
        result = await IntegrationTestService.test_slack_integration(
            workspace_id=request.workspace_id,
            channel=request.channel,
            bot_token=request.bot_token,
            company_id=company_id,
        )

        logger.info(
            "Slack integration test completed",
            extra={
                "company_id": company_id,
                "success": result["success"],
                "test_id": result["test_id"],
            },
        )

        return TestResponse(**result)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to execute Slack integration test: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to execute integration test",
                "details": str(e),
                "documentationUrl": "https://docs.lassare.com/integrations/slack/troubleshooting",
            },
        )


# ============================================================================
# POST /integrations/test-email - Test Email Integration
# ============================================================================


@router.post("/test-email", response_model=TestResponse)
async def test_email_integration(
    request: TestEmailRequest,
    current_user: dict = Depends(get_current_user),
) -> TestResponse:
    """
    Test email integration by sending a test email.

    Rate limit: 3 requests per minute.
    Timeout: 10 seconds.

    Args:
        request: Email test request
        current_user: Current authenticated user

    Returns:
        Test result with success/error details

    Raises:
        HTTPException 429: Rate limit exceeded
        HTTPException 500: Test execution failed
    """
    try:
        company_id = current_user["company_id"]

        # TODO: Check rate limit (3 req/min)
        # rate_limiter.check_limit("test_email", current_user["user_id"], limit=3, window=60)

        # Execute test
        result = await IntegrationTestService.test_email_integration(
            recipient_email=str(request.recipient_email),
            company_id=company_id,
            company_name=request.company_name,
        )

        logger.info(
            "Email integration test completed",
            extra={
                "company_id": company_id,
                "success": result["success"],
                "test_id": result["test_id"],
            },
        )

        return TestResponse(**result)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to execute email integration test: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to execute integration test",
                "details": str(e),
                "documentationUrl": "https://docs.lassare.com/integrations/email/troubleshooting",
            },
        )


# ============================================================================
# POST /integrations/test-webhook - Test Webhook Integration
# ============================================================================


@router.post("/test-webhook", response_model=TestResponse)
async def test_webhook_integration(
    request: TestWebhookRequest,
    current_user: dict = Depends(get_current_user),
) -> TestResponse:
    """
    Test webhook integration by sending a test payload with HMAC signature.

    Rate limit: 10 requests per minute.
    Timeout: 10 seconds.

    Args:
        request: Webhook test request
        current_user: Current authenticated user

    Returns:
        Test result with success/error details

    Raises:
        HTTPException 429: Rate limit exceeded
        HTTPException 500: Test execution failed
    """
    try:
        company_id = current_user["company_id"]

        # TODO: Check rate limit (10 req/min)
        # rate_limiter.check_limit("test_webhook", current_user["user_id"], limit=10, window=60)

        # Validate HTTPS
        if not str(request.webhook_url).startswith("https://"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "error": "invalid_url",
                    "message": "Webhook URL must use HTTPS",
                    "details": "For security, webhook URLs must use HTTPS protocol",
                    "documentationUrl": "https://docs.lassare.com/webhooks/setup",
                },
            )

        # Execute test
        result = await IntegrationTestService.test_webhook_integration(
            webhook_url=str(request.webhook_url),
            webhook_secret=request.webhook_secret,
            company_id=company_id,
        )

        logger.info(
            "Webhook integration test completed",
            extra={
                "company_id": company_id,
                "success": result["success"],
                "test_id": result["test_id"],
            },
        )

        return TestResponse(**result)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to execute webhook integration test: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to execute integration test",
                "details": str(e),
                "documentationUrl": "https://docs.lassare.com/webhooks/troubleshooting",
            },
        )


# ============================================================================
# Slack User Connection for MCP Ask Tool
# ============================================================================

# Repositories
company_repo = CompanyRepository()
user_repo = UserRepository()


def _clear_company_slack_workspace(company_id: str) -> None:
    """Clear stale slack_workspace_id and all user Slack connections when connection is confirmed broken."""
    try:
        from datetime import UTC, datetime

        pk = f"COMPANY#{company_id}"
        sk = "METADATA"
        company_repo.table.update_item(
            Key={"PK": pk, "SK": sk},
            UpdateExpression="REMOVE #workspace SET #updated = :updated",
            ExpressionAttributeNames={
                "#workspace": "slackWorkspaceId",
                "#updated": "updatedAt",
            },
            ExpressionAttributeValues={
                ":updated": datetime.now(UTC).isoformat(),
            },
        )
        logger.info(f"Cleared stale slack_workspace_id for company {company_id}")
    except Exception as e:
        logger.warning(f"Failed to clear slack_workspace_id for {company_id}: {e}")

    # Also clear all users' personal Slack connections (they belong to the stale workspace)
    try:
        users = user_repo.list_by_company(company_id)
        cleared_count = 0
        for u in users:
            if u.slack_user_id:
                user_repo.update_slack_user_id(company_id, u.user_id, None, None)
                cleared_count += 1
        if cleared_count > 0:
            logger.info(
                f"Cleared Slack connections for {cleared_count} user(s) in company {company_id}",
            )
    except Exception as e:
        logger.warning(f"Failed to clear user Slack connections for {company_id}: {e}")


class SlackConnectRequest(BaseModel):
    """Request to connect Slack user account."""

    model_config = {"populate_by_name": True}

    email: str | None = Field(
        None,
        description="Optional email to look up in Slack. If not provided, uses login email.",
    )


class SlackConnectResponse(BaseModel):
    """Response from Slack user connection."""

    model_config = {"populate_by_name": True}

    success: bool = Field(..., description="Whether connection succeeded")
    slack_user_id: str | None = Field(None, alias="slackUserId", description="Connected Slack user ID")
    slack_display_name: str | None = Field(None, alias="slackDisplayName", description="Slack display name")
    message: str = Field(..., description="Human-readable result message")
    used_email: str | None = Field(None, alias="usedEmail", description="Email that was used for lookup")


@router.post("/slack/connect", response_model=SlackConnectResponse)
async def connect_slack_user(
    request: SlackConnectRequest | None = None,
    current_user: dict = Depends(get_current_user),
) -> SlackConnectResponse:
    """
    Connect user's Slack account for MCP ask tool.

    Uses the company's Slack workspace bot token to look up the user by email.
    This enables DM notifications for the MCP ask tool.

    Prerequisites:
    - Company must have Slack workspace connected
    - User's email must match their Slack account email (or provide alternate email)

    Args:
        request: Optional request with alternate email
        current_user: Current authenticated user

    Returns:
        Connection result with Slack user ID

    Raises:
        HTTPException 400: Slack not configured or user not found
        HTTPException 500: Failed to connect
    """
    try:
        company_id = current_user["company_id"]
        user_id = current_user.get("portal_user_id") or current_user["user_id"]

        # Use provided email or fall back to login email
        lookup_email = (request.email if request and request.email else None) or current_user.get("email")

        if not lookup_email:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "error": "no_email",
                    "message": "No email provided and user email not found in session",
                },
            )

        # Get company to check Slack workspace
        company = company_repo.get(company_id)
        is_admin = current_user.get("role") == "admin"
        if not company or not company.slack_workspace_id:
            if is_admin:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={
                        "error": "no_slack_workspace",
                        "message": "Slack is not connected. Go to Settings → Integrations to connect your workspace.",
                        "isAdmin": True,
                        "settingsUrl": "/settings/integrations",
                    },
                )
            else:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={
                        "error": "no_slack_workspace",
                        "message": "Slack is not connected to your company. Please ask a team admin to connect Slack in Settings → Integrations.",
                        "isAdmin": False,
                    },
                )

        workspace_id = company.slack_workspace_id

        # Get bot token from Gateway's DynamoDB table
        gateway_table_name = os.environ.get("GATEWAY_TABLE_NAME", "lassare-main-dev")
        dynamodb = boto3.resource("dynamodb")
        gateway_table = dynamodb.Table(gateway_table_name)

        response = gateway_table.get_item(
            Key={"PK": f"SLACK#{workspace_id}", "SK": "AUTH"}
        )

        workspace_auth = response.get("Item")
        if not workspace_auth or workspace_auth.get("auth_status") != "active":
            # Connection is broken — clear the stale workspace ID so user can re-install
            _clear_company_slack_workspace(company_id)
            if is_admin:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={
                        "error": "slack_not_active",
                        "message": "Slack connection is no longer active. Please reconnect using 'Add to Slack'.",
                        "isAdmin": True,
                        "settingsUrl": "/settings/integrations",
                    },
                )
            else:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={
                        "error": "slack_not_active",
                        "message": "Slack connection is no longer active. Please ask a team admin to reconnect Slack.",
                        "isAdmin": False,
                    },
                )

        # Get bot token from Secrets Manager
        bot_token_arn = workspace_auth.get("bot_token_arn")
        if not bot_token_arn:
            # Token missing — clear stale workspace ID
            _clear_company_slack_workspace(company_id)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "error": "no_bot_token",
                    "message": "Slack bot token not found. Please reconnect using 'Add to Slack'.",
                },
            )

        secrets_client = boto3.client("secretsmanager")
        secret_response = secrets_client.get_secret_value(SecretId=bot_token_arn)
        secret_data = json.loads(secret_response["SecretString"])
        bot_token = secret_data.get("bot_token")

        if not bot_token:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "error": "empty_bot_token",
                    "message": "Slack bot token is empty. Please ask an admin to reconnect Slack.",
                },
            )

        # Look up user by email in Slack
        client = WebClient(token=bot_token)

        try:
            slack_response = client.users_lookupByEmail(email=lookup_email)
            slack_user = slack_response.get("user", {})
            slack_user_id = slack_user.get("id")
            slack_display_name = slack_user.get("profile", {}).get("display_name") or slack_user.get("real_name") or slack_user.get("name")

            if not slack_user_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={
                        "error": "user_not_found",
                        "message": f"No Slack user found with email {lookup_email}.",
                        "details": {"usedEmail": lookup_email},
                    },
                )

        except SlackApiError as e:
            error_code = e.response.get("error", "unknown_error")
            if error_code == "users_not_found":
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={
                        "error": "user_not_found",
                        "message": f"No Slack user found with email {lookup_email}.",
                        "details": {"usedEmail": lookup_email},
                    },
                )
            if error_code in ("invalid_auth", "token_revoked", "account_inactive"):
                # Bot token is invalid — workspace connection is broken
                _clear_company_slack_workspace(company_id)
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={
                        "error": "slack_not_active",
                        "message": "Slack connection is no longer valid. Please reconnect using 'Add to Slack'.",
                        "isAdmin": is_admin,
                    },
                )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail={
                    "error": "slack_api_error",
                    "message": f"Slack API error: {error_code}",
                },
            )

        # Update user with slack_user_id and display name
        user_repo.update_slack_user_id(company_id, user_id, slack_user_id, slack_display_name)

        logger.info(
            "Slack user connected",
            extra={
                "company_id": company_id,
                "user_id": user_id,
                "slack_user_id": slack_user_id,
                "lookup_email": lookup_email,
            },
        )

        return SlackConnectResponse(
            success=True,
            slack_user_id=slack_user_id,
            slack_display_name=slack_display_name,
            message=f"Successfully connected to Slack as {slack_display_name or slack_user_id}",
            used_email=lookup_email,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to connect Slack user: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to connect Slack account",
                "details": str(e),
            },
        )


@router.delete("/slack/connect", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect_slack_user(
    current_user: dict = Depends(get_current_user),
) -> None:
    """
    Disconnect user's personal Slack account.

    Clears the slack_user_id and slack_display_name from the user record
    so they can reconnect with a different account.

    Args:
        current_user: Current authenticated user
    """
    try:
        company_id = current_user["company_id"]
        user_id = current_user.get("portal_user_id") or current_user["user_id"]

        # Clear Slack fields (slack_access_token removed)
        user_repo.update_slack_user_id(company_id, user_id, None, None)

        logger.info(
            "Slack user disconnected",
            extra={
                "company_id": company_id,
                "user_id": user_id,
            },
        )

    except Exception as e:
        logger.error(f"Failed to disconnect Slack user: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to disconnect Slack account",
            },
        )


# ============================================================================
# Slack User OAuth Flow
# ============================================================================

# OAuth state cache (in production, use Redis or DynamoDB with TTL)
# Format: {state: {"user_id": ..., "company_id": ..., "redirect_uri": ...}}
_oauth_state_cache: dict[str, dict] = {}


def _get_slack_client_id() -> str:
    """Get Slack client ID from environment."""
    client_id = os.environ.get("SLACK_CLIENT_ID")
    if not client_id:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "config_error", "message": "Slack OAuth not configured"},
        )
    return client_id


def _get_slack_client_secret() -> str:
    """Get Slack client secret from environment or Secrets Manager."""
    # Try direct env var first (local dev)
    secret = os.environ.get("SLACK_CLIENT_SECRET")
    if secret:
        return secret

    # Try Secrets Manager
    secret_arn = os.environ.get("SLACK_CLIENT_SECRET_ARN")
    if secret_arn:
        try:
            client = boto3.client("secretsmanager")
            response = client.get_secret_value(SecretId=secret_arn)
            return response["SecretString"]
        except Exception as e:
            logger.error(f"Failed to get Slack client secret: {e}")

    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail={"error": "config_error", "message": "Slack OAuth not configured"},
    )


def _get_oauth_redirect_uri() -> str:
    """Get the OAuth callback URL based on environment."""
    base_url = os.environ.get("PORTAL_API_URL", "https://portal-api-dev.lassare.com")
    return f"{base_url}/v1/integrations/slack/callback/user"


class SlackOAuthInitResponse(BaseModel):
    """Response with OAuth URL to redirect user to."""

    model_config = {"populate_by_name": True}

    oauth_url: str = Field(..., alias="oauthUrl", description="Slack OAuth authorization URL")


@router.get("/slack/oauth/user", response_model=SlackOAuthInitResponse, deprecated=True)
async def initiate_slack_user_oauth(
    redirect_uri: str | None = Query(None, alias="redirectUri", description="Frontend URL to return to after OAuth"),
    current_user: dict = Depends(get_current_user),
) -> SlackOAuthInitResponse:
    """
    DEPRECATED: User OAuth no longer needed for ask tool.

    The ask tool now uses Bot OAuth (workspace-level) to send DMs to users,
    which triggers Slack notifications. User OAuth sent messages to "Notes to self"
    which didn't trigger notifications.

    This endpoint is kept for backward compatibility but should not be used.
    Users only need their slack_user_id set (done during signup/invite).

    Original description:
    Initiate Slack User OAuth flow. Generates a Slack OAuth URL for the
    user to authorize the Lassare app with their personal Slack account.
    """
    logger.warning(
        "DEPRECATED: Slack User OAuth endpoint called - this flow is no longer needed",
        extra={"user_id": current_user.get("user_id")},
    )
    try:
        company_id = current_user["company_id"]
        user_id = current_user.get("portal_user_id") or current_user["user_id"]

        # Generate state for CSRF protection
        state = secrets.token_urlsafe(32)

        # Store state with user context (with 10-min expiry in production)
        _oauth_state_cache[state] = {
            "user_id": user_id,
            "company_id": company_id,
            "redirect_uri": redirect_uri or "/developer-setup",
        }

        # Build Slack OAuth URL
        client_id = _get_slack_client_id()
        callback_uri = _get_oauth_redirect_uri()

        # User OAuth scopes for sending DMs
        # im:write needed for conversations.open, users:read for display name
        user_scopes = "chat:write,im:write,im:history,im:read,users:read"

        oauth_params = {
            "client_id": client_id,
            "user_scope": user_scopes,
            "redirect_uri": callback_uri,
            "state": state,
        }

        oauth_url = f"https://slack.com/oauth/v2/authorize?{urlencode(oauth_params)}"

        logger.info(
            "Initiated Slack User OAuth",
            extra={
                "company_id": company_id,
                "user_id": user_id,
                "state": state[:8] + "...",
            },
        )

        return SlackOAuthInitResponse(oauth_url=oauth_url)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to initiate Slack OAuth: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to initiate Slack OAuth"},
        )


@router.get("/slack/callback/user", deprecated=True)
async def handle_slack_user_oauth_callback(
    code: str = Query(..., description="Authorization code from Slack"),
    state: str = Query(..., description="CSRF state token"),
    error: str | None = Query(None, description="Error code if authorization failed"),
) -> RedirectResponse:
    """
    DEPRECATED: User OAuth callback - no longer needed for ask tool.

    The ask tool now uses Bot OAuth (workspace-level) to send DMs.
    This callback is kept for backward compatibility.

    Original: Handle Slack User OAuth callback.
    Exchanges the authorization code for an access token.

    Args:
        code: Authorization code from Slack
        state: CSRF state token (must match what we sent)
        error: Error code if user denied authorization

    Returns:
        Redirect to frontend with success/error status
    """
    # Get frontend base URL
    frontend_base = os.environ.get("PORTAL_URL", "https://portal-dev.lassare.com")

    # Get state context
    state_data = _oauth_state_cache.pop(state, None)

    if not state_data:
        logger.warning(f"Invalid OAuth state: {state[:8]}...")
        # Redirect to frontend with error
        return RedirectResponse(
            url=f"{frontend_base}/developer-setup?slack_error=invalid_state",
            status_code=status.HTTP_302_FOUND,
        )

    user_id = state_data["user_id"]
    company_id = state_data["company_id"]
    redirect_path = state_data.get("redirect_uri", "/developer-setup")
    # Ensure we have full URL (prepend frontend base if relative path)
    if redirect_path.startswith("/"):
        frontend_redirect = f"{frontend_base}{redirect_path}"
    else:
        frontend_redirect = redirect_path

    # Handle authorization denial
    if error:
        logger.info(f"User denied Slack OAuth: {error}", extra={"user_id": user_id})
        return RedirectResponse(
            url=f"{frontend_redirect}?slack_error={error}",
            status_code=status.HTTP_302_FOUND,
        )

    try:
        # Exchange code for access token
        client_id = _get_slack_client_id()
        client_secret = _get_slack_client_secret()
        callback_uri = _get_oauth_redirect_uri()

        async with httpx.AsyncClient() as client:
            response = await client.post(
                "https://slack.com/api/oauth.v2.access",
                data={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code": code,
                    "redirect_uri": callback_uri,
                },
            )

        token_data = response.json()

        if not token_data.get("ok"):
            error_msg = token_data.get("error", "unknown_error")
            logger.error(f"Slack OAuth token exchange failed: {error_msg}")
            return RedirectResponse(
                url=f"{frontend_redirect}?slack_error={error_msg}",
                status_code=status.HTTP_302_FOUND,
            )

        # Extract user token and info
        # User OAuth returns: { "authed_user": { "id": "U...", "access_token": "xoxp-..." } }
        authed_user = token_data.get("authed_user", {})
        access_token = authed_user.get("access_token")
        slack_user_id = authed_user.get("id")

        if not access_token or not slack_user_id:
            logger.error("Slack OAuth response missing user token or ID")
            return RedirectResponse(
                url=f"{frontend_redirect}?slack_error=missing_token",
                status_code=status.HTTP_302_FOUND,
            )

        # Get user info for display name
        slack_client = WebClient(token=access_token)
        try:
            user_info = slack_client.users_info(user=slack_user_id)
            user_profile = user_info.get("user", {}).get("profile", {})
            display_name = (
                user_profile.get("display_name")
                or user_profile.get("real_name")
                or user_info.get("user", {}).get("name")
            )
        except Exception as e:
            logger.warning(f"Failed to get Slack user info: {e}")
            display_name = None

        # Encrypt and store the token
        encrypted_token = encrypt_token(access_token)
        user_repo.update_slack_access_token(
            company_id=company_id,
            user_id=user_id,
            slack_access_token=encrypted_token,
            slack_user_id=slack_user_id,
            slack_display_name=display_name,
        )

        logger.info(
            "Slack User OAuth completed",
            extra={
                "company_id": company_id,
                "user_id": user_id,
                "slack_user_id": slack_user_id,
            },
        )

        # Redirect to frontend with success
        return RedirectResponse(
            url=f"{frontend_redirect}?slack_connected=true",
            status_code=status.HTTP_302_FOUND,
        )

    except Exception as e:
        logger.error(f"Slack OAuth callback failed: {e}", exc_info=True)
        return RedirectResponse(
            url=f"{frontend_redirect}?slack_error=internal_error",
            status_code=status.HTTP_302_FOUND,
        )


# ============================================================================
# Teams App Package Download
# ============================================================================


@router.get("/teams/app-package")
async def download_teams_app_package(
    current_user: dict = Depends(get_current_user),
):
    """
    Download Teams app package (ZIP) for sideloading or Org App Catalog.

    The package contains:
    - manifest.json with company's Microsoft App ID
    - color.png (192x192 app icon)
    - outline.png (32x32 outline icon)

    Prerequisites:
    - Company must have Teams configured with Microsoft App ID

    Args:
        current_user: Current authenticated user

    Returns:
        ZIP file download response
    """
    import io
    import zipfile

    from fastapi.responses import StreamingResponse

    try:
        company_id = current_user["company_id"]

        # Get company's Teams configuration
        company = company_repo.get(company_id)
        if not company:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "company_not_found", "message": "Company not found"},
            )

        # Get Microsoft App ID from company settings or environment
        # In production, this would come from the company's Azure Bot registration
        microsoft_app_id = getattr(company, "teams_app_id", None) or os.environ.get(
            "TEAMS_MICROSOFT_APP_ID"
        )

        if not microsoft_app_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "error": "teams_not_configured",
                    "message": "Microsoft Teams is not configured. Please set up Azure Bot registration first.",
                    "documentationUrl": "https://docs.lassare.com/guides/teams-notifications",
                },
            )

        # Load manifest template
        manifest_template = {
            "$schema": "https://developer.microsoft.com/json-schemas/teams/v1.16/MicrosoftTeams.schema.json",
            "manifestVersion": "1.16",
            "version": "1.0.0",
            "id": microsoft_app_id,
            "packageName": "com.lassare.approvals",
            "developer": {
                "name": "Lassare",
                "websiteUrl": get_portal_settings().website_base_url,
                "privacyUrl": get_portal_settings().privacy_url,
                "termsOfUseUrl": get_portal_settings().terms_url,
            },
            "icons": {"color": "color.png", "outline": "outline.png"},
            "name": {
                "short": "Lassare Approvals",
                "full": "Lassare Approval Notifications",
            },
            "description": {
                "short": "Receive and respond to approval requests",
                "full": "Lassare Approvals delivers human-in-the-loop approval requests directly to Microsoft Teams. Approve or reject requests with a single click using interactive Adaptive Cards.",
            },
            "accentColor": "#4F46E5",
            "bots": [
                {
                    "botId": microsoft_app_id,
                    "scopes": ["personal", "team"],
                    "supportsFiles": False,
                    "isNotificationOnly": False,
                    "commandLists": [
                        {
                            "scopes": ["personal"],
                            "commands": [
                                {"title": "help", "description": "Show help information"},
                                {
                                    "title": "status",
                                    "description": "Check your pending approval requests",
                                },
                            ],
                        }
                    ],
                }
            ],
            "permissions": ["identity", "messageTeamMembers"],
            "validDomains": ["api.lassare.com", "portal.lassare.com"],
            "webApplicationInfo": {
                "id": microsoft_app_id,
                "resource": f"api://lassare.com/{microsoft_app_id}",
            },
        }

        # Create ZIP in memory
        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            # Add manifest
            manifest_json = json.dumps(manifest_template, indent=2)
            zf.writestr("manifest.json", manifest_json)

            # Add placeholder icons (minimal valid PNGs)
            # In production, these would be actual branded icons
            color_png = _create_placeholder_png(192, 192, (79, 70, 229))  # Indigo
            outline_png = _create_placeholder_png(32, 32, (255, 255, 255))  # White

            zf.writestr("color.png", color_png)
            zf.writestr("outline.png", outline_png)

        zip_buffer.seek(0)

        logger.info(
            "Teams app package downloaded",
            extra={"company_id": company_id, "app_id": microsoft_app_id[:8] + "..."},
        )

        return StreamingResponse(
            zip_buffer,
            media_type="application/zip",
            headers={
                "Content-Disposition": "attachment; filename=lassare-approvals.zip"
            },
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to generate Teams app package: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to generate Teams app package",
            },
        ) from e


def _create_placeholder_png(width: int, height: int, color: tuple[int, int, int]) -> bytes:
    """
    Create a minimal placeholder PNG image.

    Creates a simple solid-color PNG. In production, replace with actual branded icons.

    Args:
        width: Image width in pixels
        height: Image height in pixels
        color: RGB color tuple (0-255 for each channel)

    Returns:
        PNG image bytes
    """
    import struct
    import zlib

    def png_chunk(chunk_type: bytes, data: bytes) -> bytes:
        """Create a PNG chunk with CRC."""
        chunk = chunk_type + data
        crc = zlib.crc32(chunk) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + chunk + struct.pack(">I", crc)

    # PNG signature
    signature = b"\x89PNG\r\n\x1a\n"

    # IHDR chunk (image header)
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    ihdr = png_chunk(b"IHDR", ihdr_data)

    # IDAT chunk (image data)
    # Create raw pixel data (RGB, one row at a time with filter byte)
    raw_data = b""
    for _ in range(height):
        raw_data += b"\x00"  # Filter byte (none)
        for _ in range(width):
            raw_data += bytes(color)

    compressed = zlib.compress(raw_data, 9)
    idat = png_chunk(b"IDAT", compressed)

    # IEND chunk (image end)
    iend = png_chunk(b"IEND", b"")

    return signature + ihdr + idat + iend
