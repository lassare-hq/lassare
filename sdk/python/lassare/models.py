"""
Lassare SDK Data Models

Type definitions and data classes for Lassare API requests and responses.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal


class Urgency(str, Enum):
    """Urgency levels for decision requests."""

    CRITICAL = "critical"  # 10min total (2min reminder, 5min escalation, +5min expiry)
    STANDARD = "standard"  # 2.5hr total (15min reminder, 1hr escalation, +1.5hr expiry)
    EXTENDED = "extended"  # 48hr total (1hr reminder, 24hr escalation, +24hr expiry)


class RequestStatus(str, Enum):
    """Status of a decision request."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    ANSWERED = "answered"  # For ask tool responses


@dataclass
class PauseRequest:
    """
    Request payload for pausing an agent workflow for human decision.

    Uses policy-based routing via Portal's Approver Directory.

    Attributes:
        project_id: Project identifier (required)
        payload: Structured data for the decision context (required, max 100KB)
        policy_id: Policy ID from Portal's Approver Directory (optional)
        title: Brief description of the decision (optional, max 100 chars)
        description: Detailed context for the approver (optional, max 500 chars)
        metadata: Key-value pairs for display (optional, max 5 pairs)
        urgency: Urgency level (optional, defaults to policy or "standard")
        pii_fields: List of field names in payload to redact as PII (optional)
        callback_url: URL for decision/expiry notifications (optional)
        callback_secret: HMAC secret for callback signature verification (optional)
        callback_events: Event types to notify (optional, default: ["decided", "expired"])
    """

    project_id: str
    payload: dict[str, Any]
    policy_id: str | None = None
    title: str | None = None
    description: str | None = None
    metadata: dict[str, str] | None = None
    urgency: Urgency | None = None
    pii_fields: list[str] | None = None
    callback_url: str | None = None
    callback_secret: str | None = None
    callback_events: list[Literal["decided", "expired"]] | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert to API request payload."""
        result = {
            "projectId": self.project_id,
            "policyId": self.policy_id,
            "payload": self.payload,
        }

        if self.title:
            result["title"] = self.title
        if self.description:
            result["description"] = self.description
        if self.metadata:
            result["metadata"] = self.metadata
        if self.urgency:
            result["urgency"] = self.urgency.value
        if self.pii_fields:
            result["piiFields"] = self.pii_fields
        if self.callback_url:
            result["callbackUrl"] = self.callback_url
        if self.callback_secret:
            result["callbackSecret"] = self.callback_secret
        if self.callback_events:
            result["callbackEvents"] = self.callback_events

        return result


@dataclass
class DecisionResponse:
    """
    Response from submitting a pause request or retrieving request status.

    Attributes:
        request_id: Unique identifier for the decision request
        status: Current status of the request
        created_at: ISO 8601 timestamp of request creation
        expires_at: ISO 8601 timestamp when request expires
        assignees: List of approvers who were notified (from pause request only)
        decision: The human's decision (if decided)
        decided_by: Who made the decision (if decided)
        decided_at: When the decision was made (if decided)
        comment: Optional comment from the approver
    """

    request_id: str
    status: RequestStatus
    created_at: str
    expires_at: str
    assignees: list[str] | None = None
    decision: Literal["approved", "rejected"] | None = None
    decided_by: str | None = None
    decided_at: str | None = None
    comment: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DecisionResponse":
        """Parse from API response payload (supports both camelCase and snake_case)."""
        # Support both camelCase (REST API) and snake_case (WebSocket)
        decision_obj = data.get("decision") if isinstance(data.get("decision"), dict) else {}

        # Extract decision from nested object or top-level
        decision_val = None
        if decision_obj:
            if decision_obj.get("approved") is True:
                decision_val = "approved"
            elif decision_obj.get("approved") is False:
                decision_val = "rejected"
        elif isinstance(data.get("decision"), str):
            decision_val = data.get("decision")

        return cls(
            request_id=data.get("requestId") or data.get("request_id"),
            status=RequestStatus(data["status"]),
            created_at=data.get("createdAt") or data.get("created_at"),
            expires_at=data.get("expiresAt") or data.get("expires_at"),
            assignees=data.get("assignees"),
            decision=decision_val,
            decided_by=data.get("decidedBy") or data.get("decided_by") or decision_obj.get("decided_by"),
            decided_at=data.get("decidedAt") or data.get("decided_at") or decision_obj.get("decided_at"),
            comment=data.get("comment") or decision_obj.get("comment"),
        )
