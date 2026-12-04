"""
Slack Integration API Endpoints

- Slack ID validation endpoint for Portal
- Slack OAuth callback for self-service app install

Endpoints:
- POST /v1/slack/validate: Validate Slack user/channel ID and return display name
- GET /v1/slack/oauth/callback: OAuth v2 callback (exchanges code → stores token → redirects to Portal)

Authorization: Requires API key (internal Portal → Gateway communication)
OAuth callback is exempt from API key auth (uses HMAC-signed state instead).
"""

import json
import logging
from typing import Any
from urllib.parse import urlencode

import boto3
from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from src.repositories.slack_repo import SlackWorkspaceAuthRepository

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/slack", tags=["Slack"])


# ============================================================================
# Request/Response Models
# ============================================================================


class ValidateSlackRequest(BaseModel):
    """Request to validate a Slack user or channel ID."""

    slack_id: str = Field(
        ...,
        alias="slackId",
        description="Slack user ID (U...) or channel ID (C...)",
        min_length=1,
    )
    workspace_id: str = Field(
        ...,
        alias="workspaceId",
        description="Slack workspace ID (T...)",
        min_length=1,
    )

    model_config = {"populate_by_name": True}


class ValidateSlackResponse(BaseModel):
    """Response for Slack ID validation."""

    valid: bool = Field(..., description="Whether the ID is valid")
    type: str | None = Field(
        default=None,
        description="Type: 'user' or 'channel'",
    )
    display_name: str | None = Field(
        default=None,
        alias="displayName",
        description="Display name (real name for users, channel name for channels)",
    )
    handle: str | None = Field(
        default=None,
        description="Handle (@username for users, #channel for channels)",
    )
    error: str | None = Field(
        default=None,
        description="Error message if validation failed",
    )

    model_config = {"populate_by_name": True}


# ============================================================================
# Helper Functions
# ============================================================================


def _get_slack_client(workspace_id: str) -> WebClient:
    """
    Get Slack WebClient with bot token for the given workspace.

    Retrieves the bot token from DynamoDB (workspace auth) and Secrets Manager.
    """
    # Look up workspace auth in DynamoDB
    slack_repo = SlackWorkspaceAuthRepository()
    workspace_auth = slack_repo.get(workspace_id)

    if not workspace_auth:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Slack workspace {workspace_id} not found. Please configure Slack integration first.",
        )

    if not workspace_auth.is_active():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Slack workspace has been deauthorized. Please re-authorize Slack.",
        )

    if not workspace_auth.bot_token_arn:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Slack bot token not configured for this workspace.",
        )

    # Retrieve bot token from Secrets Manager
    try:
        secrets_client = boto3.client("secretsmanager")
        response = secrets_client.get_secret_value(SecretId=workspace_auth.bot_token_arn)
        secret_data = json.loads(response["SecretString"])
        bot_token = secret_data.get("bot_token")

        if not bot_token:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Bot token not found in secret.",
            )

        return WebClient(token=bot_token)
    except Exception as e:
        logger.error(f"Failed to retrieve bot token: {e}", extra={"workspace_id": workspace_id})
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Failed to retrieve Slack bot token.",
        ) from e


def _validate_slack_user(client: WebClient, user_id: str) -> dict[str, Any]:
    """
    Validate Slack user ID and get user info.

    Args:
        client: Slack WebClient
        user_id: Slack user ID (U...)

    Returns:
        Dict with user info

    Raises:
        SlackApiError: If validation fails
    """
    response = client.users_info(user=user_id)

    if not response["ok"]:
        raise SlackApiError(
            message=f"Failed to get user info: {response.get('error')}",
            response=response,
        )

    user = response["user"]
    real_name = user.get("real_name") or user.get("name", "Unknown")
    username = user.get("name", "")

    return {
        "valid": True,
        "type": "user",
        "display_name": real_name,
        "handle": f"@{username}" if username else None,
    }


def _validate_slack_channel(client: WebClient, channel_id: str) -> dict[str, Any]:
    """
    Validate Slack channel ID and get channel info.

    Args:
        client: Slack WebClient
        channel_id: Slack channel ID (C...)

    Returns:
        Dict with channel info

    Raises:
        SlackApiError: If validation fails
    """
    response = client.conversations_info(channel=channel_id)

    if not response["ok"]:
        raise SlackApiError(
            message=f"Failed to get channel info: {response.get('error')}",
            response=response,
        )

    channel = response["channel"]
    channel_name = channel.get("name", "Unknown")
    is_private = channel.get("is_private", False)

    return {
        "valid": True,
        "type": "channel",
        "display_name": channel_name,
        "handle": f"#{channel_name}" if channel_name else None,
        "is_private": is_private,
    }


# ============================================================================
# Endpoints
# ============================================================================


@router.post("/validate", response_model=ValidateSlackResponse)
async def validate_slack_id(
    request: ValidateSlackRequest,
) -> ValidateSlackResponse:
    """
    Validate a Slack user or channel ID and return display information.

    This endpoint is called by the Portal to validate Slack IDs before saving
    them as approver notification channels.

    Args:
        request: Slack ID and workspace ID to validate

    Returns:
        Validation result with display name and handle
    """
    slack_id = request.slack_id.strip().upper()
    workspace_id = request.workspace_id.strip().upper()

    # Basic format validation
    if not slack_id.startswith(("U", "C")):
        return ValidateSlackResponse(
            valid=False,
            error="Invalid Slack ID format. Must start with 'U' (user) or 'C' (channel).",
        )

    if not workspace_id.startswith("T"):
        return ValidateSlackResponse(
            valid=False,
            error="Invalid workspace ID format. Must start with 'T'.",
        )

    try:
        client = _get_slack_client(workspace_id)

        # Determine type and validate
        if slack_id.startswith("U"):
            result = _validate_slack_user(client, slack_id)
        else:
            result = _validate_slack_channel(client, slack_id)

        logger.info(
            f"Validated Slack ID: {slack_id}",
            extra={
                "slack_id": slack_id,
                "workspace_id": workspace_id,
                "type": result["type"],
                "display_name": result["display_name"],
            },
        )

        return ValidateSlackResponse(
            valid=result["valid"],
            type=result["type"],
            display_name=result["display_name"],
            handle=result.get("handle"),
        )

    except SlackApiError as e:
        error_code = e.response.get("error", "unknown_error") if e.response else "unknown_error"

        # Map Slack error codes to user-friendly messages
        error_messages = {
            "user_not_found": "User not found. Check that the user ID is correct.",
            "channel_not_found": "Channel not found. Check that the channel ID is correct and the bot has access.",
            "not_in_channel": "Bot is not a member of this channel. Invite the bot to the channel first.",
            "invalid_auth": "Invalid Slack bot token. Contact support.",
            "missing_scope": "Bot is missing required permissions. Contact support.",
            "account_inactive": "Slack workspace is inactive or deauthorized.",
        }

        error_message = error_messages.get(error_code, f"Slack API error: {error_code}")

        logger.warning(
            f"Slack validation failed: {error_code}",
            extra={
                "slack_id": slack_id,
                "workspace_id": workspace_id,
                "error": error_code,
            },
        )

        return ValidateSlackResponse(
            valid=False,
            error=error_message,
        )

    except HTTPException:
        raise  # Re-raise HTTP exceptions (like 503 for missing token)

    except Exception as e:
        logger.error(
            f"Unexpected error validating Slack ID: {e}",
            extra={
                "slack_id": slack_id,
                "workspace_id": workspace_id,
            },
            exc_info=True,
        )

        return ValidateSlackResponse(
            valid=False,
            error="An unexpected error occurred. Please try again.",
        )


# ============================================================================
# Workspace Check Endpoint
# ============================================================================


class WorkspaceStatusResponse(BaseModel):
    """Response for workspace status check."""

    workspace_id: str = Field(..., alias="workspaceId", description="Slack workspace ID")
    app_installed: bool = Field(..., alias="appInstalled", description="Whether Lassare app is installed")
    active: bool = Field(..., description="Whether the workspace authorization is active")
    team_name: str | None = Field(
        default=None,
        alias="teamName",
        description="Slack workspace name (if available)",
    )
    error: str | None = Field(default=None, description="Error message if not installed")

    model_config = {"populate_by_name": True}


@router.get("/workspace/{workspace_id}", response_model=WorkspaceStatusResponse)
async def check_workspace_status(
    workspace_id: str,
) -> WorkspaceStatusResponse:
    """
    Check if the Lassare app is installed in a Slack workspace.

    This endpoint is called by the Portal when a user saves a Slack workspace ID
    to verify the Lassare app is properly installed before allowing configuration.

    Args:
        workspace_id: Slack workspace ID (T...)

    Returns:
        Workspace status with app installation info
    """
    workspace_id = workspace_id.strip().upper()

    # Basic format validation
    if not workspace_id.startswith("T"):
        return WorkspaceStatusResponse(
            workspaceId=workspace_id,
            appInstalled=False,
            active=False,
            error="Invalid workspace ID format. Must start with 'T'.",
        )

    try:
        # Look up workspace auth in DynamoDB
        slack_repo = SlackWorkspaceAuthRepository()
        workspace_auth = slack_repo.get(workspace_id)

        if not workspace_auth:
            logger.info(
                f"Workspace not found: {workspace_id}",
                extra={"workspace_id": workspace_id},
            )
            return WorkspaceStatusResponse(
                workspaceId=workspace_id,
                appInstalled=False,
                active=False,
                error="Lassare app is not installed in this workspace. Please install it first from the Slack App Directory.",
            )

        is_active = workspace_auth.is_active()
        has_token = bool(workspace_auth.bot_token_arn)

        if not is_active:
            return WorkspaceStatusResponse(
                workspaceId=workspace_id,
                appInstalled=True,
                active=False,
                teamName=workspace_auth.team_name,
                error="Slack workspace has been deauthorized. Please re-authorize the Lassare app.",
            )

        if not has_token:
            return WorkspaceStatusResponse(
                workspaceId=workspace_id,
                appInstalled=False,
                active=False,
                teamName=workspace_auth.team_name,
                error="Lassare app installation incomplete. Please reinstall the app.",
            )

        logger.info(
            f"Workspace validated: {workspace_id}",
            extra={
                "workspace_id": workspace_id,
                "team_name": workspace_auth.team_name,
                "active": is_active,
            },
        )

        return WorkspaceStatusResponse(
            workspaceId=workspace_id,
            appInstalled=True,
            active=True,
            teamName=workspace_auth.team_name,
        )

    except Exception as e:
        logger.error(
            f"Error checking workspace status: {e}",
            extra={"workspace_id": workspace_id},
            exc_info=True,
        )
        return WorkspaceStatusResponse(
            workspaceId=workspace_id,
            appInstalled=False,
            active=False,
            error="Failed to check workspace status. Please try again.",
        )


# ============================================================================
# OAuth Callback Endpoint (Self-Service Slack Install)
# ============================================================================


@router.get("/oauth/callback")
async def slack_oauth_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    """
    Slack OAuth v2 callback endpoint.

    Flow:
    1. Verify HMAC-signed state → extract company_id + portal_url
    2. Exchange authorization code for bot token
    3. Store bot token + signing secret in Secrets Manager
    4. Create/update SlackWorkspaceAuth in DynamoDB
    5. Redirect to Portal developer-setup with workspace_id

    This endpoint is exempt from API key auth (state is HMAC-signed).
    """
    from src.services.slack_oauth_service import SlackOAuthService

    # Handle user-cancelled authorization
    if error:
        logger.warning(f"Slack OAuth error: {error}")
        # Best-effort redirect — try to decode state for portal_url
        portal_url = _extract_portal_url_from_state(state)
        params = urlencode({"slack_error": error})
        return RedirectResponse(url=f"{portal_url}/developer-setup?{params}", status_code=302)

    if not code or not state:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing code or state parameter",
        )

    oauth_service = SlackOAuthService()

    # 1. Verify state
    try:
        payload = oauth_service.verify_state(state)
    except ValueError as e:
        logger.warning(f"Invalid OAuth state: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid or expired state: {e}",
        )

    company_id = payload["company_id"]
    portal_url = payload["portal_url"]

    # 2. Exchange code for bot token
    redirect_uri = str(request.url_for("slack_oauth_callback"))
    # Ensure scheme matches (behind ALB/CloudFront the scheme may be http)
    redirect_uri = redirect_uri.replace("http://", "https://")

    try:
        token_data = oauth_service.exchange_code(code, redirect_uri)
    except ValueError as e:
        logger.error(f"Slack code exchange failed: {e}", extra={"company_id": company_id})
        params = urlencode({"slack_error": str(e)})
        return RedirectResponse(url=f"{portal_url}/developer-setup?{params}", status_code=302)
    except Exception as e:
        logger.error(f"Unexpected error exchanging code: {e}", extra={"company_id": company_id}, exc_info=True)
        params = urlencode({"slack_error": "Failed to complete Slack installation"})
        return RedirectResponse(url=f"{portal_url}/developer-setup?{params}", status_code=302)

    workspace_id = token_data["team_id"]
    team_name = token_data["team_name"]
    bot_token = token_data["bot_token"]
    app_id = token_data["app_id"]

    # 3. Store bot token
    try:
        bot_token_arn = oauth_service.store_bot_token(workspace_id, bot_token)
    except Exception as e:
        logger.error(f"Failed to store bot token: {e}", extra={"workspace_id": workspace_id}, exc_info=True)
        params = urlencode({"slack_error": "Failed to store bot token"})
        return RedirectResponse(url=f"{portal_url}/developer-setup?{params}", status_code=302)

    # 4. Store signing secret copy
    try:
        signing_secret_arn = oauth_service.store_signing_secret_copy(workspace_id)
    except Exception as e:
        logger.warning(f"Failed to store signing secret copy: {e}", extra={"workspace_id": workspace_id})
        # Non-fatal: signing secret is already available at app level
        signing_secret_arn = ""

    # 5. Create/update workspace auth in DynamoDB
    try:
        oauth_service.create_or_update_workspace_auth(
            workspace_id=workspace_id,
            company_id=company_id,
            app_id=app_id,
            team_name=team_name,
            bot_token_arn=bot_token_arn,
            signing_secret_arn=signing_secret_arn,
        )
    except Exception as e:
        logger.error(f"Failed to create workspace auth: {e}", extra={"workspace_id": workspace_id}, exc_info=True)
        params = urlencode({"slack_error": "Failed to save workspace configuration"})
        return RedirectResponse(url=f"{portal_url}/developer-setup?{params}", status_code=302)

    logger.info(
        f"Slack OAuth complete: workspace {workspace_id} installed for company {company_id}",
        extra={
            "workspace_id": workspace_id,
            "company_id": company_id,
            "team_name": team_name,
        },
    )

    # 6. Redirect to Portal with success params
    params = urlencode({
        "workspace_id": workspace_id,
        "slack_installed": "true",
    })
    return RedirectResponse(url=f"{portal_url}/developer-setup?{params}", status_code=302)


def _extract_portal_url_from_state(state: str | None) -> str:
    """Best-effort extraction of portal_url from state for error redirects."""
    if not state:
        return "https://portal.lassare.com"
    try:
        import base64
        decoded = json.loads(base64.urlsafe_b64decode(state))
        payload = json.loads(decoded.get("payload", "{}"))
        return payload.get("portal_url", "https://portal.lassare.com")
    except Exception:
        return "https://portal.lassare.com"
