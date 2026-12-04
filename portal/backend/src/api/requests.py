"""
Request History API Endpoints

Provides endpoints for viewing approval request history:
- GET /requests - List approval requests for current company
- GET /requests/{id} - Get request details
- GET /requests/export - Export requests to CSV

Queries real data from Gateway's DynamoDB table (lassare-main-{env}).

Authorization: Requires JWT auth
"""

import csv
import io
import logging
from datetime import UTC, datetime
from enum import Enum
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from portal.backend.src.api.dependencies import get_current_user
from portal.backend.src.repositories.gateway_audit_repo import GatewayAuditRepository
from portal.backend.src.repositories.gateway_request_repo import GatewayRequestRepository
from portal.backend.src.repositories.policy_repository import PolicyRepository
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/requests", tags=["Requests"])


# ============================================================================
# Enums and Models
# ============================================================================


class RequestStatus(str, Enum):
    """Status of an approval request."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"  # Gateway uses "expired" not "timed_out"
    # Added for Phase 51 Approver Types & Escalation
    CANCELLED = "cancelled"
    FAILED = "failed"
    # Feature 004: Ask tool questions answered via MCP
    ANSWERED = "answered"


class ApprovalRequest(BaseModel):
    """Single approval request."""

    id: str = Field(..., description="Unique request ID")
    project_id: str = Field(..., alias="projectId", description="Project ID")
    project_name: str = Field(..., alias="projectName", description="Project name")
    environment: str = Field(..., description="Environment (development/staging/production)")
    status: RequestStatus = Field(..., description="Request status")
    title: str = Field(..., description="Request title")
    description: str = Field(..., description="Request description")
    urgency: str = Field(default="standard", description="Urgency level")
    requested_at: str = Field(..., alias="requestedAt", description="Request timestamp")
    expires_at: str = Field(..., alias="expiresAt", description="Expiry timestamp")
    decided_at: str | None = Field(None, alias="decidedAt", description="Decision timestamp")
    decided_by: str | None = Field(None, alias="decidedBy", description="User who made the decision")
    decision_reason: str | None = Field(None, alias="decisionReason", description="Reason for decision")
    policy_id: str | None = Field(None, alias="policyId", description="Policy ID if applicable")
    policy_name: str | None = Field(None, alias="policyName", description="Policy display name")
    notification_channels: list[str] | None = Field(
        None, alias="notificationChannels", description="Channels notifications were sent to"
    )
    delivery_blocked: bool = Field(
        False, alias="deliveryBlocked", description="True if delivery failed and request needs admin retry"
    )

    model_config = {"populate_by_name": True}


class RequestListResponse(BaseModel):
    """Response for request list."""

    requests: list[ApprovalRequest] = Field(..., description="List of requests")
    limit: int = Field(..., description="Page size")
    next_token: str | None = Field(None, alias="nextToken", description="Token for next page")

    model_config = {"populate_by_name": True}


class ApproverDetail(BaseModel):
    """Approver with delivery status."""

    user_id: str = Field(..., alias="userId", description="User ID: email or slack_user:U12345")
    status: str = Field(..., description="Approver status: notified, approved, rejected")
    decision_made_at: str | None = Field(None, alias="decisionMadeAt", description="Decision timestamp")
    is_primary: bool = Field(False, alias="isPrimary", description="Primary channel flag")
    approver_id: str | None = Field(None, alias="approverId", description="Approver directory ID")
    delivery_status: str = Field(
        "pending", alias="deliveryStatus",
        description="Delivery status: pending, delivered, failed"
    )
    delivery_error: str | None = Field(None, alias="deliveryError", description="Error if failed")

    model_config = {"populate_by_name": True}


class RequestDetailResponse(BaseModel):
    """Detailed request information."""

    request: ApprovalRequest = Field(..., description="Request details")
    payload: dict[str, Any] = Field(default_factory=dict, description="Original request payload (context_payload)")
    decision_log: list[dict[str, Any]] = Field(
        default_factory=list, alias="decisionLog", description="Decision history from audit entries"
    )
    approvers: list[ApproverDetail] = Field(
        default_factory=list, description="Approvers with delivery status"
    )

    model_config = {"populate_by_name": True}


# Delivery history models
class DeliveryRecord(BaseModel):
    """Single delivery attempt record."""

    timestamp: str = Field(..., description="Delivery attempt timestamp")
    channel: str = Field(..., description="Delivery channel: email, slack, webhook")
    recipient: str = Field(..., description="Recipient: email address, channel ID, webhook ID")
    status: str = Field(..., description="Delivery status: sent, failed, pending")
    error_code: str | None = Field(None, alias="errorCode", description="Error code if failed")
    error_message: str | None = Field(None, alias="errorMessage", description="Error details if failed")
    status_code: int | None = Field(None, alias="statusCode", description="HTTP status code (webhooks)")
    latency_ms: float | None = Field(None, alias="latencyMs", description="Delivery latency in ms")
    attempt: int = Field(1, description="Attempt number (for retries)")
    message_id: str | None = Field(None, alias="messageId", description="External message ID")

    model_config = {"populate_by_name": True}


class DeliveryHistoryResponse(BaseModel):
    """Response for delivery history endpoint."""

    request_id: str = Field(..., alias="requestId", description="Request ID")
    deliveries: list[DeliveryRecord] = Field(..., description="Delivery attempt records")
    total: int = Field(..., description="Total delivery records")

    model_config = {"populate_by_name": True}


# ============================================================================
# Repository Dependencies
# ============================================================================


# Module-level singletons (reuse boto3 resources across requests)
_request_repo = GatewayRequestRepository()
_audit_repo = GatewayAuditRepository()
_policy_repo = PolicyRepository()


def get_request_repo() -> GatewayRequestRepository:
    """Get Gateway request repository instance."""
    return _request_repo


def get_audit_repo() -> GatewayAuditRepository:
    """Get Gateway audit repository instance."""
    return _audit_repo


def get_policy_repo() -> PolicyRepository:
    """Get Portal policy repository instance."""
    return _policy_repo


# ============================================================================
# GET /requests - List Requests
# ============================================================================


@router.get("", response_model=RequestListResponse)
async def list_requests(
    current_user: dict = Depends(get_current_user),
    status_filter: RequestStatus | None = Query(None, alias="status", description="Filter by status"),
    project_id: str | None = Query(None, alias="projectId", description="Filter by project"),
    environment: str | None = Query(None, alias="environment", description="Filter by environment"),
    start_date: str | None = Query(None, alias="startDate", description="Start date (ISO 8601)"),
    end_date: str | None = Query(None, alias="endDate", description="End date (ISO 8601)"),
    limit: int = Query(50, ge=1, le=100, description="Page size"),
    next_token: str | None = Query(None, alias="nextToken", description="Pagination token"),
    request_repo: GatewayRequestRepository = Depends(get_request_repo),
) -> RequestListResponse:
    """
    List approval requests for current company.

    Uses GSI7 (sparse index, approval requests only) for efficient queries.
    """
    try:
        company_id = current_user["company_id"]

        # Parse date filters
        start_dt = datetime.fromisoformat(start_date.replace("Z", "+00:00")) if start_date else None
        end_dt = datetime.fromisoformat(end_date.replace("Z", "+00:00")) if end_date else None

        # Query Gateway for decision requests
        # Filters pushed to DynamoDB: exclude ask_ requests and environment
        gateway_requests, result_next_token = request_repo.query_by_company(
            company_id=company_id,
            status=status_filter.value if status_filter else None,
            project_id=project_id,
            start_date=start_dt,
            end_date=end_dt,
            limit=limit,
            next_token=next_token,
            exclude_ask=True,
            environment=environment,
        )

        # Convert to response format - use denormalized data directly (no lookups)
        requests = []
        for gw_req in gateway_requests:
            project_name = gw_req.project_name or gw_req.project_id

            requests.append(
                ApprovalRequest(
                    id=gw_req.request_id,
                    projectId=gw_req.project_id,
                    projectName=project_name,
                    environment=gw_req.environment or "unknown",
                    status=RequestStatus(gw_req.status),
                    title=gw_req.title or "Approval Request",
                    description=gw_req.description or "",
                    urgency=gw_req.urgency,
                    requestedAt=gw_req.created_at,
                    expiresAt=gw_req.expires_at,
                    decidedAt=gw_req.decided_at,
                    decidedBy=gw_req.decided_by,
                    decisionReason=gw_req.rejection_comment,
                    policyId=gw_req.policy_id,
                    notificationChannels=gw_req.notification_channels,
                    deliveryBlocked=getattr(gw_req, "delivery_blocked", False),
                )
            )

        logger.info(
            f"Listed {len(requests)} requests for company {company_id}",
            extra={
                "company_id": company_id,
                "status_filter": status_filter.value if status_filter else None,
                "has_more": result_next_token is not None,
            },
        )

        return RequestListResponse(
            requests=requests,
            limit=limit,
            next_token=result_next_token,
        )

    except Exception as e:
        logger.error(f"Failed to list requests: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to retrieve requests"},
        )


# ============================================================================
# GET /requests/export/csv - Export to CSV (must be before /{request_id})
# ============================================================================


@router.get("/export/csv")
async def export_requests_csv(
    current_user: dict = Depends(get_current_user),
    status_filter: RequestStatus | None = Query(None, alias="status"),
    project_id: str | None = Query(None, alias="projectId"),
    environment: str | None = Query(None, alias="environment"),
    start_date: str | None = Query(None, alias="startDate"),
    end_date: str | None = Query(None, alias="endDate"),
    request_repo: GatewayRequestRepository = Depends(get_request_repo),
) -> StreamingResponse:
    """
    Export requests to CSV file.

    Returns up to 10,000 requests matching filters as a downloadable CSV.
    Narrow the filters to export more.
    """
    try:
        company_id = current_user["company_id"]

        # Parse date filters
        start_dt = datetime.fromisoformat(start_date.replace("Z", "+00:00")) if start_date else None
        end_dt = datetime.fromisoformat(end_date.replace("Z", "+00:00")) if end_date else None

        # Get all requests (paginate through all for export, up to 10k)
        gateway_requests = []
        next_token = None
        max_requests = 10000

        while len(gateway_requests) < max_requests:
            batch, next_token = request_repo.query_by_company(
                company_id=company_id,
                status=status_filter.value if status_filter else None,
                project_id=project_id,
                start_date=start_dt,
                end_date=end_dt,
                limit=500,
                next_token=next_token,
                exclude_ask=True,
                environment=environment,
            )

            gateway_requests.extend(batch)

            if not next_token or len(gateway_requests) >= max_requests:
                break

        # Trim to max
        gateway_requests = gateway_requests[:max_requests]

        # Generate CSV - use denormalized data directly (no lookups)
        output = io.StringIO()
        writer = csv.writer(output)

        # Header
        writer.writerow(
            [
                "Request ID",
                "Project ID",
                "Project Name",
                "Environment",
                "Status",
                "Title",
                "Description",
                "Urgency",
                "Requested At",
                "Expires At",
                "Decided By",
                "Decided At",
                "Decision Reason",
                "Policy ID",
                "Notification Channels",
            ]
        )

        # Data rows
        for req in gateway_requests:
            project_name = req.project_name or req.project_id
            environment = req.environment or "unknown"
            channels = ", ".join(req.notification_channels) if req.notification_channels else ""

            writer.writerow(
                [
                    req.request_id,
                    req.project_id,
                    project_name,
                    environment,
                    req.status,
                    req.title or "",
                    req.description or "",
                    req.urgency,
                    req.created_at,
                    req.expires_at,
                    req.decided_by or "",
                    req.decided_at or "",
                    req.rejection_comment or "",
                    req.policy_id or "",
                    channels,
                ]
            )

        output.seek(0)

        logger.info(f"Exported {len(gateway_requests)} requests to CSV for company {company_id}")

        filename = f"requests-export-{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}.csv"

        return StreamingResponse(
            iter([output.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    except Exception as e:
        logger.error(f"Failed to export requests: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to export requests"},
        )


# ============================================================================
# GET /requests/{request_id} - Get Request Details
# ============================================================================


@router.get("/{request_id}", response_model=RequestDetailResponse)
async def get_request_detail(
    request_id: str,
    current_user: dict = Depends(get_current_user),
    request_repo: GatewayRequestRepository = Depends(get_request_repo),
    audit_repo: GatewayAuditRepository = Depends(get_audit_repo),
    policy_repo: PolicyRepository = Depends(get_policy_repo),
) -> RequestDetailResponse:
    """
    Get detailed information about a specific request.

    Includes payload (context_payload) and decision log from audit entries.
    """
    try:
        company_id = current_user["company_id"]

        # Get the request from Gateway
        gw_req = request_repo.get_by_id(request_id, company_id)

        if not gw_req:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "not_found", "message": f"Request not found: {request_id}"},
            )

        # Use denormalized data directly (no lookups)
        project_name = gw_req.project_name or gw_req.project_id
        environment = gw_req.environment or "unknown"

        # Look up policy name if policy_id is present
        policy_name = None
        if gw_req.policy_id:
            try:
                policy = policy_repo.get_by_id(gw_req.project_id, gw_req.policy_id)
                if policy:
                    policy_name = policy.display_name
            except Exception as e:
                logger.warning(f"Failed to fetch policy {gw_req.policy_id}: {e}")
                # Continue without policy name

        # Build request response
        request_response = ApprovalRequest(
            id=gw_req.request_id,
            projectId=gw_req.project_id,
            projectName=project_name,
            environment=environment,
            status=RequestStatus(gw_req.status),
            title=gw_req.title or "Approval Request",
            description=gw_req.description or "",
            urgency=gw_req.urgency,
            requestedAt=gw_req.created_at,
            expiresAt=gw_req.expires_at,
            decidedAt=gw_req.decided_at,
            decidedBy=gw_req.decided_by,
            decisionReason=gw_req.rejection_comment,
            policyId=gw_req.policy_id,
            policyName=policy_name,
            notificationChannels=gw_req.notification_channels,
            deliveryBlocked=getattr(gw_req, "delivery_blocked", False),
        )

        # Get audit entries for decision log using efficient direct query
        decision_log = []
        try:
            audit_entries = audit_repo.query_by_request_id(request_id, company_id)
            for entry in audit_entries:
                decision_log.append(
                    {
                        "timestamp": entry.timestamp,
                        "event": entry.event_type,
                        "actor": entry.actor,
                        "details": entry.details,
                    }
                )
            # Already sorted by timestamp in query_by_request_id
        except Exception as e:
            logger.warning(f"Failed to fetch audit entries for request {request_id}: {e}")
            # Continue without decision log

        # Get approvers with delivery status
        approvers = []
        try:
            approver_records = request_repo.query_approvers(request_id, company_id)
            for record in approver_records:
                approvers.append(
                    ApproverDetail(
                        userId=record.get("userId", ""),
                        status=record.get("status", "notified"),
                        decisionMadeAt=record.get("decisionMadeAt"),
                        isPrimary=record.get("isPrimary", False),
                        approverId=record.get("approverId"),
                        deliveryStatus=record.get("deliveryStatus", "pending"),
                        deliveryError=record.get("deliveryError"),
                    )
                )
        except Exception as e:
            logger.warning(f"Failed to fetch approvers for request {request_id}: {e}")
            # Continue without approvers

        logger.info(f"Retrieved request detail: {request_id}")

        return RequestDetailResponse(
            request=request_response,
            payload=gw_req.context_payload,
            decisionLog=decision_log,
            approvers=approvers,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get request detail: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to retrieve request details"},
        )


# ============================================================================
# GET /requests/{request_id}/deliveries - Get Delivery History
# ============================================================================


@router.get("/{request_id}/deliveries", response_model=DeliveryHistoryResponse)
async def get_request_deliveries(
    request_id: str,
    current_user: dict = Depends(get_current_user),
    request_repo: GatewayRequestRepository = Depends(get_request_repo),
    limit: int = Query(100, ge=1, le=500, description="Maximum records to return"),
) -> DeliveryHistoryResponse:
    """
    Get delivery history for a specific request.

    Returns all notification delivery attempts for the request,
    including email, Slack, and webhook deliveries.

    Each delivery record includes:
    - Timestamp and channel type
    - Recipient (email, channel ID, webhook ID)
    - Status (sent, failed, pending)
    - Error details if failed
    - Latency and attempt number
    """
    try:
        company_id = current_user["company_id"]

        # Query delivery records from Gateway DynamoDB
        delivery_records = request_repo.query_delivery_history(
            request_id=request_id,
            company_id=company_id,
            limit=limit,
        )

        # If no deliveries found, verify request exists (for proper 404)
        if not delivery_records:
            gw_req = request_repo.get_by_id(request_id, company_id)
            if not gw_req:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"error": "not_found", "message": f"Request not found: {request_id}"},
                )

        # Convert to response model
        deliveries = [
            DeliveryRecord(
                timestamp=d.get("timestamp", ""),
                channel=d.get("channel", ""),
                recipient=d.get("recipient", ""),
                status=d.get("status", ""),
                errorCode=d.get("errorCode"),
                errorMessage=d.get("errorMessage"),
                statusCode=d.get("statusCode"),
                latencyMs=d.get("latencyMs"),
                attempt=d.get("attempt", 1),
                messageId=d.get("messageId"),
            )
            for d in delivery_records
        ]

        logger.info(
            f"Retrieved {len(deliveries)} deliveries for request {request_id}",
            extra={"request_id": request_id, "company_id": company_id},
        )

        return DeliveryHistoryResponse(
            requestId=request_id,
            deliveries=deliveries,
            total=len(deliveries),
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get delivery history: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to retrieve delivery history"},
        )


# ============================================================================
# Admin Actions for Retry and Cancel
# ============================================================================


class RetryRequestBody(BaseModel):
    """Request body for admin retry action."""

    pass  # No additional fields needed - company_id comes from auth


class CancelRequestBody(BaseModel):
    """Request body for admin cancel action."""

    reason: str | None = Field(None, description="Optional cancellation reason")


class AdminActionResponse(BaseModel):
    """Response for admin actions."""

    request_id: str = Field(..., alias="requestId")
    status: str = Field(..., description="New request status")
    message: str = Field(..., description="Result message")
    timestamp: str = Field(..., description="Action timestamp")

    model_config = {"populate_by_name": True}


@router.post("/{request_id}/retry", response_model=AdminActionResponse)
async def retry_request(
    request_id: str,
    body: RetryRequestBody,
    current_user: dict = Depends(get_current_user),
    request_repo: GatewayRequestRepository = Depends(get_request_repo),
) -> AdminActionResponse:
    """
    Retry notification delivery for a blocked/failed request.

    Allows admin to retry delivery after circuit breaker is reset.
    Clears delivery_blocked flag and resets status to pending.

    Prerequisites:
    - Request must be in 'pending' status with delivery_blocked=True OR status='failed'
    - Current user must have admin role
    """
    try:
        company_id = current_user["company_id"]
        user_email = current_user.get("email", "unknown")

        # Check admin role
        if current_user.get("role") != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "forbidden", "message": "Admin access required"},
            )

        # Get the request
        gw_req = request_repo.get_by_id(request_id, company_id)
        if not gw_req:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "not_found", "message": f"Request not found: {request_id}"},
            )

        # Check eligibility: must be pending+blocked OR failed
        can_retry = (
            (gw_req.status == "pending" and getattr(gw_req, "delivery_blocked", False))
            or gw_req.status == "failed"
        )

        if not can_retry:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "error": "not_eligible",
                    "message": f"Request cannot be retried (status={gw_req.status})",
                },
            )

        # Update request: clear blocked flag and reset to pending
        retry_time = datetime.now(UTC).isoformat()
        success = request_repo.update_request(
            request_id=request_id,
            company_id=company_id,
            updates={
                "delivery_blocked": False,
                "status": "pending",
                "GSI2PK": "STATUS#pending",  # Update GSI2 index
                "failure_reason": None,
            },
        )

        if not success:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail={"error": "update_failed", "message": "Failed to retry request"},
            )

        logger.info(
            f"Admin retry for request {request_id}",
            extra={"request_id": request_id, "admin": user_email},
        )

        return AdminActionResponse(
            requestId=request_id,
            status="pending",
            message="Retry queued. Notification will be re-attempted.",
            timestamp=retry_time,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to retry request: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to retry request"},
        )


@router.post("/{request_id}/cancel", response_model=AdminActionResponse)
async def cancel_request(
    request_id: str,
    body: CancelRequestBody,
    authorization: str | None = Header(None),
    current_user: dict = Depends(get_current_user),
    request_repo: GatewayRequestRepository = Depends(get_request_repo),
) -> AdminActionResponse:
    """
    Cancel a pending request.

    Calls Gateway's admin cancel endpoint which:
    - Sets status to 'cancelled'
    - Triggers agent callback (if configured)
    - Updates all Slack messages proactively

    Prerequisites:
    - Request must be in 'pending' status
    - Current user must have admin role
    """
    import httpx
    from portal.backend.src.config import get_portal_settings

    try:
        company_id = current_user["company_id"]
        user_email = current_user.get("email", "unknown")

        # Check admin role
        if current_user.get("role") != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"error": "forbidden", "message": "Admin access required"},
            )

        # Get the request first to validate it exists
        gw_req = request_repo.get_by_id(request_id, company_id)
        if not gw_req:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"error": "not_found", "message": f"Request not found: {request_id}"},
            )

        # Check eligibility: must be pending
        if gw_req.status != "pending":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "error": "not_eligible",
                    "message": f"Request cannot be cancelled (status={gw_req.status}, must be 'pending')",
                },
            )

        # Call Gateway's admin cancel endpoint (handles DynamoDB + Slack + callback)
        settings = get_portal_settings()
        gateway_url = f"{settings.gateway_api_url}/v1/admin/requests/{request_id}/cancel"

        # Pass through the Authorization header from Portal request to Gateway
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                gateway_url,
                json={
                    "company_id": company_id,
                    "reason": body.reason,
                },
                headers={
                    "Authorization": authorization or "",
                    "X-Admin-Email": user_email,
                },
            )

            if response.status_code == 200:
                result = response.json()
                logger.info(
                    f"Admin cancelled request {request_id} via Gateway",
                    extra={"request_id": request_id, "admin": user_email, "reason": body.reason},
                )
                return AdminActionResponse(
                    requestId=request_id,
                    status="cancelled",
                    message="Request cancelled successfully.",
                    timestamp=result.get("cancelled_at", datetime.now(UTC).isoformat()),
                )
            elif response.status_code == 404:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail={"error": "not_found", "message": f"Request not found: {request_id}"},
                )
            elif response.status_code == 400:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=response.json() if response.text else {"error": "not_eligible"},
                )
            else:
                logger.error(f"Gateway cancel failed: {response.status_code} - {response.text}")
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail={"error": "gateway_error", "message": "Failed to cancel via Gateway"},
                )

    except HTTPException:
        raise
    except httpx.RequestError as e:
        logger.error(f"Failed to call Gateway cancel endpoint: {e}", exc_info=True)
        # Fallback: update DynamoDB directly (without Slack update)
        cancel_time = datetime.now(UTC).isoformat()
        cancelled_by = f"portal:{user_email}"
        request_repo.update_request(
            request_id=request_id,
            company_id=company_id,
            updates={
                "status": "cancelled",
                "GSI2PK": "STATUS#cancelled",
                "cancelled_by": cancelled_by,
                "cancelled_at": cancel_time,
                "failure_reason": body.reason or "admin_cancelled",
            },
        )
        logger.warning(f"Cancelled {request_id} via fallback (Gateway unreachable)")
        return AdminActionResponse(
            requestId=request_id,
            status="cancelled",
            message="Request cancelled (Slack update pending).",
            timestamp=cancel_time,
        )
    except Exception as e:
        logger.error(f"Failed to cancel request: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "internal_error", "message": "Failed to cancel request"},
        )
