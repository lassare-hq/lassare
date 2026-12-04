"""
Admin Backoffice API Endpoints

User Story 7 - Admin Backoffice
Admin Portal Improvements

Provides Lassare staff with admin operations:
- Company management (list, view details, suspend/unsuspend, notes)
- Account closure management
- User management (list users, force password reset, disable, transfer ownership)
- Webhook circuit breaker reset
- Audit log access

Security:
- Separate Cognito user pool for admin staff
- RBAC with viewer/operator/superadmin roles
- All actions logged to audit trail
"""

import os
from datetime import UTC, datetime, timedelta
from typing import Annotated

import boto3
from aws_lambda_powertools import Logger, Tracer
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from portal.backend.src.api.middleware.admin_rbac import require_admin_role
from portal.backend.src.models.admin_models import (
    ActivityLogResponse,
    AdminCancelClosureRequest,
    AdminCancelClosureResponse,
    AdminExpediteDeleteRequest,
    AdminExpediteDeleteResponse,
    AdminExtendClosureRequest,
    AdminExtendClosureResponse,
    AdminInitiateClosureRequest,
    AdminInitiateClosureResponse,
    AdminNotesRequest,
    AdminNotesResponse,
    AuditLogResponse,
    CompanyDetails,
    CompanyListResponse,
    CompanyUserSummary,
    CompanyUsersResponse,
    DashboardActivityResponse,
    DashboardStats,
    DisableUserRequest,
    DisableUserResponse,
    ForcePasswordResetResponse,
    PendingClosuresResponse,
    PendingClosureSummary,
    RecentActivity,
    SuspendRequest,
    SuspendResponse,
    TransferOwnershipRequest,
    TransferOwnershipResponse,
    UnsuspendRequest,
    UnsuspendResponse,
)
from portal.backend.src.services.admin_service import AdminService
from portal.backend.src.utils.client_ip import get_client_ip
from pydantic import BaseModel, Field

logger = Logger(service="admin-api")
tracer = Tracer(service="admin-api")
router = APIRouter(prefix="/admin", tags=["admin"])

# AWS clients
dynamodb = boto3.resource("dynamodb")
sqs = boto3.client("sqs")

# Services
admin_service = AdminService()


# ============================================================================
# GET /admin/dashboard/stats - Dashboard Statistics
# ============================================================================


@router.get("/dashboard/stats", response_model=DashboardStats)
@tracer.capture_method
async def get_dashboard_stats(
    admin_user: Annotated[dict, Depends(require_admin_role(["viewer", "operator", "superadmin"]))],
) -> DashboardStats:
    """
    Get admin dashboard statistics.

    Queries DynamoDB for:
    - Total companies count
    - Total users count across all companies
    - Active webhooks count

    Requires: viewer, operator, or superadmin role
    """
    try:
        table_name = os.getenv("PORTAL_TABLE_NAME", "lassare-portal-dev")
        table = dynamodb.Table(table_name)

        # Count total companies (PK starts with COMPANY#, SK=METADATA)
        company_response = table.scan(
            FilterExpression="begins_with(PK, :pk_prefix) AND SK = :sk",
            ExpressionAttributeValues={":pk_prefix": "COMPANY#", ":sk": "METADATA"},
            Select="COUNT",
        )
        total_companies = company_response.get("Count", 0)

        # Count total users (SK starts with USER#)
        user_response = table.scan(
            FilterExpression="begins_with(SK, :sk_prefix)",
            ExpressionAttributeValues={":sk_prefix": "USER#"},
            Select="COUNT",
        )
        total_users = user_response.get("Count", 0)

        # Count active webhooks (SK starts with WEBHOOK#, enabled=true)
        webhook_response = table.scan(
            FilterExpression="begins_with(SK, :sk_prefix) AND #enabled = :enabled",
            ExpressionAttributeNames={"#enabled": "enabled"},
            ExpressionAttributeValues={":sk_prefix": "WEBHOOK#", ":enabled": True},
            Select="COUNT",
        )
        active_webhooks = webhook_response.get("Count", 0)

        return DashboardStats(
            total_companies=total_companies,
            total_users=total_users,
            active_webhooks=active_webhooks,
        )

    except Exception as e:
        logger.error(f"Failed to fetch dashboard stats: {str(e)}")
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to fetch dashboard statistics: {str(e)}"
        )


# ============================================================================
# GET /admin/dashboard/activity - Recent Activity Feed
# ============================================================================


@router.get("/dashboard/activity", response_model=DashboardActivityResponse)
@tracer.capture_method
async def get_dashboard_activity(
    admin_user: Annotated[dict, Depends(require_admin_role(["viewer", "operator", "superadmin"]))],
    limit: int = Query(10, ge=1, le=50, description="Number of recent activities to return"),
) -> DashboardActivityResponse:
    """
    Get recent admin activity feed.

    Queries admin_actions table for last N actions.
    Maps action types to human-readable descriptions.

    Requires: viewer, operator, or superadmin role
    """
    try:
        table_name = os.getenv("PORTAL_TABLE_NAME", "lassare-portal-dev")
        table = dynamodb.Table(table_name)

        # Query recent admin actions using the correct PK format (ADMIN#AUDIT)
        # SK format is ACTION#{timestamp}#{company_id}
        response = table.query(
            KeyConditionExpression="PK = :pk AND begins_with(SK, :sk_prefix)",
            ExpressionAttributeValues={
                ":pk": "ADMIN#AUDIT",
                ":sk_prefix": "ACTION#",
            },
            ScanIndexForward=False,  # Descending order (most recent first)
            Limit=limit,
        )

        items = response.get("Items", [])

        # Map to RecentActivity format
        activities = []
        for item in items:
            action_type = item.get("action_type", "")
            action_details = item.get("action_details", {})
            target_id = action_details.get("target_id", "")

            # Map action types to descriptions
            action_descriptions = {
                "company_suspend": "Company suspended",
                "company_unsuspend": "Company unsuspended",
                "circuit_breaker_reset": "Circuit breaker reset",
                "dlq_retry": "DLQ entries retried",
                "dlq_purge": "DLQ entries purged",
            }

            action = action_descriptions.get(action_type, action_type.replace("_", " ").title())

            # Determine status from action_details
            activity_status = "success"  # Default
            if "error" in action_details or "failed" in action_details:
                activity_status = "error"
            elif "warning" in action_details:
                activity_status = "warning"

            # Get company_id and name from action_details
            company_id = item.get("company_id", "") or action_details.get("target_id", "")
            company_id = company_id.replace("COMPANY#", "")
            company_name = action_details.get("company_name", "")
            if not company_name:
                company_name = company_id

            # Get admin email from action_details or admin_user_id
            admin_email = action_details.get("admin_email", item.get("admin_user_id", ""))

            activities.append(
                RecentActivity(
                    id=item.get("action_id", item.get("PK", "")),
                    timestamp=item.get("performed_at", datetime.now(UTC).isoformat()),
                    action_type=action_type,
                    action=action,
                    company=company_name,
                    company_id=company_id if company_id else None,
                    admin_email=admin_email,
                    status=activity_status,
                )
            )

        return DashboardActivityResponse(activities=activities, total_count=len(activities))

    except Exception as e:
        logger.error(f"Failed to fetch dashboard activity: {str(e)}")
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to fetch dashboard activity: {str(e)}"
        )


# ============================================================================
# GET /admin/companies - List All Companies
# ============================================================================


@router.get("/companies", response_model=CompanyListResponse)
@tracer.capture_method
async def list_companies(
    admin_user: Annotated[dict, Depends(require_admin_role(["viewer", "operator", "superadmin"]))],
    status_filter: str | None = Query(None, description="Filter by status: active, suspended, pending_closure"),
    sort_by: str = Query("created_at", description="Sort field: created_at, company_name"),
    search: str | None = Query(None, description="Search by company name, email, or ID"),
    limit: int = Query(50, ge=1, le=100, description="Page size"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
) -> CompanyListResponse:
    """
    List all companies with usage statistics.

    Requires: Admin authentication with viewer+ role.

    Returns:
        Company list with usage metrics, DLQ status, circuit breaker health
    """
    logger.info(
        f"Admin {admin_user['user_id']} listing companies",
        extra={
            "admin_user_id": admin_user["user_id"],
            "status_filter": status_filter,
            "sort_by": sort_by,
            "search": search,
            "limit": limit,
            "offset": offset,
        },
    )

    try:
        result = await admin_service.list_companies_with_stats(
            status_filter=status_filter,
            sort_by=sort_by,
            search=search,
            limit=limit,
            offset=offset,
        )

        # Service now returns aggregates calculated from ALL companies
        companies = result["companies"]
        total_count = result["total"]  # Global total (for top cards)
        filtered_count = result["filtered_count"]  # Filtered count (for pagination)
        active_count = result["active_count"]

        return CompanyListResponse(
            companies=companies,
            total_count=total_count,
            filtered_count=filtered_count,
            active_count=active_count,
        )

    except Exception as e:
        logger.error(
            f"Failed to list companies: {e}",
            extra={"admin_user_id": admin_user["user_id"]},
            exc_info=True,
        )
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve company list",
        )


# ============================================================================
# Account Closure Management - Pending Closures List
# NOTE: This route MUST be before /companies/{company_id} to prevent
#       "pending-closures" from matching as a company_id parameter
# ============================================================================


@router.get("/companies/pending-closures", response_model=PendingClosuresResponse)
@tracer.capture_method
async def list_pending_closures(
    admin_user: Annotated[dict, Depends(require_admin_role(["viewer", "operator", "superadmin"]))],
) -> PendingClosuresResponse:
    """
    List companies with pending closure.

    Returns all companies with status=pending_closure, sorted by
    days until deletion (ascending).

    Requires: viewer, operator, or superadmin role
    """
    try:
        table_name = os.getenv("PORTAL_TABLE_NAME", "lassare-portal-dev")
        table = dynamodb.Table(table_name)

        # Scan for companies with pending_closure status
        response = table.scan(
            FilterExpression="begins_with(PK, :pk_prefix) AND SK = :sk AND #status = :status",
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={
                ":pk_prefix": "COMPANY#",
                ":sk": "METADATA",
                ":status": "pending_closure",
            },
        )

        closures = []
        now = datetime.now(UTC)

        for item in response.get("Items", []):
            # Calculate days until deletion
            effective_at_str = item.get("closureEffectiveAt")
            days_until_deletion = 0
            if effective_at_str:
                try:
                    effective_at = datetime.fromisoformat(effective_at_str.replace("Z", "+00:00"))
                    delta = effective_at - now
                    days_until_deletion = max(0, delta.days)
                except (ValueError, TypeError):
                    pass

            # Get requested by - check if admin-initiated or customer-initiated
            requested_by_email = "Unknown"
            is_admin_initiated = item.get("closureInitiatedByAdmin", False)
            requested_by_value = item.get("closureRequestedBy")

            if requested_by_value:
                if is_admin_initiated:
                    # Admin-initiated: closureRequestedBy is the admin email
                    requested_by_email = f"admin: {requested_by_value}"
                else:
                    # Customer-initiated: closureRequestedBy is a user_id, look up email
                    try:
                        user_response = table.query(
                            KeyConditionExpression="PK = :pk AND begins_with(SK, :sk_prefix)",
                            ExpressionAttributeValues={
                                ":pk": f"COMPANY#{item.get('company_id')}",
                                ":sk_prefix": "USER#",
                            },
                        )
                        for user_item in user_response.get("Items", []):
                            if user_item.get("user_id") == requested_by_value:
                                requested_by_email = user_item.get("email", "Unknown")
                                break
                    except Exception:
                        pass

            # Count users
            user_count = 0
            try:
                user_count_response = table.query(
                    KeyConditionExpression="PK = :pk AND begins_with(SK, :sk_prefix)",
                    ExpressionAttributeValues={
                        ":pk": f"COMPANY#{item.get('company_id')}",
                        ":sk_prefix": "USER#",
                    },
                    Select="COUNT",
                )
                user_count = user_count_response.get("Count", 0)
            except Exception:
                pass

            closures.append(PendingClosureSummary(
                companyId=item.get("company_id", ""),
                companyName=item.get("company_name", ""),
                closureRequestedAt=item.get("closureRequestedAt", ""),
                closureEffectiveAt=effective_at_str or "",
                daysUntilDeletion=days_until_deletion,
                requestedByEmail=requested_by_email,
                userCount=user_count,
            ))

        # Sort by days until deletion (ascending)
        closures.sort(key=lambda x: x.days_until_deletion)

        logger.info(
            f"Admin {admin_user['user_id']} listed pending closures",
            extra={
                "admin_user_id": admin_user["user_id"],
                "total_count": len(closures),
            },
        )

        return PendingClosuresResponse(
            closures=closures,
            totalCount=len(closures),
        )

    except Exception as e:
        logger.error(f"Failed to list pending closures: {e}", exc_info=True)
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to list pending closures",
        )


# ============================================================================
# GET /admin/companies/{id} - Company Details
# ============================================================================


@router.get("/companies/{company_id}", response_model=CompanyDetails)
@tracer.capture_method
async def get_company_details(
    company_id: str,
    admin_user: Annotated[dict, Depends(require_admin_role(["viewer", "operator", "superadmin"]))],
) -> CompanyDetails:
    """
    Get detailed company information.

    Requires: Admin authentication with viewer+ role.

    Args:
        company_id: Company unique identifier

    Returns:
        Comprehensive company details with usage, resources, health metrics
    """
    logger.info(
        f"Admin {admin_user['user_id']} viewing company {company_id}",
        extra={"admin_user_id": admin_user["user_id"], "company_id": company_id},
    )

    try:
        details = await admin_service.get_company_details(company_id)

        if not details:
            raise HTTPException(  # noqa: B904
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Company {company_id} not found",
            )

        return details

    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Failed to get company details: {e}",
            extra={"admin_user_id": admin_user["user_id"], "company_id": company_id},
            exc_info=True,
        )
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve company details",
        )


# ============================================================================
# GET /admin/companies/{id}/projects - List Company Projects
# ============================================================================


@router.get("/companies/{company_id}/projects")
@tracer.capture_method
async def list_company_projects(
    company_id: str,
    admin_user: Annotated[dict, Depends(require_admin_role(["viewer", "operator", "superadmin"]))],
) -> dict:
    """
    List all projects for a company.

    Requires: Admin authentication with viewer+ role.

    Args:
        company_id: Company unique identifier

    Returns:
        List of projects with project_id, project_name, environment_id
    """
    logger.info(
        f"Admin {admin_user['user_id']} listing projects for company {company_id}",
        extra={"admin_user_id": admin_user["user_id"], "company_id": company_id},
    )

    try:
        projects = admin_service.project_repo.list_by_company(company_id)

        return {
            "projects": [
                {
                    "project_id": p.project_id,
                    "project_name": p.project_name,
                    "environment_id": p.environment_id,
                }
                for p in projects
            ]
        }

    except Exception as e:
        logger.error(
            f"Failed to list company projects: {e}",
            extra={"admin_user_id": admin_user["user_id"], "company_id": company_id},
            exc_info=True,
        )
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve company projects",
        )


# ============================================================================
# POST /admin/companies/{id}/suspend - Suspend Company
# ============================================================================


@router.post("/companies/{company_id}/suspend", response_model=SuspendResponse)
@tracer.capture_method
async def suspend_company(
    company_id: str,
    suspend_request: SuspendRequest,
    request: Request,
    admin_user: Annotated[dict, Depends(require_admin_role(["operator", "superadmin"]))],
) -> SuspendResponse:
    """
    Suspend company account.

    Requires: Admin authentication with operator+ role.

    Effects:
    - Blocks all API requests from company
    - Prevents user sign-ins
    - Stops webhook deliveries
    - Sends notification email to company owner

    Args:
        company_id: Company to suspend
        request: Suspension reason and notification preference

    Returns:
        Suspension confirmation with timestamp
    """
    logger.warning(
        f"Admin {admin_user['user_id']} suspending company {company_id}",
        extra={
            "admin_user_id": admin_user["user_id"],
            "company_id": company_id,
            "reason": suspend_request.reason,
        },
    )

    try:
        # Get company name for audit log (snapshot at time of action)
        company_details = await admin_service.get_company_details(company_id)
        company_name = company_details.company_name if company_details else "Unknown"

        # Extract real client IP from request headers (AWS API Gateway)
        client_ip = get_client_ip(request)

        result = await admin_service.suspend_company(
            company_id=company_id,
            reason=suspend_request.reason,
            notify_customer=suspend_request.notify_customer,
            admin_user_id=admin_user["user_id"],
        )

        # Log admin action with company name snapshot and client IP
        await admin_service.log_admin_action(
            admin_user_id=admin_user["user_id"],
            action_type="company_suspend",
            target_type="company",
            target_id=company_id,
            metadata={
                "reason": suspend_request.reason,
                "notification_sent": result["notification_sent"],
                "company_name": company_name,
            },
            ip_address=client_ip,
            admin_email=admin_user.get("email"),
        )

        return SuspendResponse(**result)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Failed to suspend company: {e}",
            extra={"admin_user_id": admin_user["user_id"], "company_id": company_id},
            exc_info=True,
        )
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to suspend company",
        )


# ============================================================================
# POST /admin/companies/{id}/unsuspend - Unsuspend Company
# ============================================================================


@router.post("/companies/{company_id}/unsuspend", response_model=UnsuspendResponse)
@tracer.capture_method
async def unsuspend_company(
    company_id: str,
    unsuspend_request: UnsuspendRequest,
    request: Request,
    admin_user: Annotated[dict, Depends(require_admin_role(["operator", "superadmin"]))],
) -> UnsuspendResponse:
    """
    Unsuspend company account.

    Requires: Admin authentication with operator+ role.

    Effects:
    - Restores API access
    - Re-enables user sign-ins
    - Resumes webhook deliveries
    - Sends notification email to company owner

    Args:
        company_id: Company to unsuspend
        request: Notification preference

    Returns:
        Unsuspension confirmation with timestamp
    """
    logger.info(
        f"Admin {admin_user['user_id']} unsuspending company {company_id}",
        extra={"admin_user_id": admin_user["user_id"], "company_id": company_id},
    )

    try:
        # Get company name for audit log (snapshot at time of action)
        company_details = await admin_service.get_company_details(company_id)
        company_name = company_details.company_name if company_details else "Unknown"

        # Extract real client IP from request headers (AWS API Gateway)
        client_ip = get_client_ip(request)

        result = await admin_service.unsuspend_company(
            company_id=company_id,
            notify_customer=unsuspend_request.notify_customer,
            admin_user_id=admin_user["user_id"],
        )

        # Log admin action with company name snapshot and client IP
        await admin_service.log_admin_action(
            admin_user_id=admin_user["user_id"],
            action_type="company_unsuspend",
            target_type="company",
            target_id=company_id,
            metadata={
                "notification_sent": result["notification_sent"],
                "company_name": company_name,
            },
            ip_address=client_ip,
            admin_email=admin_user.get("email"),
        )

        return UnsuspendResponse(**result)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Failed to unsuspend company: {e}",
            extra={"admin_user_id": admin_user["user_id"], "company_id": company_id},
            exc_info=True,
        )
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to unsuspend company",
        )


# ============================================================================
# Admin Circuit Breaker Reset (for company webhooks)
# ============================================================================


class AdminCircuitBreakerResetRequest(BaseModel):
    """Request body for admin circuit breaker reset."""

    reason: str = Field(..., min_length=5, max_length=500, description="Reason for resetting circuit breaker")


class AdminCircuitBreakerResetResponse(BaseModel):
    """Response for admin circuit breaker reset."""

    webhook_id: str
    company_id: str
    reset_at: str
    reset_by: str
    reason: str
    previous_failure_count: int


@router.post(
    "/companies/{company_id}/webhooks/{webhook_id}/reset-circuit-breaker",
    response_model=AdminCircuitBreakerResetResponse,
)
@tracer.capture_method
async def admin_reset_circuit_breaker(
    company_id: str,
    webhook_id: str,
    request_body: AdminCircuitBreakerResetRequest,
    request: Request,
    admin_user: Annotated[dict, Depends(require_admin_role(["operator", "superadmin"]))],
) -> AdminCircuitBreakerResetResponse:
    """
    Reset circuit breaker for a company's webhook (admin operation).

    Requires: Admin authentication with operator+ role.

    This allows Lassare admins to reset circuit breakers for customers
    without needing to access their account directly.

    Args:
        company_id: Company ID
        webhook_id: Webhook ID
        request_body: Reason for reset

    Returns:
        Reset confirmation with details
    """
    from portal.backend.src.repositories.webhook_repository import WebhookRepository

    logger.info(
        f"Admin resetting circuit breaker for webhook {webhook_id}",
        extra={
            "admin_user_id": admin_user["user_id"],
            "company_id": company_id,
            "webhook_id": webhook_id,
            "reason": request_body.reason,
        },
    )

    try:
        webhook_repo = WebhookRepository()

        # Get company name for audit log
        company_details = await admin_service.get_company_details(company_id)
        company_name = company_details.company_name if company_details else "Unknown"

        # Get current webhook state to record previous failure count
        webhook = webhook_repo.get_by_webhook_id_only(company_id, webhook_id)
        if not webhook:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Webhook {webhook_id} not found in company {company_id}",
            )

        previous_failure_count = webhook.failure_count or 0
        webhook_name = webhook.display_name or webhook_id

        # Reset circuit breaker
        updated_webhook = webhook_repo.reset_circuit_breaker_by_webhook_id(
            company_id=company_id,
            webhook_id=webhook_id,
        )

        if not updated_webhook:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to reset circuit breaker",
            )

        reset_at = datetime.now(UTC).isoformat()
        client_ip = get_client_ip(request)

        # Log admin action
        await admin_service.log_admin_action(
            admin_user_id=admin_user["user_id"],
            action_type="circuit_breaker_reset",
            target_type="webhook",
            target_id=webhook_id,
            metadata={
                "company_id": company_id,
                "company_name": company_name,
                "webhook_name": webhook_name,
                "reason": request_body.reason,
                "previous_failure_count": previous_failure_count,
            },
            ip_address=client_ip,
            admin_email=admin_user.get("email"),
        )

        logger.info(
            f"Admin reset circuit breaker for webhook {webhook_id}",
            extra={
                "admin_user_id": admin_user["user_id"],
                "company_id": company_id,
                "webhook_id": webhook_id,
                "previous_failure_count": previous_failure_count,
            },
        )

        return AdminCircuitBreakerResetResponse(
            webhook_id=webhook_id,
            company_id=company_id,
            reset_at=reset_at,
            reset_by=admin_user.get("email", admin_user["user_id"]),
            reason=request_body.reason,
            previous_failure_count=previous_failure_count,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Failed to reset circuit breaker: {e}",
            extra={
                "admin_user_id": admin_user["user_id"],
                "company_id": company_id,
                "webhook_id": webhook_id,
            },
            exc_info=True,
        )
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to reset circuit breaker",
        )


# ============================================================================
# GET /admin/companies/{id}/activity-logs - Company Activity Logs
# ============================================================================


@router.get("/companies/{company_id}/activity-logs", response_model=ActivityLogResponse)
@tracer.capture_method
async def get_company_activity_logs(
    company_id: str,
    admin_user: Annotated[dict, Depends(require_admin_role(["viewer", "operator", "superadmin"]))],
    start_date: str | None = Query(None, description="Start date (ISO 8601)"),
    end_date: str | None = Query(None, description="End date (ISO 8601)"),
    event_type: str | None = Query(None, description="Filter by event type"),
    project_id: str | None = Query(None, description="Filter by project ID"),
    limit: int = Query(100, ge=1, le=500, description="Page size"),
    cursor: str | None = Query(None, description="Pagination cursor from previous response"),
) -> ActivityLogResponse:
    """
    Get detailed company activity logs.

    Requires: Admin authentication with viewer+ role.

    Returns chronological log of all company activity:
    - User actions (sign in, create resource, etc.)
    - System events (webhook delivery, request expiration, etc.)
    - API usage
    - Configuration changes

    Args:
        company_id: Company to query
        start_date: Start date for logs (defaults to 30 days ago)
        end_date: End date for logs (defaults to now)
        event_type: Filter by event type
        limit: Max entries to return

    Returns:
        Chronological activity log entries
    """
    logger.info(
        f"Admin {admin_user['user_id']} viewing activity logs for company {company_id}",
        extra={
            "admin_user_id": admin_user["user_id"],
            "company_id": company_id,
            "start_date": start_date,
            "end_date": end_date,
            "event_type": event_type,
            "project_id": project_id,
        },
    )

    try:
        # Default date range: last 30 days
        if not end_date:
            end_date = datetime.now(UTC).isoformat()
        if not start_date:
            start_date = (datetime.now(UTC) - timedelta(days=30)).isoformat()

        entries, next_token = await admin_service.get_company_activity_logs(
            company_id=company_id,
            start_date=start_date,
            end_date=end_date,
            event_type=event_type,
            project_id=project_id,
            limit=limit,
            cursor=cursor,
        )

        return ActivityLogResponse(
            company_id=company_id,
            entries=entries,
            total_count=len(entries),
            start_date=start_date,
            end_date=end_date,
            next_token=next_token,
        )

    except Exception as e:
        logger.error(
            f"Failed to get activity logs: {e}",
            extra={"admin_user_id": admin_user["user_id"], "company_id": company_id},
            exc_info=True,
        )
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve activity logs",
        )


# ============================================================================
# GET /admin/audit-log - Admin Audit Log
# ============================================================================


@router.get("/audit-log", response_model=AuditLogResponse)
@tracer.capture_method
async def get_audit_log(
    admin_user: Annotated[dict, Depends(require_admin_role(["viewer", "operator", "superadmin"]))],
    start_date: str | None = Query(None, description="Start date (ISO 8601)"),
    end_date: str | None = Query(None, description="End date (ISO 8601)"),
    admin_user_id: str | None = Query(None, description="Filter by admin user"),
    action_type: str | None = Query(None, description="Filter by action type"),
    company_id: str | None = Query(None, description="Filter by company"),
    limit: int = Query(100, ge=1, le=500, description="Page size"),
) -> AuditLogResponse:
    """
    Get admin audit log.

    Requires: Admin authentication with viewer+ role.

    Returns chronological log of ALL admin actions:
    - Company suspensions/unsuspensions
    - Circuit breaker resets
    - DLQ operations

    Each entry includes:
    - Admin who performed action
    - Timestamp and IP address
    - Target resource
    - Before/after values (for updates)
    - Reason (for sensitive operations)

    Args:
        start_date: Start date (defaults to 30 days ago)
        end_date: End date (defaults to now)
        admin_user_id: Filter by admin
        action_type: Filter by action
        company_id: Filter by company
        limit: Max entries

    Returns:
        Chronological audit log entries
    """
    logger.info(
        f"Admin {admin_user['user_id']} viewing audit log",
        extra={
            "admin_user_id": admin_user["user_id"],
            "filters": {
                "start_date": start_date,
                "end_date": end_date,
                "admin_user_id": admin_user_id,
                "action_type": action_type,
                "company_id": company_id,
            },
        },
    )

    try:
        # Default date range: last 30 days
        if not end_date:
            end_date = datetime.now(UTC).isoformat()
        if not start_date:
            start_date = (datetime.now(UTC) - timedelta(days=30)).isoformat()

        entries = await admin_service.get_audit_log(
            start_date=start_date,
            end_date=end_date,
            admin_user_id=admin_user_id,
            action_type=action_type,
            company_id=company_id,
            limit=limit,
        )

        return AuditLogResponse(
            entries=entries,
            total_count=len(entries),
            start_date=start_date,
            end_date=end_date,
        )

    except Exception as e:
        logger.error(
            f"Failed to get audit log: {e}",
            extra={"admin_user_id": admin_user["user_id"]},
            exc_info=True,
        )
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve audit log",
        )


# ============================================================================
# PUT /admin/companies/{id}/log-verbosity - Set Log Verbosity (Ops Only)
# ============================================================================


class LogVerbosityRequest(BaseModel):
    """Request to set company log verbosity (Lassare ops only)."""

    log_verbosity: str = Field(
        ...,
        description="Log verbosity level: 'minimal' (errors only), 'standard' (default), 'verbose' (full debug)",
    )
    reason: str = Field(..., min_length=5, max_length=500, description="Reason for changing verbosity")


class LogVerbosityResponse(BaseModel):
    """Response from log verbosity update."""

    company_id: str
    log_verbosity: str
    updated_at: str
    previous_verbosity: str | None


@router.put("/companies/{company_id}/log-verbosity", response_model=LogVerbosityResponse)
@tracer.capture_method
async def set_log_verbosity(
    company_id: str,
    request: LogVerbosityRequest,
    admin_user: Annotated[dict, Depends(require_admin_role(["operator", "superadmin"]))],
) -> LogVerbosityResponse:
    """
    Set company log verbosity level.

    Lassare ops setting to control Gateway logging verbosity per company.
    NOT customer-facing - only accessible via Admin backend.

    Verbosity levels:
    - "minimal": Only errors (for production companies that want minimal logging)
    - "standard": Errors + summary (default, balanced logging)
    - "verbose": Full debug details (for troubleshooting)

    Requires: Admin authentication with operator+ role.

    Args:
        company_id: Company to update
        request: New verbosity level and reason

    Returns:
        Updated verbosity with previous value
    """
    # Validate verbosity value
    valid_verbosity = {"minimal", "standard", "verbose"}
    if request.log_verbosity.lower() not in valid_verbosity:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid log_verbosity. Must be one of: {', '.join(valid_verbosity)}",
        )

    logger.info(
        f"Admin {admin_user['user_id']} setting log verbosity for company {company_id}",
        extra={
            "admin_user_id": admin_user["user_id"],
            "company_id": company_id,
            "new_verbosity": request.log_verbosity,
            "reason": request.reason,
        },
    )

    try:
        # Get current settings from Gateway table
        from src.repositories.settings_repo import CompanySettingsRepository

        settings_repo = CompanySettingsRepository()

        # Get current verbosity (may not exist yet)
        previous_verbosity = None
        try:
            current_settings = settings_repo.get(company_id)
            previous_verbosity = current_settings.log_verbosity
        except Exception:
            # Settings may not exist yet - that's OK
            pass

        # Update log_verbosity in Gateway's CompanySettings
        updated_at = datetime.now(UTC).isoformat()
        updated_settings = settings_repo.update(
            company_id=company_id,
            updates={"log_verbosity": request.log_verbosity.lower()},
        )

        # Log admin action
        await admin_service.log_admin_action(
            admin_user_id=admin_user["user_id"],
            action_type="log_verbosity_change",
            target_type="company",
            target_id=company_id,
            metadata={
                "reason": request.reason,
                "previous_verbosity": previous_verbosity or "standard",
                "new_verbosity": request.log_verbosity.lower(),
            },
            admin_email=admin_user.get("email"),
        )

        return LogVerbosityResponse(
            company_id=company_id,
            log_verbosity=updated_settings.log_verbosity or request.log_verbosity.lower(),
            updated_at=updated_at,
            previous_verbosity=previous_verbosity,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            f"Failed to set log verbosity: {e}",
            extra={"admin_user_id": admin_user["user_id"], "company_id": company_id},
            exc_info=True,
        )
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to set log verbosity",
        )


@router.get("/companies/{company_id}/log-verbosity")
@tracer.capture_method
async def get_log_verbosity(
    company_id: str,
    admin_user: Annotated[dict, Depends(require_admin_role(["viewer", "operator", "superadmin"]))],
) -> dict:
    """
    Get company log verbosity level.

    Requires: Admin authentication with viewer+ role.

    Args:
        company_id: Company to query

    Returns:
        Current verbosity level
    """
    try:
        from src.repositories.settings_repo import CompanySettingsRepository

        settings_repo = CompanySettingsRepository()

        try:
            settings = settings_repo.get(company_id)
            verbosity = settings.log_verbosity or "standard"
        except Exception:
            # Settings may not exist - return default
            verbosity = "standard"

        return {
            "company_id": company_id,
            "log_verbosity": verbosity,
        }

    except Exception as e:
        logger.error(
            f"Failed to get log verbosity: {e}",
            extra={"admin_user_id": admin_user["user_id"], "company_id": company_id},
            exc_info=True,
        )
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to get log verbosity",
        )


# ============================================================================
# Account Closure Management
# Note: list_pending_closures moved to before /companies/{company_id} route
# ============================================================================


@router.post("/companies/{company_id}/cancel-closure", response_model=AdminCancelClosureResponse)
@tracer.capture_method
async def admin_cancel_closure(
    company_id: str,
    request_body: AdminCancelClosureRequest,
    request: Request,
    admin_user: Annotated[dict, Depends(require_admin_role(["operator", "superadmin"]))],
) -> AdminCancelClosureResponse:
    """
    Cancel pending closure by admin.

    Reverts company status to active and sends notification email
    to company admins explaining that Lassare support cancelled the closure.

    Requires: operator or superadmin role
    """
    logger.info(
        f"Admin {admin_user['user_id']} cancelling closure for company {company_id}",
        extra={
            "admin_user_id": admin_user["user_id"],
            "company_id": company_id,
            "reason": request_body.reason,
        },
    )

    try:
        table_name = os.getenv("PORTAL_TABLE_NAME", "lassare-portal-dev")
        table = dynamodb.Table(table_name)

        # Get company
        response = table.get_item(
            Key={"PK": f"COMPANY#{company_id}", "SK": "METADATA"},
        )
        item = response.get("Item")
        if not item:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Company {company_id} not found",
            )

        if item.get("status") != "pending_closure":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Company is not pending closure",
            )

        company_name = item.get("company_name", "Unknown")
        now = datetime.now(UTC).isoformat()

        # Update company status to active
        table.update_item(
            Key={"PK": f"COMPANY#{company_id}", "SK": "METADATA"},
            UpdateExpression="""
                SET #status = :active, updatedAt = :now
                REMOVE closureRequestedAt, closureRequestedBy, closureEffectiveAt, closureReason
            """,
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={
                ":active": "active",
                ":now": now,
            },
        )

        # Log admin action
        client_ip = get_client_ip(request)
        await admin_service.log_admin_action(
            admin_user_id=admin_user["user_id"],
            action_type="closure_cancelled_by_admin",
            target_type="company",
            target_id=company_id,
            metadata={
                "company_name": company_name,
                "reason": request_body.reason,
            },
            ip_address=client_ip,
            admin_email=admin_user.get("email"),
        )

        # Send notification email to company admins
        try:
            from portal.backend.src.repositories.user_repo import UserRepository
            from portal.backend.src.services.notification_service import NotificationService

            user_repo = UserRepository()
            users = user_repo.list_by_company(company_id)
            admin_emails = [u.email for u in users if u.role in ("admin", "owner") and u.email]

            for email in admin_emails:
                NotificationService.send_closure_cancelled_by_admin_email(
                    recipient_email=email,
                    company_name=company_name,
                    reason=request_body.reason,
                )
            logger.info(
                f"Sent closure cancelled by admin emails to {len(admin_emails)} admin(s)",
                extra={"company_id": company_id, "admin_count": len(admin_emails)},
            )
        except Exception as e:
            logger.warning(f"Failed to send closure cancelled by admin emails: {e}")

        return AdminCancelClosureResponse(
            message="Closure cancelled by admin",
            companyId=company_id,
            companyName=company_name,
            status="active",
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to cancel closure: {e}", exc_info=True)
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to cancel closure",
        )


@router.post("/companies/{company_id}/extend-closure", response_model=AdminExtendClosureResponse)
@tracer.capture_method
async def admin_extend_closure(
    company_id: str,
    request_body: AdminExtendClosureRequest,
    request: Request,
    admin_user: Annotated[dict, Depends(require_admin_role(["operator", "superadmin"]))],
) -> AdminExtendClosureResponse:
    """
    Extend closure grace period.

    Extends the deletion date for a pending closure. New date must be
    within 90 days of the original closure request date.

    Requires: operator or superadmin role
    """
    logger.info(
        f"Admin {admin_user['user_id']} extending closure for company {company_id}",
        extra={
            "admin_user_id": admin_user["user_id"],
            "company_id": company_id,
            "new_effective_date": request_body.new_effective_date,
            "reason": request_body.reason,
        },
    )

    try:
        table_name = os.getenv("PORTAL_TABLE_NAME", "lassare-portal-dev")
        table = dynamodb.Table(table_name)

        # Get company
        response = table.get_item(
            Key={"PK": f"COMPANY#{company_id}", "SK": "METADATA"},
        )
        item = response.get("Item")
        if not item:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Company {company_id} not found",
            )

        if item.get("status") != "pending_closure":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Company is not pending closure",
            )

        # Validate new effective date
        try:
            new_effective_at = datetime.fromisoformat(
                request_body.new_effective_date.replace("Z", "+00:00")
            )
        except ValueError:
            raise HTTPException(  # noqa: B904
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid date format. Use ISO 8601 format.",
            )

        # Check max 90 days from original request
        closure_requested_at_str = item.get("closureRequestedAt")
        if closure_requested_at_str:
            closure_requested_at = datetime.fromisoformat(
                closure_requested_at_str.replace("Z", "+00:00")
            )
            max_effective_at = closure_requested_at + timedelta(days=90)
            if new_effective_at > max_effective_at:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"New date cannot exceed 90 days from original request ({max_effective_at.date()})",
                )

        company_name = item.get("company_name", "Unknown")
        previous_effective_at = item.get("closureEffectiveAt", "")
        now = datetime.now(UTC)

        # Calculate days until deletion
        days_until_deletion = max(0, (new_effective_at - now).days)

        # Update closure effective date
        table.update_item(
            Key={"PK": f"COMPANY#{company_id}", "SK": "METADATA"},
            UpdateExpression="SET closureEffectiveAt = :newDate, updatedAt = :now",
            ExpressionAttributeValues={
                ":newDate": new_effective_at.isoformat(),
                ":now": now.isoformat(),
            },
        )

        # Log admin action
        client_ip = get_client_ip(request)
        await admin_service.log_admin_action(
            admin_user_id=admin_user["user_id"],
            action_type="closure_extended_by_admin",
            target_type="company",
            target_id=company_id,
            metadata={
                "company_name": company_name,
                "previous_effective_at": previous_effective_at,
                "new_effective_at": new_effective_at.isoformat(),
                "reason": request_body.reason,
            },
            ip_address=client_ip,
            admin_email=admin_user.get("email"),
        )

        # TODO: Send notification email to company admins

        return AdminExtendClosureResponse(
            message="Grace period extended",
            companyId=company_id,
            companyName=company_name,
            previousEffectiveAt=previous_effective_at,
            newEffectiveAt=new_effective_at.isoformat(),
            daysUntilDeletion=days_until_deletion,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to extend closure: {e}", exc_info=True)
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to extend closure",
        )


@router.post("/companies/{company_id}/expedite-deletion", response_model=AdminExpediteDeleteResponse)
@tracer.capture_method
async def admin_expedite_deletion(
    company_id: str,
    request_body: AdminExpediteDeleteRequest,
    request: Request,
    admin_user: Annotated[dict, Depends(require_admin_role(["superadmin"]))],
) -> AdminExpediteDeleteResponse:
    """
    Expedite deletion for GDPR erasure request.

    Immediately executes deletion cascade without waiting for grace period.
    Requires superadmin role and GDPR acknowledgment.

    Requires: superadmin role only
    """
    if not request_body.gdpr_acknowledgment:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="GDPR acknowledgment required for expedited deletion",
        )

    logger.warning(
        f"Admin {admin_user['user_id']} expediting deletion for company {company_id}",
        extra={
            "admin_user_id": admin_user["user_id"],
            "company_id": company_id,
            "reason": request_body.reason,
        },
    )

    try:
        table_name = os.getenv("PORTAL_TABLE_NAME", "lassare-portal-dev")
        table = dynamodb.Table(table_name)

        # Get company
        response = table.get_item(
            Key={"PK": f"COMPANY#{company_id}", "SK": "METADATA"},
        )
        item = response.get("Item")
        if not item:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Company {company_id} not found",
            )

        company_name = item.get("company_name", "Unknown")
        now = datetime.now(UTC)

        # Log admin action BEFORE deletion
        client_ip = get_client_ip(request)
        await admin_service.log_admin_action(
            admin_user_id=admin_user["user_id"],
            action_type="deletion_expedited_by_admin",
            target_type="company",
            target_id=company_id,
            metadata={
                "company_name": company_name,
                "reason": request_body.reason,
                "gdpr_erasure": True,
            },
            ip_address=client_ip,
            admin_email=admin_user.get("email"),
        )

        # Execute deletion cascade using ClosureService
        from portal.backend.src.services.closure_service import ClosureService

        closure_service = ClosureService()
        closure_service._execute_deletion_cascade(company_id=company_id)

        return AdminExpediteDeleteResponse(
            message="Company permanently deleted (GDPR erasure)",
            companyId=company_id,
            deletedAt=now.isoformat(),
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to expedite deletion: {e}", exc_info=True)
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to expedite deletion",
        )


@router.post("/companies/{company_id}/initiate-closure", response_model=AdminInitiateClosureResponse)
@tracer.capture_method
async def admin_initiate_closure(
    company_id: str,
    request_body: AdminInitiateClosureRequest,
    request: Request,
    admin_user: Annotated[dict, Depends(require_admin_role(["operator", "superadmin"]))],
) -> AdminInitiateClosureResponse:
    """
    Initiate account closure by admin.

    Sets company to pending_closure status with configurable grace period.
    Use this for customer requests via support, ToS violations, or test cleanup.

    Requires: operator or superadmin role
    """
    logger.info(
        f"Admin {admin_user['user_id']} initiating closure for company {company_id}",
        extra={
            "admin_user_id": admin_user["user_id"],
            "company_id": company_id,
            "reason": request_body.reason,
            "grace_period_days": request_body.grace_period_days,
        },
    )

    try:
        table_name = os.getenv("PORTAL_TABLE_NAME", "lassare-portal-dev")
        table = dynamodb.Table(table_name)

        # Get company
        response = table.get_item(
            Key={"PK": f"COMPANY#{company_id}", "SK": "METADATA"},
        )
        item = response.get("Item")
        if not item:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Company {company_id} not found",
            )

        current_status = item.get("status", "active")
        if current_status == "pending_closure":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Company already has pending closure",
            )

        company_name = item.get("company_name", "Unknown")
        now = datetime.now(UTC)
        effective_at = now + timedelta(days=request_body.grace_period_days)

        # Update company to pending_closure
        table.update_item(
            Key={"PK": f"COMPANY#{company_id}", "SK": "METADATA"},
            UpdateExpression="""
                SET #status = :pending_closure,
                    closureRequestedAt = :now,
                    closureRequestedBy = :admin_email,
                    closureEffectiveAt = :effective_at,
                    closureReason = :reason,
                    closureInitiatedByAdmin = :is_admin,
                    updatedAt = :now
            """,
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={
                ":pending_closure": "pending_closure",
                ":now": now.isoformat(),
                ":admin_email": admin_user.get("email", admin_user["user_id"]),
                ":effective_at": effective_at.isoformat(),
                ":reason": request_body.reason,
                ":is_admin": True,
            },
        )

        # Log admin action
        client_ip = get_client_ip(request)
        await admin_service.log_admin_action(
            admin_user_id=admin_user["user_id"],
            action_type="closure_initiated_by_admin",
            target_type="company",
            target_id=company_id,
            metadata={
                "company_name": company_name,
                "reason": request_body.reason,
                "grace_period_days": request_body.grace_period_days,
                "effective_at": effective_at.isoformat(),
            },
            ip_address=client_ip,
            admin_email=admin_user.get("email"),
        )

        logger.info(
            f"Admin initiated closure for company {company_id}",
            extra={
                "company_id": company_id,
                "company_name": company_name,
                "effective_at": effective_at.isoformat(),
            },
        )

        return AdminInitiateClosureResponse(
            company_id=company_id,
            company_name=company_name,
            closure_effective_at=effective_at.isoformat(),
            days_until_deletion=request_body.grace_period_days,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to initiate closure: {e}", exc_info=True)
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to initiate closure",
        )


# ============================================================================
# PUT /admin/companies/{id}/notes - Admin Notes
# ============================================================================


@router.put("/companies/{company_id}/notes", response_model=AdminNotesResponse)
@tracer.capture_method
async def update_admin_notes(
    company_id: str,
    request_body: AdminNotesRequest,
    request: Request,
    admin_user: Annotated[dict, Depends(require_admin_role(["operator", "superadmin"]))],
) -> AdminNotesResponse:
    """
    Update admin notes for a company.

    Internal notes visible only to admins for tracking special
    arrangements, support history, etc.

    Requires: operator+ role
    """
    logger.info(
        f"Admin {admin_user['user_id']} updating notes for company {company_id}",
        extra={
            "admin_user_id": admin_user["user_id"],
            "company_id": company_id,
        },
    )

    try:
        table_name = os.getenv("PORTAL_TABLE_NAME", "lassare-portal-dev")
        table = dynamodb.Table(table_name)

        # Get current company
        response = table.get_item(
            Key={"PK": f"COMPANY#{company_id}", "SK": "METADATA"},
        )
        item = response.get("Item")
        if not item:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Company {company_id} not found",
            )

        company_name = item.get("company_name", "Unknown")
        previous_notes = item.get("adminNotes")
        now = datetime.now(UTC)

        # Normalize empty string to None
        new_notes = request_body.notes if request_body.notes else None

        # Update company with admin notes
        if new_notes:
            table.update_item(
                Key={"PK": f"COMPANY#{company_id}", "SK": "METADATA"},
                UpdateExpression="SET adminNotes = :notes, updated_at = :updated_at",
                ExpressionAttributeValues={
                    ":notes": new_notes,
                    ":updated_at": now.isoformat(),
                },
            )
        else:
            # Remove the field if notes are empty
            table.update_item(
                Key={"PK": f"COMPANY#{company_id}", "SK": "METADATA"},
                UpdateExpression="REMOVE adminNotes SET updated_at = :updated_at",
                ExpressionAttributeValues={
                    ":updated_at": now.isoformat(),
                },
            )

        # Log admin action
        client_ip = get_client_ip(request)
        await admin_service.log_admin_action(
            admin_user_id=admin_user["user_id"],
            action_type="admin_notes_updated",
            target_type="company",
            target_id=company_id,
            metadata={
                "company_name": company_name,
                "notes_length": len(new_notes) if new_notes else 0,
            },
            ip_address=client_ip,
            admin_email=admin_user.get("email"),
        )

        return AdminNotesResponse(
            companyId=company_id,
            adminNotes=new_notes,
            updatedAt=now.isoformat(),
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to update admin notes: {e}", exc_info=True)
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update admin notes",
        )


# ============================================================================
# User Management
# ============================================================================


@router.get("/companies/{company_id}/users", response_model=CompanyUsersResponse)
@tracer.capture_method
async def list_company_users(
    company_id: str,
    admin_user: Annotated[dict, Depends(require_admin_role(["viewer", "operator", "superadmin"]))],
) -> CompanyUsersResponse:
    """
    List all users in a company.

    Returns user details including role, status, and last login.

    Requires: viewer+ role
    """
    logger.info(
        f"Admin {admin_user['user_id']} listing users for company {company_id}",
        extra={
            "admin_user_id": admin_user["user_id"],
            "company_id": company_id,
        },
    )

    try:
        table_name = os.getenv("PORTAL_TABLE_NAME", "lassare-portal-dev")
        table = dynamodb.Table(table_name)

        # Verify company exists
        company_response = table.get_item(
            Key={"PK": f"COMPANY#{company_id}", "SK": "METADATA"},
        )
        if not company_response.get("Item"):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Company {company_id} not found",
            )

        owner_user_id = company_response["Item"].get("owner_user_id")

        # Query all users for this company
        response = table.query(
            KeyConditionExpression="PK = :pk AND begins_with(SK, :sk_prefix)",
            ExpressionAttributeValues={
                ":pk": f"COMPANY#{company_id}",
                ":sk_prefix": "USER#",
            },
        )

        users: list[CompanyUserSummary] = []
        for item in response.get("Items", []):
            user_id = item.get("user_id", item.get("SK", "").replace("USER#", ""))
            users.append(
                CompanyUserSummary(
                    userId=user_id,
                    email=item.get("email", ""),
                    displayName=item.get("display_name"),
                    role=item.get("role", "member"),
                    createdAt=item.get("created_at", ""),
                    lastLoginAt=item.get("last_login_at"),
                    status=item.get("status", "active"),
                    isOwner=(user_id == owner_user_id),
                )
            )

        # Also query pending invitations
        invite_response = table.query(
            KeyConditionExpression="PK = :pk AND begins_with(SK, :sk_prefix)",
            ExpressionAttributeValues={
                ":pk": f"COMPANY#{company_id}",
                ":sk_prefix": "INVITATION#",
            },
        )

        for item in invite_response.get("Items", []):
            # Only include pending invitations (not accepted/expired)
            if item.get("status") == "pending":
                users.append(
                    CompanyUserSummary(
                        userId=f"invite_{item.get('email', '')}",  # Use email as pseudo-ID
                        email=item.get("email", ""),
                        displayName=None,
                        role=item.get("role", "member"),
                        createdAt=item.get("created_at", ""),
                        lastLoginAt=None,
                        status="pending",
                        isOwner=False,
                    )
                )

        return CompanyUsersResponse(
            users=users,
            totalCount=len(users),
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to list company users: {e}", exc_info=True)
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to list company users",
        )


@router.post("/users/{user_id}/force-password-reset", response_model=ForcePasswordResetResponse)
@tracer.capture_method
async def force_password_reset(
    user_id: str,
    request: Request,
    admin_user: Annotated[dict, Depends(require_admin_role(["operator", "superadmin"]))],
) -> ForcePasswordResetResponse:
    """
    Force password reset for a user.

    Sends a password reset email to the user and invalidates
    their current sessions.

    Requires: operator+ role
    """
    logger.info(
        f"Admin {admin_user['user_id']} forcing password reset for user {user_id}",
        extra={
            "admin_user_id": admin_user["user_id"],
            "target_user_id": user_id,
        },
    )

    try:
        table_name = os.getenv("PORTAL_TABLE_NAME", "lassare-portal-dev")
        table = dynamodb.Table(table_name)

        # Find user by user_id across all companies
        response = table.scan(
            FilterExpression="user_id = :user_id AND begins_with(SK, :sk_prefix)",
            ExpressionAttributeValues={
                ":user_id": user_id,
                ":sk_prefix": "USER#",
            },
        )

        items = response.get("Items", [])
        if not items:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"User {user_id} not found",
            )

        user_item = items[0]
        email = user_item.get("email", "")

        # Use Cognito admin API to force password reset
        cognito_client = boto3.client("cognito-idp")
        user_pool_id = os.getenv("COGNITO_USER_POOL_ID", "")

        if not user_pool_id:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Cognito user pool not configured",
            )

        try:
            # Reset user password by setting FORCE_CHANGE_PASSWORD state
            cognito_client.admin_reset_user_password(
                UserPoolId=user_pool_id,
                Username=email,
            )
        except cognito_client.exceptions.UserNotFoundException:
            raise HTTPException(  # noqa: B904
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"User {email} not found in Cognito",
            )

        # Log admin action
        client_ip = get_client_ip(request)
        await admin_service.log_admin_action(
            admin_user_id=admin_user["user_id"],
            action_type="password_reset_forced",
            target_type="user",
            target_id=user_id,
            metadata={
                "email": email,
            },
            ip_address=client_ip,
            admin_email=admin_user.get("email"),
        )

        return ForcePasswordResetResponse(
            userId=user_id,
            email=email,
            message="Password reset email sent",
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to force password reset: {e}", exc_info=True)
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to force password reset",
        )


@router.put("/companies/{company_id}/transfer-ownership", response_model=TransferOwnershipResponse)
@tracer.capture_method
async def transfer_ownership(
    company_id: str,
    request_body: TransferOwnershipRequest,
    request: Request,
    admin_user: Annotated[dict, Depends(require_admin_role(["superadmin"]))],
) -> TransferOwnershipResponse:
    """
    Transfer company ownership to another user.

    Transfers owner role from current owner to specified user.
    Previous owner becomes admin.

    Requires: superadmin role (this is a high-impact operation)
    """
    logger.warning(
        f"Admin {admin_user['user_id']} transferring ownership of company {company_id}",
        extra={
            "admin_user_id": admin_user["user_id"],
            "company_id": company_id,
            "new_owner_user_id": request_body.new_owner_user_id,
        },
    )

    try:
        table_name = os.getenv("PORTAL_TABLE_NAME", "lassare-portal-dev")
        table = dynamodb.Table(table_name)

        # Get company
        company_response = table.get_item(
            Key={"PK": f"COMPANY#{company_id}", "SK": "METADATA"},
        )
        company = company_response.get("Item")
        if not company:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Company {company_id} not found",
            )

        previous_owner_id = company.get("owner_user_id")
        company_name = company.get("company_name", "Unknown")

        # Verify new owner is a member of the company
        new_owner_response = table.get_item(
            Key={"PK": f"COMPANY#{company_id}", "SK": f"USER#{request_body.new_owner_user_id}"},
        )
        new_owner = new_owner_response.get("Item")
        if not new_owner:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="New owner must be an existing member of the company",
            )

        new_owner_email = new_owner.get("email", "")

        # Get previous owner email
        previous_owner_response = table.get_item(
            Key={"PK": f"COMPANY#{company_id}", "SK": f"USER#{previous_owner_id}"},
        )
        previous_owner = previous_owner_response.get("Item", {})
        previous_owner_email = previous_owner.get("email", "")

        now = datetime.now(UTC)

        # Update company owner
        table.update_item(
            Key={"PK": f"COMPANY#{company_id}", "SK": "METADATA"},
            UpdateExpression="SET owner_user_id = :owner, owner_email = :email, updated_at = :updated_at",
            ExpressionAttributeValues={
                ":owner": request_body.new_owner_user_id,
                ":email": new_owner_email,
                ":updated_at": now.isoformat(),
            },
        )

        # Update new owner role to admin
        table.update_item(
            Key={"PK": f"COMPANY#{company_id}", "SK": f"USER#{request_body.new_owner_user_id}"},
            UpdateExpression="SET #role = :role, updated_at = :updated_at",
            ExpressionAttributeNames={"#role": "role"},
            ExpressionAttributeValues={
                ":role": "admin",
                ":updated_at": now.isoformat(),
            },
        )

        # Demote previous owner to admin (if they existed)
        if previous_owner_id:
            table.update_item(
                Key={"PK": f"COMPANY#{company_id}", "SK": f"USER#{previous_owner_id}"},
                UpdateExpression="SET #role = :role, updated_at = :updated_at",
                ExpressionAttributeNames={"#role": "role"},
                ExpressionAttributeValues={
                    ":role": "admin",
                    ":updated_at": now.isoformat(),
                },
            )

        # Log admin action
        client_ip = get_client_ip(request)
        await admin_service.log_admin_action(
            admin_user_id=admin_user["user_id"],
            action_type="ownership_transferred",
            target_type="company",
            target_id=company_id,
            metadata={
                "company_name": company_name,
                "previous_owner_id": previous_owner_id,
                "previous_owner_email": previous_owner_email,
                "new_owner_id": request_body.new_owner_user_id,
                "new_owner_email": new_owner_email,
                "reason": request_body.reason,
            },
            ip_address=client_ip,
            admin_email=admin_user.get("email"),
        )

        return TransferOwnershipResponse(
            companyId=company_id,
            previousOwnerId=previous_owner_id or "",
            previousOwnerEmail=previous_owner_email,
            newOwnerId=request_body.new_owner_user_id,
            newOwnerEmail=new_owner_email,
            transferredAt=now.isoformat(),
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to transfer ownership: {e}", exc_info=True)
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to transfer ownership",
        )


@router.put("/users/{user_id}/disable", response_model=DisableUserResponse)
@tracer.capture_method
async def disable_user(
    user_id: str,
    request_body: DisableUserRequest,
    request: Request,
    admin_user: Annotated[dict, Depends(require_admin_role(["operator", "superadmin"]))],
) -> DisableUserResponse:
    """
    Disable or enable a user account.

    When disabled:
    - User cannot log in
    - API keys are disabled
    - User is not removed from company

    Requires: operator+ role
    """
    action = "disabling" if request_body.disabled else "enabling"
    logger.info(
        f"Admin {admin_user['user_id']} {action} user {user_id}",
        extra={
            "admin_user_id": admin_user["user_id"],
            "target_user_id": user_id,
            "disabled": request_body.disabled,
        },
    )

    try:
        table_name = os.getenv("PORTAL_TABLE_NAME", "lassare-portal-dev")
        table = dynamodb.Table(table_name)

        # Find user by user_id across all companies
        response = table.scan(
            FilterExpression="user_id = :user_id AND begins_with(SK, :sk_prefix)",
            ExpressionAttributeValues={
                ":user_id": user_id,
                ":sk_prefix": "USER#",
            },
        )

        items = response.get("Items", [])
        if not items:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"User {user_id} not found",
            )

        user_item = items[0]
        email = user_item.get("email", "")
        company_id = user_item.get("PK", "").replace("COMPANY#", "")

        # Check if user is company owner
        company_response = table.get_item(
            Key={"PK": f"COMPANY#{company_id}", "SK": "METADATA"},
        )
        company = company_response.get("Item", {})
        if company.get("owner_user_id") == user_id and request_body.disabled:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot disable company owner. Transfer ownership first.",
            )

        now = datetime.now(UTC)
        new_status = "disabled" if request_body.disabled else "active"

        # Update user status in DynamoDB
        table.update_item(
            Key={"PK": f"COMPANY#{company_id}", "SK": f"USER#{user_id}"},
            UpdateExpression="SET #status = :status, updated_at = :updated_at",
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={
                ":status": new_status,
                ":updated_at": now.isoformat(),
            },
        )

        # Disable/enable user in Cognito
        cognito_client = boto3.client("cognito-idp")
        user_pool_id = os.getenv("COGNITO_USER_POOL_ID", "")

        if user_pool_id:
            try:
                if request_body.disabled:
                    cognito_client.admin_disable_user(
                        UserPoolId=user_pool_id,
                        Username=email,
                    )
                else:
                    cognito_client.admin_enable_user(
                        UserPoolId=user_pool_id,
                        Username=email,
                    )
            except Exception as cognito_error:
                logger.warning(f"Cognito user update failed: {cognito_error}")
                # Continue - DynamoDB status is the primary source of truth

        # Log admin action
        client_ip = get_client_ip(request)
        await admin_service.log_admin_action(
            admin_user_id=admin_user["user_id"],
            action_type="user_disabled" if request_body.disabled else "user_enabled",
            target_type="user",
            target_id=user_id,
            metadata={
                "email": email,
                "company_id": company_id,
                "reason": request_body.reason,
            },
            ip_address=client_ip,
            admin_email=admin_user.get("email"),
        )

        return DisableUserResponse(
            userId=user_id,
            email=email,
            status=new_status,
            updatedAt=now.isoformat(),
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to disable/enable user: {e}", exc_info=True)
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update user status",
        )
