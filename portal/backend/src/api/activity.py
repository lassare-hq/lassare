"""
Activity Log API Endpoints

- REST API for viewing project notification activity logs
- Dashboard: GET /activities/recent for company-wide recent activities

Endpoints:
- GET /activities/recent - Get recent company activities for dashboard
- GET /projects/{project_id}/activity - Get notification activity log

This endpoint reads from Gateway's DynamoDB table (lassare-main-{env})
where notification delivery events are logged.

Unified Notification Channel Architecture
"""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from portal.backend.src.api.dependencies import get_current_user
from portal.backend.src.repositories.activity_repository import ActivityRepository
from portal.backend.src.repositories.notification_audit_repo import (
    NotificationAuditListResponse,
    NotificationAuditRepository,
)
from portal.backend.src.repositories.project_repository import ProjectRepository
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Activity"])


# Module-level singletons (reuse boto3 resources across requests)
_notification_audit_repo = NotificationAuditRepository()
_project_repo = ProjectRepository()
_activity_repo = ActivityRepository()


def get_notification_audit_repo() -> NotificationAuditRepository:
    """Dependency injection for notification audit repository."""
    return _notification_audit_repo


def get_project_repo() -> ProjectRepository:
    """Dependency injection for project repository."""
    return _project_repo


def get_activity_repo() -> ActivityRepository:
    """Dependency injection for activity repository."""
    return _activity_repo


# ============================================================================
# Response Models
# ============================================================================


class RecentActivityItem(BaseModel):
    """Single activity item for dashboard."""

    model_config = ConfigDict(populate_by_name=True)

    event_id: str = Field(..., alias="eventId")
    event_type: str = Field(..., alias="eventType")
    description: str
    user_email: str = Field(..., alias="userEmail")
    timestamp: str
    project_id: str | None = Field(default=None, alias="projectId")


class RecentActivitiesResponse(BaseModel):
    """Response for recent activities endpoint."""

    model_config = ConfigDict(populate_by_name=True)

    activities: list[RecentActivityItem]
    total: int


class ActivityStatsResponse(BaseModel):
    """Response model for activity statistics."""

    model_config = ConfigDict(populate_by_name=True)

    total: int = Field(..., description="Total notification count")
    by_channel: dict[str, int] = Field(..., alias="byChannel", description="Count by channel")
    by_status: dict[str, int] = Field(..., alias="byStatus", description="Count by status")
    avg_latency_ms: int = Field(..., alias="avgLatencyMs", description="Average latency in ms")


# ============================================================================
# GET /activities/recent - Dashboard Recent Activities
# ============================================================================


@router.get(
    "/activities/recent",
    response_model=RecentActivitiesResponse,
    summary="Get recent company activities",
    description="Retrieve recent activity log for the dashboard.",
)
async def get_recent_activities(
    current_user: Annotated[dict, Depends(get_current_user)],
    activity_repo: Annotated[ActivityRepository, Depends(get_activity_repo)],
    limit: Annotated[int, Query(ge=1, le=20, description="Maximum items to return")] = 5,
) -> RecentActivitiesResponse:
    """
    Get recent company activities for the dashboard.

    Returns the most recent activities across the company, including:
    - API key created/revoked
    - Project created/updated
    - Team member invited/joined
    - Login events
    - Settings changes

    Results are sorted by timestamp, newest first.
    """
    company_id = current_user.get("company_id")

    if not company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User must belong to a company",
        )

    try:
        # Query recent activities for the company
        activities, _ = activity_repo.query_by_company(
            company_id=company_id,
            limit=limit,
        )

        # Convert to response format
        items = [
            RecentActivityItem(
                event_id=act.event_id,
                event_type=act.event_type.value,
                description=act.description,
                user_email=act.user_email,
                timestamp=act.timestamp,
                project_id=act.project_id,
            )
            for act in activities
        ]

        logger.info(
            f"Retrieved {len(items)} recent activities for company {company_id}",
            extra={"company_id": company_id, "count": len(items)},
        )

        return RecentActivitiesResponse(activities=items, total=len(items))

    except Exception as e:
        logger.error(f"Failed to fetch recent activities: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve recent activities",
        )


# ============================================================================
# GET /projects/{project_id}/activity - Project Notification Activity
# ============================================================================


@router.get(
    "/projects/{project_id}/activity",
    response_model=NotificationAuditListResponse,
    summary="Get project activity log",
    description="Retrieve notification delivery history for a project.",
)
async def get_project_activity(
    project_id: str,
    current_user: Annotated[dict, Depends(get_current_user)],
    audit_repo: Annotated[NotificationAuditRepository, Depends(get_notification_audit_repo)],
    project_repo: Annotated[ProjectRepository, Depends(get_project_repo)],
    channel: Annotated[str | None, Query(description="Filter by channel (email, slack, webhook)")] = None,
    status_filter: Annotated[str | None, Query(alias="status", description="Filter by status (sent, failed)")] = None,
    start_date: Annotated[str | None, Query(alias="startDate", description="Filter by start date (ISO 8601)")] = None,
    end_date: Annotated[str | None, Query(alias="endDate", description="Filter by end date (ISO 8601)")] = None,
    limit: Annotated[int, Query(ge=1, le=100, description="Maximum items to return")] = 50,
    cursor: Annotated[str | None, Query(description="Pagination cursor")] = None,
) -> NotificationAuditListResponse:
    """
    Get notification activity log for a project.

    Returns a paginated list of notification delivery attempts including:
    - Channel (email, Slack, webhook)
    - Recipient
    - Status (sent, failed)
    - Timestamp
    - Latency
    - Error message (if failed)

    Results are sorted by timestamp, newest first.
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

    # Query notification audit entries
    response = audit_repo.get_by_project(
        project_id=project_id,
        company_id=company_id,
        channel=channel,
        status=status_filter,
        start_date=start_date,
        end_date=end_date,
        limit=limit,
        cursor=cursor,
    )

    return response


@router.get(
    "/projects/{project_id}/activity/stats",
    response_model=ActivityStatsResponse,
    summary="Get project activity statistics",
    description="Get notification delivery statistics for a project.",
)
async def get_project_activity_stats(
    project_id: str,
    current_user: Annotated[dict, Depends(get_current_user)],
    audit_repo: Annotated[NotificationAuditRepository, Depends(get_notification_audit_repo)],
    project_repo: Annotated[ProjectRepository, Depends(get_project_repo)],
    start_date: Annotated[str | None, Query(alias="startDate", description="Filter by start date (ISO 8601)")] = None,
    end_date: Annotated[str | None, Query(alias="endDate", description="Filter by end date (ISO 8601)")] = None,
) -> ActivityStatsResponse:
    """
    Get notification statistics for a project.

    Returns aggregate statistics including:
    - Total notification count
    - Count by channel (email, Slack, webhook)
    - Count by status (sent, failed)
    - Average latency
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

    # Get statistics
    stats = audit_repo.get_stats_by_project(
        project_id=project_id,
        start_date=start_date,
        end_date=end_date,
    )

    return ActivityStatsResponse(
        total=stats["total"],
        byChannel=stats["by_channel"],
        byStatus=stats["by_status"],
        avgLatencyMs=stats["avg_latency_ms"],
    )
