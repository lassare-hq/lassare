from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class HumanApprover(BaseModel):
    """
    Represents the intended recipient of a DecisionRequest.
    Links approvers to requests and tracks their decision and delivery status.

    Added is_primary to track channel priority for ordered delivery with fallback.
    Added delivery_status to track notification delivery outcome.
    """

    model_config = ConfigDict(populate_by_name=True)

    user_id: str = Field(..., alias="userId", description="User identifier: email address or slack_user:U1234567890")
    request_id: str = Field(..., alias="requestId")
    status: Literal["notified", "approved", "rejected"]
    decision_made_at: str = Field(..., alias="decisionMadeAt", description="ISO 8601 timestamp")
    # Primary channel flag for ordered delivery with fallback
    is_primary: bool = Field(
        default=False,
        alias="isPrimary",
        description="Whether this is the primary notification channel for the approver"
    )
    # Approver reference for grouping channels by approver
    approver_id: str | None = Field(
        default=None,
        alias="approverId",
        description="Reference to the Approver directory ID (for channel grouping)"
    )
    # Delivery status tracking (separate from decision status)
    # pending: Not yet attempted
    # delivered: Successfully sent to approver
    # failed: All delivery attempts failed (webhook retries exhausted, email bounced, etc.)
    delivery_status: Literal["pending", "delivered", "failed"] = Field(
        default="pending",
        alias="deliveryStatus",
        description="Notification delivery outcome: pending (not attempted), delivered (success), failed (all retries exhausted)"
    )
    # Failure reason when delivery_status=failed
    delivery_error: str | None = Field(
        default=None,
        alias="deliveryError",
        description="Error message when delivery failed (e.g., 'webhook_timeout', 'circuit_breaker_open')"
    )
