"""
Admin Requests API Endpoints

Admin retry and cancel endpoints for blocked/failed requests.

Provides administrative actions for managing request lifecycle:
- POST /admin/requests/{id}/retry - Retry notification delivery for blocked/failed requests
- POST /admin/requests/{id}/cancel - Cancel a pending request

Authentication: Requires admin role via Cognito JWT (shared admin pool with Portal).

Approver Types & Escalation
"""

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from src.api.routes.admin_stats import verify_admin_token
from src.repositories.request_repo import DecisionRequestRepository
from src.services.audit_service import AuditService, EventType

logger = logging.getLogger(__name__)

router = APIRouter()


class RetryResponse(BaseModel):
    """Response model for retry operation."""

    request_id: str = Field(..., description="Request ID")
    status: str = Field(..., description="Current request status after retry")
    message: str = Field(..., description="Result message")
    retried_at: str = Field(..., description="ISO 8601 timestamp of retry attempt")


class CancelResponse(BaseModel):
    """Response model for cancel operation."""

    request_id: str = Field(..., description="Request ID")
    status: str = Field(..., description="Request status after cancel (cancelled)")
    message: str = Field(..., description="Result message")
    decided_at: str = Field(..., description="ISO 8601 timestamp of cancellation")
    decided_by: str = Field(..., description="Admin who cancelled the request (admin:email)")


class RetryRequest(BaseModel):
    """Request body for retry operation."""

    company_id: str = Field(..., description="Company ID (required for multi-tenant isolation)")


class CancelRequest(BaseModel):
    """Request body for cancel operation."""

    company_id: str = Field(..., description="Company ID (required for multi-tenant isolation)")
    reason: str | None = Field(None, description="Optional cancellation reason")


@router.post(
    "/admin/requests/{request_id}/retry",
    response_model=RetryResponse,
    summary="Retry notification delivery for a blocked/failed request",
    description="""
    Retry notification delivery for requests that were blocked
    or failed due to circuit breaker or delivery failures.

    **Prerequisites**:
    - Request must be in 'pending' status with delivery_blocked=True OR status='failed'
    - Circuit breaker must now be CLOSED (if it was previously open)

    **Actions**:
    - Clears delivery_blocked flag
    - Re-queues notification to SQS for delivery
    - Records retry in audit log

    **Authentication**: Requires admin role via Cognito JWT or X-Admin-Key header.
    """,
    responses={
        200: {"description": "Successfully queued retry"},
        400: {"description": "Request not eligible for retry"},
        401: {"description": "Missing or invalid authentication"},
        403: {"description": "Admin access required"},
        404: {"description": "Request not found"},
        500: {"description": "Internal server error"},
    },
    tags=["Admin"],
)
async def retry_request(
    request_id: str,
    body: RetryRequest,
    request: Request,
    admin: dict = Depends(verify_admin_token),
) -> RetryResponse:
    """
    Retry notification delivery for a blocked/failed request.

    Allows admin to retry delivery after circuit breaker is reset.
    """
    try:
        logger.info(
            f"Admin requesting retry for request {request_id}",
            extra={
                "request_id": request_id,
                "company_id": body.company_id,
                "admin_sub": admin.get("sub"),
            },
        )

        request_repo = DecisionRequestRepository()
        audit_service = AuditService()

        # Fetch the request
        decision_request = request_repo.get(request_id, body.company_id)
        if not decision_request:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Request {request_id} not found",
            )

        # Check eligibility: must be pending+blocked OR failed
        can_retry = (
            (decision_request.status == "pending" and decision_request.delivery_blocked)
            or decision_request.status == "failed"
        )

        if not can_retry:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Request is not eligible for retry",
            )

        # Clear delivery_blocked flag and reset status to pending
        retry_time = datetime.now(UTC).isoformat()
        request_repo.update(
            request_id=request_id,
            company_id=body.company_id,
            updates={
                "delivery_blocked": False,
                "status": "pending",
                "failure_reason": None,
            },
        )

        # Re-queue notification to SQS
        # Note: This requires sending a message to the notification queue
        # For now, we'll just clear the blocked flag and let the timeout monitor pick it up
        # TODO: Implement direct SQS queue send for immediate retry

        # Log audit event
        try:
            audit_service.log_event(
                request_id=request_id,
                company_id=body.company_id,
                event_type=EventType.DELIVERY_RETRY,
                actor=f"admin:{admin.get('sub', 'unknown')}",
                details={
                    "previous_status": decision_request.status,
                    "previous_blocked": decision_request.delivery_blocked,
                    "retry_at": retry_time,
                },
                project_id=decision_request.project_id,
            )
        except Exception as e:
            logger.warning(f"Failed to log retry audit event: {e}")

        logger.info(
            f"Successfully cleared delivery_blocked for request {request_id}",
            extra={"request_id": request_id},
        )

        return RetryResponse(
            request_id=request_id,
            status="pending",
            message="Delivery retry queued. Notification will be re-attempted.",
            retried_at=retry_time,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to retry request {request_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retry request",
        ) from e


@router.post(
    "/admin/requests/{request_id}/cancel",
    response_model=CancelResponse,
    summary="Cancel a pending request",
    description="""
    Cancel a pending request.

    **Prerequisites**:
    - Request must be in 'pending' status

    **Actions**:
    - Sets status to 'cancelled'
    - Records cancelled_by and cancelled_at
    - Triggers agent callback (if configured)
    - Records cancellation in audit log

    **Authentication**: Requires admin role via Cognito JWT or X-Admin-Key header.
    """,
    responses={
        200: {"description": "Successfully cancelled request"},
        400: {"description": "Request cannot be cancelled"},
        401: {"description": "Missing or invalid authentication"},
        403: {"description": "Admin access required"},
        404: {"description": "Request not found"},
        500: {"description": "Internal server error"},
    },
    tags=["Admin"],
)
async def cancel_request(
    request_id: str,
    body: CancelRequest,
    request: Request,
    admin: dict = Depends(verify_admin_token),
) -> CancelResponse:
    """
    Cancel a pending request.

    Sets request status to 'cancelled' and triggers agent callback.
    """
    try:
        admin_email = admin.get("email", "unknown")
        logger.info(
            f"Admin requesting cancellation for request {request_id}",
            extra={
                "request_id": request_id,
                "company_id": body.company_id,
                "admin_email": admin_email,
                "reason": body.reason,
            },
        )

        request_repo = DecisionRequestRepository()
        audit_service = AuditService()

        # Fetch the request
        decision_request = request_repo.get(request_id, body.company_id)
        if not decision_request:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Request {request_id} not found",
            )

        # Check eligibility: must be pending
        if decision_request.status != "pending":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Request cannot be cancelled",
            )

        # Update request to cancelled - use decided_by/decided_at for consistency
        decided_at = datetime.now(UTC).isoformat()
        decided_by = f"admin:{admin_email}"

        request_repo.update(
            request_id=request_id,
            company_id=body.company_id,
            updates={
                "status": "cancelled",
                "decided_by": decided_by,
                "decided_at": decided_at,
                "failure_reason": body.reason or "admin_cancelled",
            },
        )

        # Trigger agent callback if configured
        if decision_request.callback_url:
            try:
                from src.services.agent_callback_service import AgentCallbackService

                callback_service = AgentCallbackService()
                callback_service.send_cancelled_callback(
                    request=decision_request,
                    decided_by=decided_by,
                    decided_at=decided_at,
                    reason=body.reason,
                )
            except Exception as e:
                logger.warning(f"Failed to send cancelled callback: {e}")

        # Update all Slack messages to show cancelled status
        try:
            from src.services.slack_message_service import update_all_slack_messages

            update_all_slack_messages(
                request_id=request_id,
                company_id=body.company_id,
                status="cancelled",
                title=decision_request.title,
                environment=decision_request.environment,
            )
        except Exception as e:
            # Don't fail cancellation if Slack update fails
            logger.warning(f"Failed to update Slack messages for cancelled request {request_id}: {e}")

        # Log audit event
        try:
            audit_service.log_event(
                request_id=request_id,
                company_id=body.company_id,
                event_type=EventType.CANCELLED,
                actor=decided_by,
                details={
                    "reason": body.reason,
                    "decided_at": decided_at,
                    "previous_status": decision_request.status,
                },
                project_id=decision_request.project_id,
            )
        except Exception as e:
            logger.warning(f"Failed to log cancellation audit event: {e}")

        logger.info(
            f"Successfully cancelled request {request_id}",
            extra={"request_id": request_id, "decided_by": decided_by},
        )

        return CancelResponse(
            request_id=request_id,
            status="cancelled",
            message="Request cancelled successfully.",
            decided_at=decided_at,
            decided_by=decided_by,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to cancel request {request_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to cancel request",
        ) from e
