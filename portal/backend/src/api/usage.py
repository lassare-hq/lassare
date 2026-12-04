from portal.backend.src.api.dependencies import get_current_user

"""
Usage Monitoring Endpoints

REST API for usage statistics and MCP usage tracking.

Endpoints:
- GET /usage: Get usage statistics
- POST /usage/mcp (internal): Increment MCP usage

Authorization: Requires JWT auth (public) or internal sync secret (internal)
"""

import logging
import os
from datetime import UTC, datetime, timedelta
from enum import Enum

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from portal.backend.src.repositories.company_repo import CompanyRepository
from portal.backend.src.repositories.usage_metrics_repository import UsageMetricsRepository
from portal.backend.src.utils.timezone import (
    get_company_timezone,
    get_period_key_daily,
    get_period_key_monthly,
)
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/usage", tags=["Usage"])

# Initialize repositories
company_repo = CompanyRepository()
usage_repo = UsageMetricsRepository()


# ============================================================================
# Helper: Get Current User
# ============================================================================





# ============================================================================
# Response Models
# ============================================================================


class UsageStats(BaseModel):
    """Usage statistics for a time period"""

    model_config = {"populate_by_name": True}

    period: str
    period_type: str = Field(..., alias="periodType", description="daily or monthly")
    total_requests: int = Field(..., alias="totalRequests")
    approved_count: int = Field(..., alias="approvedCount")
    rejected_count: int = Field(..., alias="rejectedCount")
    pending_count: int = Field(..., alias="pendingCount")
    expired_count: int = Field(..., alias="expiredCount")
    webhook_deliveries: int = Field(..., alias="webhookDeliveries")
    webhook_failures: int = Field(..., alias="webhookFailures")
    # MCP metrics
    mcp_ask_count: int = Field(default=0, alias="mcpAskCount")
    mcp_pause_count: int = Field(default=0, alias="mcpPauseCount")
    mcp_questions_answered: int = Field(default=0, alias="mcpQuestionsAnswered")


class UsageResponse(BaseModel):
    """Complete usage response"""

    model_config = {"populate_by_name": True}

    current_period: UsageStats = Field(..., alias="currentPeriod")
    previous_period: UsageStats | None = Field(None, alias="previousPeriod")


# ============================================================================
# GET /usage - Get Usage Statistics
# ============================================================================


@router.get("", response_model=UsageResponse)
async def get_usage_statistics(
    current_user: dict = Depends(get_current_user),
    period_type: str = Query("daily", alias="periodType", pattern="^(daily|monthly)$"),
) -> UsageResponse:
    """
    Get usage statistics for the current and previous period.

    Args:
        current_user: Current authenticated user
        period_type: Type of period to query (daily or monthly)

    Returns:
        Usage statistics

    Raises:
        HTTPException 500: Failed to retrieve usage data
    """
    try:
        company_id = current_user["company_id"]

        # Get company details (eventually consistent read for dashboard)
        company = company_repo.get_by_id(company_id)
        if not company:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": "not_found",
                    "message": "Company not found",
                    "documentationUrl": "https://docs.lassare.com/errors",
                },
            )

        # Get company timezone for period key calculations
        company_tz = company.timezone if company.timezone else "UTC"
        tz = get_company_timezone(company_tz)

        # Get current period metrics using company timezone
        if period_type == "daily":
            current_period_key = get_period_key_daily(company_tz)
            yesterday = datetime.now(tz) - timedelta(days=1)
            previous_period_key = yesterday.strftime("%Y-%m-%d")
        else:  # monthly
            current_period_key = get_period_key_monthly(company_tz)
            first_of_month = datetime.now(tz).replace(day=1)
            last_month = first_of_month - timedelta(days=1)
            previous_period_key = last_month.strftime("%Y-%m")

        current_metrics = usage_repo.get(company_id, current_period_key)
        previous_metrics = usage_repo.get(company_id, previous_period_key)

        # Build current period stats (use zeros if no data yet)
        current_period = UsageStats(
            period=current_period_key,
            period_type=period_type,
            total_requests=current_metrics.total_requests if current_metrics else 0,
            approved_count=current_metrics.approved_count if current_metrics else 0,
            rejected_count=current_metrics.rejected_count if current_metrics else 0,
            pending_count=current_metrics.pending_count if current_metrics else 0,
            expired_count=current_metrics.expired_count if current_metrics else 0,
            webhook_deliveries=current_metrics.webhook_deliveries if current_metrics else 0,
            webhook_failures=current_metrics.webhook_failures if current_metrics else 0,
            mcp_ask_count=current_metrics.mcp_ask_count if current_metrics else 0,
            mcp_pause_count=current_metrics.mcp_pause_count if current_metrics else 0,
            mcp_questions_answered=current_metrics.mcp_questions_answered if current_metrics else 0,
        )

        # Build previous period stats
        previous_period = None
        if previous_metrics:
            previous_period = UsageStats(
                period=previous_period_key,
                period_type=period_type,
                total_requests=previous_metrics.total_requests,
                approved_count=previous_metrics.approved_count,
                rejected_count=previous_metrics.rejected_count,
                pending_count=previous_metrics.pending_count,
                expired_count=previous_metrics.expired_count,
                webhook_deliveries=previous_metrics.webhook_deliveries,
                webhook_failures=previous_metrics.webhook_failures,
                mcp_ask_count=getattr(previous_metrics, 'mcp_ask_count', 0),
                mcp_pause_count=getattr(previous_metrics, 'mcp_pause_count', 0),
                mcp_questions_answered=getattr(previous_metrics, 'mcp_questions_answered', 0),
            )

        logger.info(
            f"Retrieved usage statistics for company {company_id}",
            extra={"company_id": company_id},
        )

        return UsageResponse(
            current_period=current_period,
            previous_period=previous_period,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get usage statistics: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to retrieve usage statistics",
                "details": str(e),
                "documentationUrl": "https://docs.lassare.com/errors",
            },
        )


# ============================================================================
# POST /usage/mcp - Increment MCP Usage (Internal)
# ============================================================================


class MCPUsageType(str, Enum):
    """MCP usage event types"""

    ASK = "ask"
    PAUSE = "pause"
    ANSWER = "answer"


class MCPUsageRequest(BaseModel):
    """Request to increment MCP usage"""

    model_config = {"populate_by_name": True}

    company_id: str = Field(..., alias="companyId")
    event_type: MCPUsageType = Field(..., alias="eventType")
    user_id: str | None = Field(None, alias="userId")


class MCPUsageResponse(BaseModel):
    """Response for MCP usage increment"""

    success: bool = True


MCP_SYNC_SECRET = os.getenv("MCP_SYNC_SECRET", "")


async def verify_mcp_sync_secret(
    authorization: str = Header(None, alias="Authorization"),
) -> None:
    """Verify MCP sync secret for internal endpoints."""
    if not MCP_SYNC_SECRET:
        # If no secret configured, reject all requests
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="MCP sync not configured",
        )

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid authorization",
        )

    token = authorization[7:]  # Remove "Bearer " prefix
    if token != MCP_SYNC_SECRET:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid sync secret",
        )


@router.post("/mcp", response_model=MCPUsageResponse)
async def increment_mcp_usage(
    request: MCPUsageRequest,
    _: None = Depends(verify_mcp_sync_secret),
) -> MCPUsageResponse:
    """
    Increment MCP usage.

    Internal endpoint called by MCP servers to track tool usage.
    Authenticated via MCP_SYNC_SECRET header.

    Args:
        request: Usage increment request
        _: Authorization verification dependency

    Returns:
        Success response
    """
    try:
        company_id = request.company_id
        event_type = request.event_type

        # Get company timezone for period key
        company = company_repo.get_by_id(company_id)
        company_tz = company.timezone if company and company.timezone else "UTC"

        # Get or create today's metrics using company timezone
        today = get_period_key_daily(company_tz)
        metrics = usage_repo.get(company_id, today)

        if not metrics:
            # Create new metrics for today
            now = datetime.now(UTC).isoformat()
            metrics = {
                "company_id": company_id,
                "period": today,
                "period_type": "daily",
                "total_requests": 0,
                "approved_count": 0,
                "rejected_count": 0,
                "pending_count": 0,
                "expired_count": 0,
                "webhook_deliveries": 0,
                "webhook_failures": 0,
                "mcp_ask_count": 0,
                "mcp_pause_count": 0,
                "mcp_questions_answered": 0,
                "created_at": now,
                "updated_at": now,
            }

        # Increment appropriate counter
        if event_type == MCPUsageType.ASK:
            usage_repo.increment_mcp_ask(company_id, today)
        elif event_type == MCPUsageType.PAUSE:
            usage_repo.increment_mcp_pause(company_id, today)
        elif event_type == MCPUsageType.ANSWER:
            usage_repo.increment_mcp_answer(company_id, today)

        logger.info(
            "MCP usage incremented",
            extra={
                "company_id": company_id,
                "event_type": event_type.value,
                "user_id": request.user_id,
            },
        )

        return MCPUsageResponse(success=True)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to increment MCP usage: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": "Failed to increment usage",
            },
        )
