"""
Notification API Endpoints

Provides endpoints for:
- GET /settings/notifications - Get notification preferences
- PUT /settings/notifications - Update notification preferences
- GET /notifications - List in-app notifications
- PATCH /notifications/{id}/read - Mark notification as read
- PATCH /notifications/read-all - Mark all as read
- POST /notifications/subscribe - Subscribe to Web Push notifications
- DELETE /notifications/subscribe - Unsubscribe from Web Push

Preferences stored in User.preferences["notifications"].
In-app notifications stored as Notification entities.
Push subscriptions stored as PUSH_SUBSCRIPTION entities.

Authorization: Requires JWT auth
"""

import logging
from enum import Enum

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from portal.backend.src.api.dependencies import get_current_user
from portal.backend.src.repositories.user_repo import UserRepository
from portal.backend.src.services.activity_service import activity_service
from portal.backend.src.utils.exceptions import NotFoundError
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

# Two routers - one for /settings prefix, one for /notifications prefix
router = APIRouter(prefix="/settings", tags=["Settings"])
notifications_router = APIRouter(prefix="/notifications", tags=["Notifications"])

# Repository instance
user_repo = UserRepository()


# ============================================================================
# Enums and Models
# ============================================================================


class DigestFrequency(str, Enum):
    """Frequency for notification digests (email only).

    Digest emails summarize team activity, security events, and webhook failures.
    Note: Digests are delivered via email only, not Slack.

    - OFF: No digest emails (default)
    - DAILY: Daily summary at 9am UTC
    - WEEKLY: Weekly summary on Monday at 9am UTC
    """

    OFF = "off"
    DAILY = "daily"
    WEEKLY = "weekly"


class SecurityAlertLevel(str, Enum):
    """Security alert level - determines which security events trigger notifications.

    - CRITICAL: Only critical security events (MFA disabled, brute force, member left)
    - ALL: All security events including informational (password changes, new country logins)
    """

    CRITICAL = "critical"
    ALL = "all"


class EmailNotificationSettings(BaseModel):
    """Email notification toggles for admins.

    These settings control admin notifications about team and system events.
    Note: User's own security emails (password changed, MFA changed) are always sent
    and cannot be disabled.

    Removed toggles (transactional emails that cannot be disabled):
    - approval_requests: Approvers cannot opt out of approval notifications
    - security_alerts (for own account):, security-critical emails always sent
    """

    # Team activity notifications (admin only)
    # - Invitation expired (7 days, not accepted)
    # - New member joined team
    # - Member removed themselves or was removed
    team_activity: bool = Field(
        default=True,
        alias="teamActivity",
        description="Receive notifications when team membership changes (invitation expired, member joined/left). Admin only.",
    )

    # Security alerts about team members (admin only)
    # Critical: MFA disabled by team member, brute force attacks, member left unexpectedly
    # All: Above + team member password changes, logins from new countries
    security_alert_level: SecurityAlertLevel = Field(
        default=SecurityAlertLevel.CRITICAL,
        alias="securityAlertLevel",
        description="Level of security alerts to receive about team members. 'critical' = MFA disabled, brute force, member left. 'all' = also password changes, new country logins. Admin only.",
    )

    # Webhook failure notifications (users with production access)
    # - Circuit breaker opened
    # - Delivery failures in production environment
    webhook_failures: bool = Field(
        default=True,
        alias="webhookFailures",
        description="Receive alerts when production webhooks fail or circuit breaker trips. Sent to all users with production access.",
    )

    model_config = {"populate_by_name": True}


class SlackNotificationSettings(BaseModel):
    """Slack notification settings.

    Supports two modes:
    1. OAuth-based (preferred): Uses company's connected Slack app
       - Set channel_id to a channel from /settings/slack/channels
       - Set use_dm=True to send as direct message to user

    2. Webhook-based (legacy/fallback): User provides webhook URL
       - Set webhook_url to Slack incoming webhook URL
    """

    enabled: bool = Field(default=False, description="Enable Slack notifications")

    # OAuth-based settings (preferred)
    channel_id: str | None = Field(
        default=None,
        alias="channelId",
        description="Slack channel ID (C...) to post notifications to. Use /settings/slack/channels to get available channels.",
    )
    channel_name: str | None = Field(
        default=None,
        alias="channelName",
        description="Slack channel name (for display purposes)",
    )
    use_dm: bool = Field(
        default=False,
        alias="useDm",
        description="Send notifications as direct message to user instead of channel",
    )

    # Webhook-based settings (legacy/fallback)
    webhook_url: str | None = Field(
        default=None,
        alias="webhookUrl",
        description="Slack incoming webhook URL (fallback if OAuth not available)",
    )

    model_config = {"populate_by_name": True}


class NotificationPreferences(BaseModel):
    """Complete notification preferences."""

    email: EmailNotificationSettings = Field(
        default_factory=EmailNotificationSettings,
        description="Email notification settings",
    )
    slack: SlackNotificationSettings = Field(
        default_factory=SlackNotificationSettings,
        description="Slack notification settings",
    )
    digest_frequency: DigestFrequency = Field(
        default=DigestFrequency.OFF,
        alias="digestFrequency",
        description="How often to receive digest emails (email only, not Slack). Default: off.",
    )
    quiet_hours_enabled: bool = Field(
        default=False,
        alias="quietHoursEnabled",
        description="Enable quiet hours (no notifications during specified times)",
    )
    quiet_hours_start: str | None = Field(
        default="22:00",
        alias="quietHoursStart",
        description="Quiet hours start time (HH:MM in UTC)",
    )
    quiet_hours_end: str | None = Field(
        default="08:00",
        alias="quietHoursEnd",
        description="Quiet hours end time (HH:MM in UTC)",
    )

    model_config = {"populate_by_name": True}


class NotificationPreferencesResponse(BaseModel):
    """Response for notification preferences."""

    preferences: NotificationPreferences = Field(..., description="Notification preferences")
    updated_at: str | None = Field(None, alias="updatedAt", description="Last update timestamp")

    model_config = {"populate_by_name": True}


class UpdateNotificationPreferencesRequest(BaseModel):
    """Request to update notification preferences."""

    email: EmailNotificationSettings | None = Field(None, description="Email notification settings")
    slack: SlackNotificationSettings | None = Field(None, description="Slack notification settings")
    digest_frequency: DigestFrequency | None = Field(
        None,
        alias="digestFrequency",
        description="Digest frequency",
    )
    quiet_hours_enabled: bool | None = Field(None, alias="quietHoursEnabled")
    quiet_hours_start: str | None = Field(None, alias="quietHoursStart")
    quiet_hours_end: str | None = Field(None, alias="quietHoursEnd")

    model_config = {"populate_by_name": True}


# ============================================================================
# Migration Helper
# ============================================================================


def _migrate_email_preferences(email_prefs: dict) -> dict:
    """Migrate old email preference fields to new structure.

    Old fields (deprecated):
    - teamInvitations: bool - Renamed to teamActivity
    - approvalRequests: bool - Removed (approvers cannot opt out)
    - securityAlerts: bool - Changed to securityAlertLevel enum

    New fields:
    - teamActivity: bool - Admin notifications about team changes
    - securityAlertLevel: "critical" | "all" - Level of security alerts
    - webhookFailures: bool - Production webhook failure alerts (unchanged)

    Args:
        email_prefs: Old email preferences dict from DynamoDB

    Returns:
        Migrated email preferences dict compatible with new model
    """
    migrated = {}

    # teamActivity: migrate from teamInvitations if present, else use default
    if "teamActivity" in email_prefs:
        migrated["teamActivity"] = email_prefs["teamActivity"]
    elif "teamInvitations" in email_prefs:
        # Old field exists, migrate its value
        migrated["teamActivity"] = email_prefs["teamInvitations"]
    # else: use model default (True)

    # securityAlertLevel: migrate from securityAlerts if present
    if "securityAlertLevel" in email_prefs:
        migrated["securityAlertLevel"] = email_prefs["securityAlertLevel"]
    elif "securityAlerts" in email_prefs:
        # Old boolean field: True -> "critical", False -> "critical" (can't disable)
        # We always default to critical since security can't be fully disabled
        migrated["securityAlertLevel"] = SecurityAlertLevel.CRITICAL.value
    # else: use model default ("critical")

    # webhookFailures: unchanged, just pass through if present
    if "webhookFailures" in email_prefs:
        migrated["webhookFailures"] = email_prefs["webhookFailures"]
    # else: use model default (True)

    return migrated


# ============================================================================
# GET /settings/notifications - Get Notification Preferences
# ============================================================================


@router.get("/notifications", response_model=NotificationPreferencesResponse)
async def get_notification_preferences(
    current_user: dict = Depends(get_current_user),
) -> NotificationPreferencesResponse:
    """
    Get current user's notification preferences.

    Returns default preferences if none are set.

    Args:
        current_user: Current authenticated user

    Returns:
        Notification preferences

    Raises:
        HTTPException 404: If user not found
        HTTPException 500: If database error
    """
    try:
        cognito_user_id = current_user["user_id"]  # This is Cognito sub from JWT

        # Fetch user from DynamoDB by Cognito ID
        user = user_repo.get_by_cognito_user_id(cognito_user_id)

        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": "not_found",
                    "message": "User not found",
                },
            )

        # Extract notification preferences from user.preferences
        notification_prefs = user.preferences.get("notifications", {})

        # Migrate old email settings to new structure
        # Old fields: teamInvitations, webhookFailures, approvalRequests, securityAlerts
        # New fields: teamActivity, securityAlertLevel, webhookFailures
        email_prefs = notification_prefs.get("email", {})
        migrated_email_prefs = _migrate_email_preferences(email_prefs)

        # Build response with defaults for missing fields
        # Handle legacy "realtime" value - treat as "off"
        raw_digest = notification_prefs.get("digestFrequency", "off")
        if raw_digest and raw_digest.lower() == "realtime":
            raw_digest = "off"
        try:
            digest_freq = DigestFrequency(raw_digest) if raw_digest else DigestFrequency.OFF
        except ValueError:
            digest_freq = DigestFrequency.OFF

        preferences = NotificationPreferences(
            email=EmailNotificationSettings(**migrated_email_prefs),
            slack=SlackNotificationSettings(**notification_prefs.get("slack", {})),
            digestFrequency=digest_freq,
            quietHoursEnabled=notification_prefs.get("quietHoursEnabled", False),
            quietHoursStart=notification_prefs.get("quietHoursStart", "22:00"),
            quietHoursEnd=notification_prefs.get("quietHoursEnd", "08:00"),
        )

        logger.info(
            f"Retrieved notification preferences for user {user.user_id}",
            extra={"user_id": user.user_id, "company_id": user.company_id},
        )

        return NotificationPreferencesResponse(
            preferences=preferences,
            updatedAt=user.updated_at,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get notification preferences: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to retrieve notification preferences",
            },
        )


# ============================================================================
# PUT /settings/notifications - Update Notification Preferences
# ============================================================================


@router.put("/notifications", response_model=NotificationPreferencesResponse)
async def update_notification_preferences(
    request: UpdateNotificationPreferencesRequest,
    http_request: Request,
    current_user: dict = Depends(get_current_user),
) -> NotificationPreferencesResponse:
    """
    Update user's notification preferences.

    Supports partial updates - only provided fields are updated.

    Args:
        request: Update request with new preferences
        current_user: Current authenticated user

    Returns:
        Updated notification preferences

    Raises:
        HTTPException 404: If user not found
        HTTPException 500: If database error
    """
    try:
        cognito_user_id = current_user["user_id"]  # This is Cognito sub from JWT

        # Fetch current user by Cognito ID
        user = user_repo.get_by_cognito_user_id(cognito_user_id)

        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": "not_found",
                    "message": "User not found",
                },
            )

        # Get existing notification preferences
        current_prefs = user.preferences.get("notifications", {})

        # Merge updates with existing preferences
        updated_prefs = dict(current_prefs)

        if request.email is not None:
            updated_prefs["email"] = request.email.model_dump(by_alias=True)

        if request.slack is not None:
            updated_prefs["slack"] = request.slack.model_dump(by_alias=True)

        if request.digest_frequency is not None:
            updated_prefs["digestFrequency"] = request.digest_frequency.value

        if request.quiet_hours_enabled is not None:
            updated_prefs["quietHoursEnabled"] = request.quiet_hours_enabled

        if request.quiet_hours_start is not None:
            updated_prefs["quietHoursStart"] = request.quiet_hours_start

        if request.quiet_hours_end is not None:
            updated_prefs["quietHoursEnd"] = request.quiet_hours_end

        # Build complete preferences dict
        new_preferences = dict(user.preferences)
        new_preferences["notifications"] = updated_prefs

        # Update user preferences using Portal user_id (not Cognito ID)
        updated_user = user_repo.update_profile(
            company_id=user.company_id,
            user_id=user.user_id,
            preferences=new_preferences,
        )

        logger.info(
            f"Updated notification preferences for user {user.user_id}",
            extra={"user_id": user.user_id, "company_id": user.company_id},
        )

        # Log settings_updated event to audit trail with IP address
        try:
            activity_service.log_settings_updated(
                company_id=user.company_id,
                user_id=user.user_id,
                user_email=user.email,
                setting_type="notification_preferences",
                changes=updated_prefs,
                ip_address=http_request.client.host if http_request.client else None,
            )
        except Exception as e:
            logger.warning(f"Failed to log notification preferences update: {e}")

        # Build response - handle legacy "realtime" value
        raw_digest = updated_prefs.get("digestFrequency", "off")
        if raw_digest and str(raw_digest).lower() == "realtime":
            raw_digest = "off"
        try:
            digest_freq = DigestFrequency(raw_digest) if raw_digest else DigestFrequency.OFF
        except ValueError:
            digest_freq = DigestFrequency.OFF

        preferences = NotificationPreferences(
            email=EmailNotificationSettings(**updated_prefs.get("email", {})),
            slack=SlackNotificationSettings(**updated_prefs.get("slack", {})),
            digestFrequency=digest_freq,
            quietHoursEnabled=updated_prefs.get("quietHoursEnabled", False),
            quietHoursStart=updated_prefs.get("quietHoursStart", "22:00"),
            quietHoursEnd=updated_prefs.get("quietHoursEnd", "08:00"),
        )

        return NotificationPreferencesResponse(
            preferences=preferences,
            updatedAt=updated_user.updated_at,
        )

    except HTTPException:
        raise
    except NotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error": "not_found",
                "message": "User not found",
            },
        )
    except Exception as e:
        logger.error(f"Failed to update notification preferences: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to update notification preferences",
            },
        )


# ============================================================================
# POST /settings/notifications/test-slack - Test Slack Webhook
# ============================================================================


class TestSlackRequest(BaseModel):
    """Request to test Slack webhook."""

    webhook_url: str = Field(..., alias="webhookUrl", description="Slack webhook URL to test")


class TestSlackResponse(BaseModel):
    """Response for Slack test."""

    success: bool = Field(..., description="Whether test was successful")
    message: str = Field(..., description="Result message")


@router.post("/notifications/test-slack", response_model=TestSlackResponse)
async def test_slack_webhook(
    request: TestSlackRequest,
    current_user: dict = Depends(get_current_user),
) -> TestSlackResponse:
    """
    Send a test notification to verify Slack webhook configuration.

    Args:
        request: Test request with webhook URL
        current_user: Current authenticated user

    Returns:
        Test result

    Raises:
        HTTPException 400: If webhook URL is invalid or test fails
    """
    import httpx

    webhook_url = request.webhook_url

    # Validate URL format
    if not webhook_url.startswith("https://hooks.slack.com/services/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Slack webhook URL. Must start with https://hooks.slack.com/services/",
        )

    # Build test message
    payload = {
        "attachments": [
            {
                "color": "#1890ff",
                "blocks": [
                    {
                        "type": "header",
                        "text": {
                            "type": "plain_text",
                            "text": "Lassare Test Notification",
                            "emoji": True,
                        },
                    },
                    {
                        "type": "section",
                        "text": {
                            "type": "mrkdwn",
                            "text": "This is a test message from Lassare. If you see this, your Slack webhook is configured correctly!",
                        },
                    },
                    {
                        "type": "context",
                        "elements": [
                            {
                                "type": "mrkdwn",
                                "text": f"Sent by: {current_user.get('email', 'Unknown user')}",
                            }
                        ],
                    },
                ],
            }
        ]
    }

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(webhook_url, json=payload)
            response.raise_for_status()

        logger.info(f"Slack test message sent successfully for user {current_user.get('email')}")
        return TestSlackResponse(
            success=True,
            message="Test message sent successfully!",
        )
    except httpx.TimeoutException:
        logger.warning(f"Slack test timed out for user {current_user.get('email')}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Slack webhook timed out. Please check the URL and try again.",
        )
    except httpx.HTTPStatusError as e:
        logger.warning(f"Slack test failed with status {e.response.status_code} for user {current_user.get('email')}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Slack returned error: {e.response.status_code}. Please verify your webhook URL.",
        )
    except Exception as e:
        logger.error(f"Slack test failed for user {current_user.get('email')}: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Failed to send test message. Please check your webhook URL.",
        )


# ============================================================================
# POST /settings/notifications/test-slack-oauth - Test OAuth Slack
# ============================================================================


class TestSlackOAuthRequest(BaseModel):
    """Request to test OAuth-based Slack notification."""

    channel_id: str = Field(..., alias="channelId", description="Slack channel ID to send test to")

    model_config = {"populate_by_name": True}


@router.post("/notifications/test-slack-oauth", response_model=TestSlackResponse)
async def test_slack_oauth(
    request: TestSlackOAuthRequest,
    current_user: dict = Depends(get_current_user),
) -> TestSlackResponse:
    """
    Send a test notification via OAuth-connected Slack app.

    Args:
        request: Test request with channel ID
        current_user: Current authenticated user

    Returns:
        Test result

    Raises:
        HTTPException 400: If Slack is not connected or test fails
    """
    import json

    import boto3
    from portal.backend.src.repositories.company_repo import CompanyRepository
    from slack_sdk import WebClient
    from slack_sdk.errors import SlackApiError

    company_id = current_user["company_id"]
    channel_id = request.channel_id

    # Get company to check Slack connection
    company_repo = CompanyRepository()
    company = company_repo.get(company_id)

    if not company or not company.slack_workspace_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Slack is not connected. Please connect Slack in Company Settings first.",
        )

    workspace_id = company.slack_workspace_id

    try:
        # Get bot token from Gateway's DynamoDB table
        import os

        gateway_table_name = os.environ.get("GATEWAY_TABLE_NAME", "lassare-main-dev")
        dynamodb = boto3.resource("dynamodb")
        gateway_table = dynamodb.Table(gateway_table_name)

        response = gateway_table.get_item(
            Key={"PK": f"SLACK#{workspace_id}", "SK": "AUTH"}
        )

        workspace_auth = response.get("Item")
        if not workspace_auth or workspace_auth.get("auth_status") != "active":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Slack workspace is not active. Please reconnect Slack.",
            )

        # Get bot token from Secrets Manager
        bot_token_arn = workspace_auth.get("bot_token_arn")
        if not bot_token_arn:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Slack bot token not found. Please reconnect Slack.",
            )

        secrets_client = boto3.client("secretsmanager")
        secret_response = secrets_client.get_secret_value(SecretId=bot_token_arn)
        secret_data = json.loads(secret_response["SecretString"])
        bot_token = secret_data.get("bot_token")

        if not bot_token:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Slack bot token is empty. Please reconnect Slack.",
            )

        # Send test message via Slack API
        client = WebClient(token=bot_token)

        client.chat_postMessage(
            channel=channel_id,
            text="Lassare Test Notification",
            attachments=[
                {
                    "color": "#1890ff",
                    "blocks": [
                        {
                            "type": "header",
                            "text": {
                                "type": "plain_text",
                                "text": "Lassare Test Notification",
                                "emoji": True,
                            },
                        },
                        {
                            "type": "section",
                            "text": {
                                "type": "mrkdwn",
                                "text": "This is a test message from Lassare. If you see this, your Slack notifications are configured correctly!",
                            },
                        },
                        {
                            "type": "context",
                            "elements": [
                                {
                                    "type": "mrkdwn",
                                    "text": f"Sent by: {current_user.get('email', 'Unknown user')}",
                                }
                            ],
                        },
                    ],
                }
            ],
        )

        logger.info(f"OAuth Slack test message sent to {channel_id} for user {current_user.get('email')}")
        return TestSlackResponse(
            success=True,
            message="Test message sent successfully! Check your Slack channel.",
        )

    except SlackApiError as e:
        logger.warning(f"Slack API error during test: {e}")
        error_msg = e.response.get("error", "Unknown error")
        if error_msg == "channel_not_found":
            detail = "Channel not found. The bot may have been removed from this channel."
        elif error_msg == "not_in_channel":
            detail = "Bot is not in this channel. Please invite the Lassare app first."
        else:
            detail = f"Slack error: {error_msg}"
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)

    except HTTPException:
        raise

    except Exception as e:
        logger.error(f"OAuth Slack test failed for user {current_user.get('email')}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Failed to send test message. Please try again.",
        )


# ============================================================================
# GET /settings/slack/channels - List Slack Channels
# ============================================================================


class SlackChannelInfo(BaseModel):
    """Information about a Slack channel."""

    channel_id: str = Field(..., alias="channelId", description="Slack channel ID (C...)")
    name: str = Field(..., description="Channel name (without #)")
    is_private: bool = Field(False, alias="isPrivate", description="Whether channel is private")
    is_member: bool = Field(True, alias="isMember", description="Whether bot is member of channel")

    model_config = {"populate_by_name": True}


class SlackChannelsResponse(BaseModel):
    """Response for Slack channels list."""

    connected: bool = Field(..., description="Whether company has Slack connected")
    workspace_id: str | None = Field(None, alias="workspaceId", description="Slack workspace ID")
    workspace_name: str | None = Field(None, alias="workspaceName", description="Slack workspace name")
    channels: list[SlackChannelInfo] = Field(default_factory=list, description="List of available channels")
    can_dm: bool = Field(True, alias="canDm", description="Whether bot can send DMs")

    model_config = {"populate_by_name": True}


@router.get("/slack/channels", response_model=SlackChannelsResponse)
async def list_slack_channels(
    current_user: dict = Depends(get_current_user),
) -> SlackChannelsResponse:
    """
    List Slack channels available for notifications.

    Returns channels from the company's connected Slack workspace.
    If Slack is not connected, returns connected=False.

    Args:
        current_user: Current authenticated user

    Returns:
        List of Slack channels or not-connected status
    """
    import json

    import boto3
    from slack_sdk import WebClient
    from slack_sdk.errors import SlackApiError

    company_id = current_user["company_id"]

    # Get company to check if Slack is connected
    from portal.backend.src.repositories.company_repo import CompanyRepository

    company_repo = CompanyRepository()
    company = company_repo.get(company_id)

    if not company or not company.slack_workspace_id:
        return SlackChannelsResponse(
            connected=False,
            channels=[],
        )

    workspace_id = company.slack_workspace_id

    try:
        # Get bot token from Gateway's DynamoDB table (SlackWorkspaceAuth)
        # The Gateway stores workspace auth in lassare-main-{env} table
        import os

        gateway_table_name = os.environ.get("GATEWAY_TABLE_NAME", "lassare-main-dev")
        dynamodb = boto3.resource("dynamodb")
        gateway_table = dynamodb.Table(gateway_table_name)

        # Query SlackWorkspaceAuth by workspace_id
        response = gateway_table.get_item(
            Key={
                "PK": f"SLACK#{workspace_id}",
                "SK": "AUTH",
            }
        )

        workspace_auth = response.get("Item")
        if not workspace_auth:
            logger.warning(f"No Slack auth found for workspace {workspace_id}")
            return SlackChannelsResponse(
                connected=False,
                channels=[],
            )

        # Check if workspace is still authorized
        auth_status = workspace_auth.get("auth_status", "active")
        if auth_status != "active":
            logger.warning(f"Slack workspace {workspace_id} is deauthorized")
            return SlackChannelsResponse(
                connected=False,
                channels=[],
            )

        # Get bot token from Secrets Manager
        bot_token_arn = workspace_auth.get("bot_token_arn")
        if not bot_token_arn:
            logger.error(f"No bot_token_arn for workspace {workspace_id}")
            return SlackChannelsResponse(
                connected=False,
                channels=[],
            )

        secrets_client = boto3.client("secretsmanager")
        secret_response = secrets_client.get_secret_value(SecretId=bot_token_arn)
        secret_data = json.loads(secret_response["SecretString"])
        bot_token = secret_data.get("bot_token")

        if not bot_token:
            logger.error(f"Bot token not found in secret {bot_token_arn}")
            return SlackChannelsResponse(
                connected=False,
                channels=[],
            )

        # Use Slack API to list channels
        client = WebClient(token=bot_token)

        # Get workspace info
        workspace_name = workspace_auth.get("workspace_name", "Slack Workspace")

        # List public channels bot is member of
        channels_response = client.conversations_list(
            types="public_channel,private_channel",
            exclude_archived=True,
            limit=200,
        )

        channels = []
        for channel in channels_response.get("channels", []):
            # Only include channels bot is member of (can post to)
            if channel.get("is_member", False):
                channels.append(SlackChannelInfo(
                    channelId=channel["id"],
                    name=channel["name"],
                    isPrivate=channel.get("is_private", False),
                    isMember=True,
                ))

        # Sort by name
        channels.sort(key=lambda c: c.name)

        logger.info(f"Found {len(channels)} Slack channels for company {company_id}")

        return SlackChannelsResponse(
            connected=True,
            workspaceId=workspace_id,
            workspaceName=workspace_name,
            channels=channels,
            canDm=True,
        )

    except SlackApiError as e:
        logger.error(f"Slack API error listing channels: {e}")
        # Return connected but with error
        return SlackChannelsResponse(
            connected=True,
            workspaceId=workspace_id,
            channels=[],
            canDm=False,
        )
    except Exception as e:
        logger.error(f"Failed to list Slack channels: {e}", exc_info=True)
        return SlackChannelsResponse(
            connected=False,
            channels=[],
        )


# ============================================================================
# In-App Notification Models
# ============================================================================


class InAppNotificationResponse(BaseModel):
    """Response for a single in-app notification."""

    model_config = {"populate_by_name": True}

    notification_id: str = Field(..., alias="notificationId", description="Notification ID")
    type: str = Field(..., description="Notification type")
    title: str = Field(..., description="Notification title")
    message: str = Field(..., description="Notification message")
    priority: str = Field(..., description="Priority level")
    action_url: str | None = Field(None, alias="actionUrl", description="Action URL")
    action_label: str | None = Field(None, alias="actionLabel", description="Action label")
    is_read: bool = Field(..., alias="isRead", description="Read status")
    created_at: str = Field(..., alias="createdAt", description="Creation timestamp")


class NotificationListResponse(BaseModel):
    """Response for notification list."""

    model_config = {"populate_by_name": True}

    notifications: list[InAppNotificationResponse] = Field(..., description="List of notifications")
    total: int = Field(..., description="Total number of notifications")
    unread_count: int = Field(..., alias="unreadCount", description="Number of unread notifications")


class MarkReadResponse(BaseModel):
    """Response for marking notifications as read."""

    message: str = Field(..., description="Success message")
    marked_count: int = Field(..., alias="markedCount", description="Number marked as read")


# ============================================================================
# GET /notifications - List In-App Notifications
# ============================================================================


@notifications_router.get("", response_model=NotificationListResponse)
async def list_notifications(
    current_user: dict = Depends(get_current_user),
    include_read: bool = Query(True, alias="includeRead", description="Include read notifications"),
    limit: int = Query(50, ge=1, le=100, description="Maximum notifications to return"),
) -> NotificationListResponse:
    """
    List in-app notifications for current user.

    Returns notifications sorted by creation date (newest first).
    Includes unread count for notification badge.

    Args:
        current_user: Current authenticated user
        include_read: Whether to include read notifications
        limit: Maximum notifications to return

    Returns:
        List of notifications with unread count
    """
    from portal.backend.src.repositories.notification_repo import NotificationRepository

    try:
        user_id = current_user["user_id"]

        repo = NotificationRepository()
        notifications = repo.list_by_user(user_id, include_read=include_read, include_dismissed=False, limit=limit)
        unread_count = repo.count_unread(user_id)

        # Format response
        notification_responses = [
            InAppNotificationResponse(
                notificationId=n.notification_id,
                type=n.type.value,
                title=n.title,
                message=n.message,
                priority=n.priority.value,
                actionUrl=n.action_url,
                actionLabel=n.action_label,
                isRead=n.is_read,
                createdAt=n.created_at,
            )
            for n in notifications
        ]

        return NotificationListResponse(
            notifications=notification_responses, total=len(notification_responses), unreadCount=unread_count
        )

    except Exception as e:
        logger.error(f"Failed to list notifications: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to list notifications"},
        )


# ============================================================================
# PATCH /notifications/{notification_id}/read - Mark as Read
# ============================================================================


@notifications_router.patch("/{notification_id}/read", response_model=MarkReadResponse)
async def mark_notification_read(
    notification_id: str,
    current_user: dict = Depends(get_current_user),
) -> MarkReadResponse:
    """
    Mark a notification as read.

    Args:
        notification_id: Notification ID to mark as read
        current_user: Current authenticated user

    Returns:
        Success message

    Raises:
        HTTPException 404: If notification not found
    """
    from portal.backend.src.repositories.notification_repo import NotificationRepository

    try:
        user_id = current_user["user_id"]

        repo = NotificationRepository()
        if repo.mark_as_read(user_id, notification_id):
            return MarkReadResponse(message="Notification marked as read", markedCount=1)
        else:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "not_found", "message": "Notification not found"},
            )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to mark notification as read: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to mark notification as read"},
        )


# ============================================================================
# PATCH /notifications/read-all - Mark All as Read
# ============================================================================


@notifications_router.patch("/read-all", response_model=MarkReadResponse)
async def mark_all_notifications_read(
    current_user: dict = Depends(get_current_user),
) -> MarkReadResponse:
    """
    Mark all notifications as read.

    Args:
        current_user: Current authenticated user

    Returns:
        Number of notifications marked as read
    """
    from portal.backend.src.repositories.notification_repo import NotificationRepository

    try:
        user_id = current_user["user_id"]

        repo = NotificationRepository()
        marked_count = repo.mark_all_as_read(user_id)

        return MarkReadResponse(message=f"Marked {marked_count} notification(s) as read", markedCount=marked_count)

    except Exception as e:
        logger.error(f"Failed to mark all notifications as read: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to mark notifications as read"},
        )


# ============================================================================
# Web Push Subscription Endpoints
# ============================================================================


class PushSubscriptionKeysRequest(BaseModel):
    """Web Push subscription keys from browser."""

    p256dh: str = Field(..., description="P-256 ECDH public key")
    auth: str = Field(..., description="Authentication secret")


class CreatePushSubscriptionRequest(BaseModel):
    """Request to subscribe to Web Push notifications."""

    endpoint: str = Field(..., description="Push service endpoint URL")
    keys: PushSubscriptionKeysRequest = Field(..., description="Encryption keys")

    model_config = {"populate_by_name": True}


class PushSubscriptionResponse(BaseModel):
    """Response after creating a push subscription."""

    endpoint_hash: str = Field(..., alias="endpointHash", description="Subscription identifier")
    created_at: str = Field(..., alias="createdAt", description="Creation timestamp")
    message: str = Field(..., description="Success message")

    model_config = {"populate_by_name": True}


class DeletePushSubscriptionRequest(BaseModel):
    """Request to unsubscribe from Web Push notifications."""

    endpoint: str = Field(..., description="Push service endpoint URL to unsubscribe")


class DeletePushSubscriptionResponse(BaseModel):
    """Response after deleting a push subscription."""

    success: bool = Field(..., description="Whether deletion succeeded")
    message: str = Field(..., description="Result message")


@notifications_router.post("/subscribe", response_model=PushSubscriptionResponse)
async def subscribe_to_push(
    request: CreatePushSubscriptionRequest,
    http_request: Request,
    current_user: dict = Depends(get_current_user),
) -> PushSubscriptionResponse:
    """
    Subscribe to Web Push notifications.

    Creates or updates a push subscription for the current user.
    Each browser/device has its own subscription.

    Args:
        request: Subscription data from browser's Push API
        http_request: HTTP request for user agent
        current_user: Current authenticated user

    Returns:
        Subscription confirmation with endpoint hash

    Raises:
        HTTPException 400: If subscription data is invalid
        HTTPException 500: If database error
    """
    from portal.backend.src.repositories.push_subscription_repo import PushSubscriptionRepository

    try:
        user_id = current_user["user_id"]
        company_id = current_user["company_id"]

        # Get user agent for device identification
        user_agent = http_request.headers.get("user-agent")

        # Save subscription
        repo = PushSubscriptionRepository()
        subscription = repo.save(
            user_id=user_id,
            company_id=company_id,
            endpoint=request.endpoint,
            keys={
                "p256dh": request.keys.p256dh,
                "auth": request.keys.auth,
            },
            user_agent=user_agent,
        )

        logger.info(
            f"Created push subscription for user {user_id}, endpoint_hash={subscription.endpoint_hash}",
            extra={"user_id": user_id, "company_id": company_id},
        )

        return PushSubscriptionResponse(
            endpointHash=subscription.endpoint_hash,
            createdAt=subscription.created_at,
            message="Successfully subscribed to push notifications",
        )

    except Exception as e:
        logger.error(f"Failed to create push subscription: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to subscribe to push notifications"},
        )


@notifications_router.delete("/subscribe", response_model=DeletePushSubscriptionResponse)
async def unsubscribe_from_push(
    request: DeletePushSubscriptionRequest,
    current_user: dict = Depends(get_current_user),
) -> DeletePushSubscriptionResponse:
    """
    Unsubscribe from Web Push notifications.

    Removes the push subscription for the specified endpoint.

    Args:
        request: Endpoint to unsubscribe
        current_user: Current authenticated user

    Returns:
        Deletion result

    Raises:
        HTTPException 404: If subscription not found
        HTTPException 500: If database error
    """
    from portal.backend.src.repositories.push_subscription_repo import PushSubscriptionRepository

    try:
        user_id = current_user["user_id"]

        repo = PushSubscriptionRepository()
        deleted = repo.delete_by_endpoint(user_id, request.endpoint)

        if deleted:
            logger.info(
                f"Deleted push subscription for user {user_id}",
                extra={"user_id": user_id},
            )
            return DeletePushSubscriptionResponse(
                success=True,
                message="Successfully unsubscribed from push notifications",
            )
        else:
            return DeletePushSubscriptionResponse(
                success=False,
                message="Subscription not found",
            )

    except Exception as e:
        logger.error(f"Failed to delete push subscription: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to unsubscribe from push notifications"},
        )
