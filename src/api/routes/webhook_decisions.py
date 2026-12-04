"""
Inbound Webhook Decisions Endpoint

Enables external systems to send approval decisions back to Lassare via webhooks.

Flow:
  External System → POST /v1/webhooks/decisions/{webhook_id} → Gateway → DecisionService → Agent Callback

Authentication:
  - HMAC-SHA256 signature verification (X-Lassare-Signature header)
  - Optional timestamp validation for replay protection
  - No API key required (webhook auth via signature)
"""

import hashlib
import hmac
import logging
import os
import time
from typing import Any

import boto3
from fastapi import APIRouter, Header, HTTPException, Path, Request, status
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

# Lazy-load AWS clients
_dynamodb = None


def _get_dynamodb():
    """Lazy-load DynamoDB resource."""
    global _dynamodb
    if _dynamodb is None:
        region = os.environ.get("AWS_REGION", os.environ.get("AWS_DEFAULT_REGION", "us-east-1"))
        _dynamodb = boto3.resource("dynamodb", region_name=region)
    return _dynamodb

router = APIRouter(prefix="/v1/webhooks/decisions", tags=["webhook-decisions"])


class WebhookDecisionRequest(BaseModel):
    """Request model for webhook decision callback"""

    request_id: str = Field(..., description="Approval request ID")
    decision: str = Field(..., description="Decision: 'approved' or 'rejected'")
    decided_by: str | None = Field(None, description="Who made the decision (optional)")
    reason: str | None = Field(None, description="Decision reason (optional)")
    test: bool = Field(False, description="Test mode - validates signature only")


class WebhookDecisionResponse(BaseModel):
    """Response model for webhook decision callback"""

    success: bool
    message: str
    request_id: str
    webhook_id: str


def parse_signature_header(signature_header: str) -> tuple[int | None, str]:
    """
    Parse X-Lassare-Signature header.

    Formats supported:
      - With timestamp: "t=1234567890,v1=abc123..."
      - Without timestamp: "v1=abc123..."

    Returns:
        (timestamp, signature) tuple. timestamp is None if not present.
    """
    parts = signature_header.split(",")
    timestamp = None
    signature = None

    for part in parts:
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        if key == "t":
            timestamp = int(value)
        elif key == "v1":
            signature = value

    if not signature:
        raise ValueError("Missing v1 signature in X-Lassare-Signature header")

    return timestamp, signature


def verify_webhook_signature(
    webhook_secret: str,
    timestamp: int | None,
    payload: str,
    expected_signature: str,
    require_timestamp: bool = False,
    tolerance_seconds: int = 300,
) -> bool:
    """
    Verify HMAC-SHA256 webhook signature.

    Args:
        webhook_secret: Webhook callback secret
        timestamp: Request timestamp (optional)
        payload: Raw request body
        expected_signature: Signature from X-Lassare-Signature header
        require_timestamp: If True, reject requests without timestamp
        tolerance_seconds: Timestamp tolerance for replay protection

    Returns:
        True if signature is valid

    Raises:
        HTTPException: If validation fails
    """
    # Timestamp validation
    if require_timestamp and timestamp is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Timestamp required but not provided in X-Lassare-Signature header",
        )

    if timestamp is not None:
        current_time = int(time.time())
        time_diff = abs(current_time - timestamp)

        if time_diff > tolerance_seconds:
            logger.warning(f"Timestamp validation failed (diff: {time_diff}s, tolerance: {tolerance_seconds}s)")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Request timestamp out of acceptable range",
            )
        else:
            logger.info(f"Timestamp validation passed (diff: {time_diff}s)")

    # Compute expected signature
    if timestamp is not None:
        signed_payload = f"{timestamp}.{payload}"
    else:
        signed_payload = payload

    computed_signature = hmac.new(
        webhook_secret.encode("utf-8"),
        signed_payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    # Constant-time comparison to prevent timing attacks
    if not hmac.compare_digest(computed_signature, expected_signature):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook signature",
        )

    return True


@router.post("/{webhook_id}", response_model=WebhookDecisionResponse)
async def receive_webhook_decision(
    webhook_id: str = Path(..., description="Webhook ID"),
    body: WebhookDecisionRequest = ...,
    request: Request = ...,
    x_lassare_signature: str | None = Header(None, alias="X-Lassare-Signature"),
) -> WebhookDecisionResponse:
    """
    Receive decision from external system via webhook callback.

    External systems call this endpoint to send approval decisions back to Lassare.

    Args:
        webhook_id: Webhook ID (from callback URL)
        body: Decision payload
        request: FastAPI request object (for raw body)
        x_lassare_signature: HMAC signature header

    Returns:
        Success response with request details

    Raises:
        HTTPException 401: Invalid signature
        HTTPException 404: Webhook not found or request not found
        HTTPException 409: Request already decided
    """
    try:
        # Validate signature header present
        if not x_lassare_signature:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing X-Lassare-Signature header",
            )

        # Get raw request body for signature verification
        raw_body = await request.body()
        payload_str = raw_body.decode("utf-8")

        # Test mode - validate signature only, don't record decision
        if body.test:
            # Still need to fetch webhook config for secret
            webhook_config = await fetch_webhook_config(webhook_id)
            timestamp, signature = parse_signature_header(x_lassare_signature)

            verify_webhook_signature(
                webhook_secret=webhook_config["callback_secret"],
                timestamp=timestamp,
                payload=payload_str,
                expected_signature=signature,
                require_timestamp=webhook_config.get("require_timestamp", False),
                tolerance_seconds=webhook_config.get("timestamp_tolerance_seconds", 300),
            )

            logger.info(f"Test webhook decision validated successfully for webhook {webhook_id}")

            return WebhookDecisionResponse(
                success=True,
                message="Test mode: Signature valid, decision not recorded",
                request_id=body.request_id,
                webhook_id=webhook_id,
            )

        # Fetch webhook configuration
        webhook_config = await fetch_webhook_config(webhook_id)

        # Parse and verify signature
        timestamp, signature = parse_signature_header(x_lassare_signature)

        verify_webhook_signature(
            webhook_secret=webhook_config["callback_secret"],
            timestamp=timestamp,
            payload=payload_str,
            expected_signature=signature,
            require_timestamp=webhook_config.get("require_timestamp", False),
            tolerance_seconds=webhook_config.get("timestamp_tolerance_seconds", 300),
        )

        # Validate request and submit decision
        await validate_and_submit_decision(
            request_id=body.request_id,
            webhook_id=webhook_id,
            decision=body.decision,
            decided_by=body.decided_by or f"webhook:{webhook_id}",
            reason=body.reason,
        )

        # Audit logging
        await log_webhook_decision(
            webhook_id=webhook_id,
            request_id=body.request_id,
            decision=body.decision,
            decided_by=body.decided_by or f"webhook:{webhook_id}",
            timestamp_validated=timestamp is not None,
        )

        logger.info(
            f"Webhook decision accepted for request {body.request_id}",
            extra={
                "webhook_id": webhook_id,
                "request_id": body.request_id,
                "decision": body.decision,
            },
        )

        return WebhookDecisionResponse(
            success=True,
            message=f"Decision '{body.decision}' recorded successfully",
            request_id=body.request_id,
            webhook_id=webhook_id,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error processing webhook decision: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to process webhook decision",
        )


async def fetch_webhook_config(webhook_id: str) -> dict[str, Any]:
    """
    Fetch webhook configuration from Portal DynamoDB table.

    Queries Portal's table for webhook config including callback_secret.
    Implements 30-second cache to reduce DynamoDB load.

    Args:
        webhook_id: Webhook ID

    Returns:
        Webhook configuration dict

    Raises:
        HTTPException 404: Webhook not found
    """
    import os

    portal_table_name = os.getenv("PORTAL_TABLE_NAME", "lassare-portal-dev")
    table = _get_dynamodb().Table(portal_table_name)

    # TODO: Implement caching (30-second TTL)
    # For now, direct DynamoDB scan with pagination

    # Scan with pagination to find webhook by ID
    # Note: Production should use GSI for efficiency (T615c TODO)
    # Filter by entity_type to avoid matching approver records that reference webhooks
    items = []
    scan_kwargs = {
        "FilterExpression": "webhook_id = :wid AND entity_type = :et",
        "ExpressionAttributeValues": {":wid": webhook_id, ":et": "webhook"},
    }

    while True:
        response = table.scan(**scan_kwargs)
        items.extend(response.get("Items", []))

        # Stop if we found the webhook or no more pages
        if items or "LastEvaluatedKey" not in response:
            break

        # Continue scanning from where we left off
        scan_kwargs["ExclusiveStartKey"] = response["LastEvaluatedKey"]

    if not items:
        logger.warning(f"Webhook {webhook_id} not found in Portal table {portal_table_name}")
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Webhook {webhook_id} not found",
        )

    webhook = items[0]

    # Get callback secret - check both field names for compatibility
    callback_secret = webhook.get("callback_secret") or webhook.get("secret")

    if not callback_secret:
        logger.error(
            f"Webhook {webhook_id} has no callback_secret configured",
            extra={"webhook_id": webhook_id, "webhook_keys": list(webhook.keys())},
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Webhook configuration incomplete",
        )

    logger.info(
        f"Found webhook config for {webhook_id}",
        extra={"webhook_id": webhook_id, "company_id": webhook.get("company_id")},
    )

    return {
        "webhook_id": webhook["webhook_id"],
        "company_id": webhook["company_id"],
        "callback_secret": callback_secret,
        "require_timestamp": webhook.get("require_timestamp", False),
        "timestamp_tolerance_seconds": webhook.get("timestamp_tolerance_seconds", 300),
        "use_outbound_secret_for_callback": webhook.get("use_outbound_secret_for_callback", True),
    }


async def validate_and_submit_decision(
    request_id: str,
    webhook_id: str,
    decision: str,
    decided_by: str,
    reason: str | None,
) -> None:
    """
    Validate request and submit decision.

    Checks:
      1. Request exists and is pending
      2. Webhook is an authorized approver for this request
      3. Decision is valid (approved/rejected)

    Then submits decision via DecisionService.

    Args:
        request_id: Approval request ID
        webhook_id: Webhook ID making the decision
        decision: Decision (approved/rejected)
        decided_by: Who made the decision
        reason: Optional reason

    Raises:
        HTTPException 404: Request not found
        HTTPException 409: Request already decided
        HTTPException 403: Webhook not authorized as approver
    """
    from src.repositories.request_repo import DecisionRequestRepository, HumanApproverRepository
    from src.services.agent_callback_service import AgentCallbackService
    from src.services.audit_service import AuditService
    from src.services.decision_service import DecisionService
    from src.utils.exceptions import ConflictError, ForbiddenError, ValidationError

    # Initialize services (repositories get table name from settings)
    request_repo = DecisionRequestRepository()
    approver_repo = HumanApproverRepository()
    audit_service = AuditService()
    callback_service = AgentCallbackService()
    decision_service = DecisionService(request_repo, approver_repo, audit_service, callback_service)

    # 1. Get request to check it exists
    # Request PK is REQ#{request_id}, SK is METADATA - so we can do direct get_item
    try:
        response = request_repo.table.get_item(
            Key={
                "PK": f"REQ#{request_id}",
                "SK": "METADATA",
            }
        )

        item = response.get("Item")
        if not item:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Request {request_id} not found",
            )

        # Use repository's deserialization method
        request = request_repo._item_to_decision_request(item)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error fetching request {request_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Request {request_id} not found",
        )

    # 2. Validate request is still pending
    if request.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Request {request_id} already {request.status}",
        )

    # 3. Validate webhook is an authorized approver
    # Get approvers for this request
    approvers = approver_repo.get_by_request(request_id)

    # Check if any approver has this webhook_id
    # In Gateway, webhook approvers have user_id like "webhook:{webhook_id}"
    webhook_approver_id = f"webhook:{webhook_id}"
    webhook_is_approver = any(approver.user_id == webhook_approver_id for approver in approvers)

    if not webhook_is_approver:
        logger.warning(
            f"Webhook {webhook_id} not authorized for request {request_id}",
            extra={"approver_ids": [a.user_id for a in approvers]},
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Webhook {webhook_id} is not an authorized approver for request {request_id}",
        )

    # 4. Validate decision value
    if decision not in ["approved", "rejected"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid decision: {decision}. Must be 'approved' or 'rejected'",
        )

    # Validate reason required for rejections
    if decision == "rejected":
        if not reason or not reason.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Reason is required for rejection decisions. Please provide an explanation (max 500 characters).",
            )
        if len(reason) > 500:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Reason exceeds maximum length of 500 characters (got {len(reason)}).",
            )

    # Map decision to DecisionService format
    decision_action = "approve" if decision == "approved" else "reject"

    # 5. Submit decision via DecisionService
    try:
        updated_request = decision_service.submit_decision(
            request_id=request_id,
            company_id=request.company_id,
            decided_by=decided_by,
            decision=decision_action,
            comment=reason,
        )
        logger.info(
            "Decision submitted successfully via webhook",
            extra={
                "request_id": request_id,
                "webhook_id": webhook_id,
                "decision": decision,
                "status": updated_request.status,
            },
        )
    except ConflictError as e:
        # Request was decided by someone else in the meantime
        logger.warning(f"Conflict error in webhook decision: {e}")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Request conflict",
        ) from e
    except ValidationError as e:
        logger.warning(f"Validation error in webhook decision: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid request parameters",
        ) from e
    except ForbiddenError as e:
        logger.warning(f"Forbidden error in webhook decision: {e}")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied",
        ) from e


async def log_webhook_decision(
    webhook_id: str,
    request_id: str,
    decision: str,
    decided_by: str,
    timestamp_validated: bool,
) -> None:
    """
    Log webhook decision to audit trail.

    Args:
        webhook_id: Webhook ID
        request_id: Request ID
        decision: Decision made
        decided_by: Who decided
        timestamp_validated: Whether timestamp was validated
    """
    # TODO: Write to audit log table
    logger.info(
        "Webhook decision audit log",
        extra={
            "event_type": "webhook_decision",
            "webhook_id": webhook_id,
            "request_id": request_id,
            "decision": decision,
            "decided_by": decided_by,
            "timestamp_validated": timestamp_validated,
        },
    )
