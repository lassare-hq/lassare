"""
Microsoft Teams Integration API Endpoints

- POST /v1/test/teams endpoint for Portal test button

Endpoints:
- POST /v1/test/teams: Send test Adaptive Card to Teams user/channel

Authorization: Requires API key (internal Portal → Gateway communication)
"""

import logging

from fastapi import APIRouter
from pydantic import BaseModel, Field

from src.connectors.base import (
    NotificationContent,
    NotificationTarget,
    NotificationType,
    UrgencyLevel,
)
from src.connectors.teams import create_teams_connector
from src.repositories.teams_repo import get_teams_repo

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/test", tags=["Teams"])


# ============================================================================
# Request/Response Models
# ============================================================================


class TestTeamsRequest(BaseModel):
    """Request to send a test Teams notification."""

    company_id: str = Field(
        ...,
        alias="companyId",
        description="Company ID for Teams workspace lookup",
    )
    target_type: str = Field(
        ...,
        alias="targetType",
        description="Target type: 'teams_user' or 'teams_channel'",
    )
    target_id: str = Field(
        ...,
        alias="targetId",
        description="Teams user ID or channel ID (team_id:channel_id)",
    )

    model_config = {"populate_by_name": True}


class ValidateTeamsIdRequest(BaseModel):
    """Request to validate a Teams user or channel ID."""

    company_id: str = Field(
        ...,
        alias="companyId",
        description="Company ID for Teams workspace lookup",
    )
    teams_id: str = Field(
        ...,
        alias="teamsId",
        description="Teams user ID or channel ID to validate",
    )
    id_type: str = Field(
        ...,
        alias="idType",
        description="ID type: 'user' or 'channel'",
    )

    model_config = {"populate_by_name": True}


class TestTeamsResponse(BaseModel):
    """Response for Teams test notification."""

    success: bool = Field(..., description="Whether the test message was sent")
    message_id: str | None = Field(
        default=None,
        alias="messageId",
        description="Teams message ID if successful",
    )
    error: str | None = Field(
        default=None,
        description="Error message if test failed",
    )
    latency_ms: float | None = Field(
        default=None,
        alias="latencyMs",
        description="Delivery latency in milliseconds",
    )

    model_config = {"populate_by_name": True}


# ============================================================================
# Endpoints
# ============================================================================


@router.post("/teams", response_model=TestTeamsResponse)
async def test_teams_notification(request: TestTeamsRequest) -> TestTeamsResponse:
    """
    Send a test Adaptive Card to a Teams user or channel.

    Used by Portal's "Test Connection" button to verify Teams integration.

    Args:
        request: Test request with company_id, target_type, and target_id

    Returns:
        TestTeamsResponse with success status and message details
    """
    try:
        # Get Teams connector for company
        connector = await create_teams_connector(request.company_id)

        if not connector:
            return TestTeamsResponse(
                success=False,
                error="Teams workspace not configured or not active for this company",
            )

        # Build test notification content
        content = NotificationContent(
            request_id="test-" + request.target_id[:8],
            company_id=request.company_id,
            title="Test Notification from Lassare",
            description="This is a test notification to verify your Teams integration is working correctly.",
            metadata={"test": "true", "source": "Portal Test Button"},
            urgency=UrgencyLevel.STANDARD,
            notification_type=NotificationType.INITIAL,
            created_at="2025-01-01T00:00:00Z",  # Placeholder
            expires_at="2025-12-31T23:59:59Z",  # Placeholder
            company_timezone="UTC",
            locale="en-US",
            environment="staging",  # Show staging badge
        )

        # Build target
        target = NotificationTarget(
            target_type=request.target_type,
            target_id=request.target_id,
        )

        # Send test notification
        results = await connector.send_notification(content, [target])

        if results and results[0].success:
            return TestTeamsResponse(
                success=True,
                message_id=results[0].message_id,
                latency_ms=results[0].latency_ms,
            )
        else:
            error = results[0].error if results else "Unknown error"
            return TestTeamsResponse(
                success=False,
                error=error,
                latency_ms=results[0].latency_ms if results else None,
            )

    except Exception as e:
        logger.error(f"Test Teams notification failed: {e}", exc_info=True)
        return TestTeamsResponse(
            success=False,
            error=str(e),
        )


@router.post("/teams/validate", response_model=dict)
async def validate_teams_id(request: ValidateTeamsIdRequest) -> dict:
    """
    Validate a Teams user or channel ID.

    Used by Portal to verify that a Teams ID exists before saving.

    Note: Unlike Slack, Teams validation requires attempting to send
    a message or using Graph API to look up the user/channel.
    For now, we just verify the connector can be created.

    Args:
        request: Validation request with company_id, teams_id, and id_type

    Returns:
        Dict with 'valid' boolean and optional error
    """
    try:
        # Check if Teams is configured for this company
        teams_repo = get_teams_repo()
        teams_auth = teams_repo.get_by_company_id(request.company_id)

        if not teams_auth:
            return {
                "valid": False,
                "error": "Teams not configured for this company",
            }

        if not teams_auth.is_active():
            return {
                "valid": False,
                "error": f"Teams integration is {teams_auth.status.value}",
            }

        # For now, we can't validate the specific ID without Graph API calls
        # that might fail or require additional permissions.
        # Just return valid if Teams is configured.
        # Full validation will happen on first send attempt.
        return {
            "valid": True,
            "type": request.id_type,
            "warning": "ID will be validated on first notification attempt",
        }

    except Exception as e:
        logger.error(f"Teams ID validation failed: {e}", exc_info=True)
        return {
            "valid": False,
            "error": str(e),
        }
