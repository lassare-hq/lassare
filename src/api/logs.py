"""
Audit Logs API Routes

GET /v1/logs endpoint with query parameters and pagination.

Features:
- Admin-only access
- Filter by time range, actor, event type, request ID
- Cursor-based pagination
- PII redaction for non-privileged users

Audit & Observability
"""

import logging
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from src.api.dependencies import require_admin
from src.repositories.audit_repo import AuditRepository
from src.services.audit_service import AuditService, EventType
from src.utils.pii_redaction import PIIRedactor

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1", tags=["logs"])


# Dependencies
def get_audit_service() -> AuditService:
    """Get AuditService instance."""
    return AuditService(audit_repo=AuditRepository(), pii_redactor=PIIRedactor())


@router.get("/logs", response_model=dict[str, Any])
async def get_logs(
    # Query parameters
    start: str | None = Query(None, description="Start time in ISO 8601 format (e.g., 2025-10-28T00:00:00Z)"),
    end: str | None = Query(None, description="End time in ISO 8601 format"),
    actorId: str | None = Query(None, alias="actorId", description="Filter by actor (user ID or email)"),
    eventType: str | None = Query(
        None,
        alias="eventType",
        description="Filter by event type (created, decision, notification_sent, expired, etc.)",
    ),
    requestId: str | None = Query(None, alias="requestId", description="Filter by request ID"),
    limit: int = Query(100, ge=1, le=1000, description="Maximum number of results per page (default: 100, max: 1000)"),
    cursor: str | None = Query(None, description="Pagination cursor from previous response"),
    # Dependencies
    current_user: dict = Depends(require_admin),
    audit_service: AuditService = Depends(get_audit_service),
):
    """
    Query audit logs with filters and pagination.

    Requires admin role. Returns PII-redacted logs for non-privileged users.

    Args:
        start: Start time filter (ISO 8601)
        end: End time filter (ISO 8601)
        actorId: Filter by actor
        eventType: Filter by event type
        requestId: Filter by specific request
        limit: Results per page
        cursor: Pagination cursor
        current_user: Authenticated admin user
        audit_service: AuditService instance

    Returns:
        Dict with:
            - items: List of audit entries
            - nextCursor: Pagination cursor for next page (null if no more results)

    Raises:
        400: Invalid query parameters
        403: User not admin
    """
    try:
        # Parse datetime parameters
        start_time = None
        end_time = None

        if start:
            try:
                start_time = datetime.fromisoformat(start.replace("Z", "+00:00"))
            except ValueError as e:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid start time format: {start}. Use ISO 8601 format (e.g., 2025-10-28T00:00:00Z)",
                ) from e

        if end:
            try:
                end_time = datetime.fromisoformat(end.replace("Z", "+00:00"))
            except ValueError as e:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid end time format: {end}. Use ISO 8601 format",
                ) from e

        # Validate time range
        if start_time and end_time and start_time >= end_time:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="start time must be before end time")

        # Parse event type
        event_type_enum = None
        if eventType:
            try:
                event_type_enum = EventType(eventType)
            except ValueError as e:
                valid_types = [e.value for e in EventType]
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid event type: {eventType}. Valid types: {', '.join(valid_types)}",
                ) from e

        # Check if user has privileged access (for full PII visibility)
        # For now, all admins are privileged
        is_privileged = "admin" in current_user.get("roles", [])

        # Query audit logs
        result = audit_service.query_logs(
            company_id=current_user["company_id"],
            start_time=start_time,
            end_time=end_time,
            actor=actorId,
            event_type=event_type_enum,
            request_id=requestId,
            is_privileged=is_privileged,
            limit=limit,
            cursor=cursor,
        )

        # Format response (camelCase for API)
        return {
            "items": [
                {
                    "requestId": entry.request_id,
                    "companyId": entry.company_id,
                    "eventType": entry.event_type,
                    "actor": entry.actor,
                    "details": entry.details,
                    "timestamp": entry.timestamp,
                }
                for entry in result["items"]
            ],
            "nextCursor": result.get("next_cursor"),
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to query audit logs: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Failed to query audit logs"
        ) from e
