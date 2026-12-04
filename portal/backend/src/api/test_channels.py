"""
Channel Test Proxy API Endpoints

REST API for testing notification channels.

These endpoints proxy test requests to Gateway's test endpoints:
- POST /projects/{project_id}/test/email - Proxy to Gateway's POST /v1/test/email
- POST /projects/{project_id}/test/slack - Proxy to Gateway's POST /v1/test/slack
- POST /projects/{project_id}/test/webhook - Proxy to Gateway's POST /v1/test/webhook

Portal validates the request and forwards to Gateway, which performs the actual
delivery test using the project's channel configuration.

Unified Notification Channel Architecture
"""

import logging
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from portal.backend.src.api.dependencies import get_current_user
from portal.backend.src.repositories.channel_config_repo import ProjectChannelConfigRepository
from portal.backend.src.repositories.project_repository import ProjectRepository
from pydantic import BaseModel, ConfigDict, EmailStr, Field

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Channel Tests"])

# Timeout for test requests (10 seconds)
TEST_TIMEOUT_SECONDS = 10.0


# Module-level singletons (reuse boto3 resources across requests)
_channel_config_repo = ProjectChannelConfigRepository()
_project_repo = ProjectRepository()


def get_channel_config_repo() -> ProjectChannelConfigRepository:
    """Dependency injection for channel config repository."""
    return _channel_config_repo


def get_project_repo() -> ProjectRepository:
    """Dependency injection for project repository."""
    return _project_repo


# Request/Response models
class TestEmailRequest(BaseModel):
    """Request body for testing email channel."""

    model_config = ConfigDict(populate_by_name=True)

    recipient_email: EmailStr = Field(
        ...,
        alias="recipientEmail",
        description="Email address to send test to",
    )


class TestSlackRequest(BaseModel):
    """Request body for testing Slack channel."""

    model_config = ConfigDict(populate_by_name=True)

    channel_id: str = Field(
        ...,
        alias="channelId",
        description="Slack channel ID to send test message to",
    )
    workspace_id: str = Field(
        ...,
        alias="workspaceId",
        description="Slack workspace ID",
    )


class TestWebhookRequest(BaseModel):
    """Request body for testing webhook channel."""

    model_config = ConfigDict(populate_by_name=True)

    webhook_url: str = Field(
        ...,
        alias="webhookUrl",
        description="Webhook URL to send test to",
    )
    secret: str | None = Field(
        default=None,
        description="HMAC signing secret (optional for test)",
    )


class TestResponse(BaseModel):
    """Response body for channel test results."""

    model_config = ConfigDict(populate_by_name=True)

    success: bool = Field(..., description="Whether the test succeeded")
    message: str = Field(..., description="Result message")
    latency_ms: int | None = Field(default=None, alias="latencyMs", description="Delivery latency in milliseconds")
    response_code: int | None = Field(default=None, alias="responseCode", description="HTTP response code")
    error_details: str | None = Field(default=None, alias="errorDetails", description="Error details if failed")


@router.post(
    "/projects/{project_id}/test/email",
    response_model=TestResponse,
    summary="Test email channel",
    description="Send a test email to verify email delivery configuration.",
)
async def test_email_channel(
    project_id: str,
    request: TestEmailRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    project_repo: Annotated[ProjectRepository, Depends(get_project_repo)],
) -> TestResponse:
    """
    Test email channel by sending a test email.

    Sends a simple test email to the specified recipient to verify
    email delivery is working correctly.
    """
    company_id = current_user.get("company_id")
    user_id = current_user.get("user_id")

    if not company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User must belong to a company",
        )

    # Verify project exists and belongs to company
    project = project_repo.find_by_project_id(company_id, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found",
        )

    # For now, implement email test directly using Portal's email service
    # In production, this would proxy to Gateway
    try:
        from portal.backend.src.services.email_service import EmailService

        email_service = EmailService()

        # Send test email
        import time

        start_time = time.time()

        await email_service.send_test_email(
            to_email=request.recipient_email,
            project_name=project.name if hasattr(project, "name") else project_id,
            sender_name=user_id,
        )

        latency_ms = int((time.time() - start_time) * 1000)

        logger.info(f"Email test successful for project {project_id} to {request.recipient_email}")

        return TestResponse(
            success=True,
            message=f"Test email sent successfully to {request.recipient_email}",
            latencyMs=latency_ms,
        )

    except Exception as e:
        logger.error(f"Email test failed for project {project_id}: {e}")
        return TestResponse(
            success=False,
            message="Failed to send test email",
            errorDetails=str(e),
        )


@router.post(
    "/projects/{project_id}/test/slack",
    response_model=TestResponse,
    summary="Test Slack channel",
    description="Send a test message to verify Slack integration.",
)
async def test_slack_channel(
    project_id: str,
    request: TestSlackRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    project_repo: Annotated[ProjectRepository, Depends(get_project_repo)],
    channel_repo: Annotated[ProjectChannelConfigRepository, Depends(get_channel_config_repo)],
) -> TestResponse:
    """
    Test Slack channel by sending a test message.

    Sends a simple test message to the specified Slack channel to verify
    the Slack integration is working correctly.
    """
    company_id = current_user.get("company_id")

    if not company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User must belong to a company",
        )

    # Verify project exists and belongs to company
    project = project_repo.find_by_project_id(company_id, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found",
        )

    # Get channel config to retrieve Slack bot token
    config = channel_repo.get_by_project_id(project_id, company_id)

    # For now, return a placeholder response
    # In production, this would use the Slack SDK to send a message
    logger.info(f"Slack test requested for project {project_id} to channel {request.channel_id}")

    return TestResponse(
        success=False,
        message="Slack integration testing requires Gateway connection. Configure Slack in Gateway settings.",
        errorDetails="Slack test endpoint not yet implemented - requires Gateway proxy",
    )


@router.post(
    "/projects/{project_id}/test/webhook",
    response_model=TestResponse,
    summary="Test webhook channel",
    description="Send a test webhook to verify webhook delivery.",
)
async def test_webhook_channel(
    project_id: str,
    request: TestWebhookRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    project_repo: Annotated[ProjectRepository, Depends(get_project_repo)],
) -> TestResponse:
    """
    Test webhook channel by sending a test POST request.

    Sends a test webhook payload to the specified URL with HMAC signature
    (if secret provided) to verify webhook delivery is working.
    """
    company_id = current_user.get("company_id")
    user_id = current_user.get("user_id")

    if not company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User must belong to a company",
        )

    # Verify project exists and belongs to company
    project = project_repo.find_by_project_id(company_id, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found",
        )

    # Validate webhook URL
    if not request.webhook_url.startswith("https://"):
        return TestResponse(
            success=False,
            message="Webhook URL must use HTTPS",
            errorDetails="Only HTTPS URLs are allowed for webhook endpoints",
        )

    # Build test payload
    import time
    from datetime import UTC, datetime

    test_payload = {
        "event": "test.webhook",
        "project_id": project_id,
        "timestamp": datetime.now(UTC).isoformat(),
        "message": "This is a test webhook from Lassare Portal",
        "triggered_by": user_id,
    }

    # Calculate HMAC signature if secret provided
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Lassare-Webhook/1.0",
        "X-Lassare-Event": "test.webhook",
        "X-Lassare-Project-ID": project_id,
    }

    if request.secret:
        import hashlib
        import hmac
        import json

        payload_bytes = json.dumps(test_payload, sort_keys=True).encode("utf-8")
        signature = hmac.new(
            request.secret.encode("utf-8"),
            payload_bytes,
            hashlib.sha256,
        ).hexdigest()
        headers["X-Lassare-Signature"] = f"sha256={signature}"

    # Send test webhook
    try:
        start_time = time.time()

        async with httpx.AsyncClient(timeout=TEST_TIMEOUT_SECONDS) as client:
            response = await client.post(
                request.webhook_url,
                json=test_payload,
                headers=headers,
            )

        latency_ms = int((time.time() - start_time) * 1000)

        if response.is_success:
            logger.info(f"Webhook test successful for project {project_id} to {request.webhook_url}")
            return TestResponse(
                success=True,
                message=f"Webhook delivered successfully (HTTP {response.status_code})",
                latencyMs=latency_ms,
                responseCode=response.status_code,
            )
        else:
            logger.warning(f"Webhook test failed for project {project_id}: HTTP {response.status_code}")
            return TestResponse(
                success=False,
                message=f"Webhook endpoint returned error (HTTP {response.status_code})",
                latencyMs=latency_ms,
                responseCode=response.status_code,
                errorDetails=response.text[:500] if response.text else None,
            )

    except httpx.TimeoutException:
        logger.warning(f"Webhook test timed out for project {project_id}")
        return TestResponse(
            success=False,
            message=f"Webhook request timed out after {TEST_TIMEOUT_SECONDS} seconds",
            errorDetails="The endpoint did not respond within the timeout period",
        )

    except httpx.ConnectError as e:
        logger.warning(f"Webhook test connection failed for project {project_id}: {e}")
        return TestResponse(
            success=False,
            message="Failed to connect to webhook endpoint",
            errorDetails=f"Connection error: {str(e)}",
        )

    except Exception as e:
        logger.error(f"Webhook test failed for project {project_id}: {e}")
        return TestResponse(
            success=False,
            message="Webhook test failed",
            errorDetails=str(e),
        )
