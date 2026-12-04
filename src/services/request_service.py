"""
Request Service

Business logic for creating and managing DecisionRequest entities.

- RequestService.create_decision_request (validate payload, generate ID, persist)
- RequestService.get_decision_request (retrieve with history)

Responsibilities:
- Generate request IDs
- Calculate timing (reminder_at, escalate_at, expires_at) based on urgency
- Validate payloads and enforce size limits
- Coordinate with repositories and audit service
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from src.models.decision_request import DecisionRequest
from src.models.human_approver import HumanApprover
from src.repositories.audit_repo import AuditRepository
from src.repositories.request_repo import DecisionRequestRepository, HumanApproverRepository
from src.services.audit_service import AuditService, EventType
from src.utils.exceptions import ValidationError

# Urgency timing profiles
# Percentage-based timing:
# - Reminder @ 50% of expiry window
# - Escalation @ 80% of expiry window
URGENCY_TIMINGS = {
    "critical": {"expire_minutes": 15},  # 15 min (extended from 10 for 5-min monitor buffer)
    "standard": {"expire_minutes": 150},  # 2.5 hours
    "extended": {"expire_minutes": 2880},  # 48 hours
}

# Timing percentages (relative to expire_minutes)
# Standard/Extended: reminder at 50%, escalation at 80%
# Critical: NO reminder, escalation at 50% (gives escalation approver time to respond)
REMINDER_PERCENT = 0.5  # 50% - e.g., 75 min for standard (2.5 hrs)
ESCALATION_PERCENT = 0.8  # 80% - e.g., 120 min for standard (2.5 hrs)
CRITICAL_ESCALATION_PERCENT = 0.5  # 50% - escalation at 7.5 min for critical (15 min)

# Payload size limits
MAX_CONTEXT_PAYLOAD_SIZE = 100 * 1024  # 100KB
MAX_TITLE_LENGTH = 100
MAX_DESCRIPTION_LENGTH = 3000  # Matches Slack message limit
MAX_METADATA_PAIRS = 5


class RequestService:
    """Service for creating and managing decision requests."""

    def __init__(
        self,
        request_repo: DecisionRequestRepository,
        approver_repo: HumanApproverRepository,
        audit_repo: AuditRepository,
        audit_service: AuditService,
    ):
        self.request_repo = request_repo
        self.approver_repo = approver_repo
        self.audit_repo = audit_repo
        self.audit_service = audit_service

    def create_decision_request(
        self,
        project_id: str,
        company_id: str,
        context_payload: dict[str, Any],
        urgency: str = "standard",
        assignees: list[str] | None = None,
        assignees_with_priority: list[dict[str, Any]] | None = None,  # enriched list
        title: str | None = None,
        description: str | None = None,
        metadata: dict[str, Any] | None = None,
        pii_fields: list[str] | None = None,
        fallback_approver: str | None = None,
        callback_url: str | None = None,
        callback_secret: str | None = None,
        callback_events: list[str] | None = None,
        request_id: str | None = None,
        policy_id: str | None = None,  # Policy-based routing
        project_name: str | None = None,  # Denormalized for audit/history display
        environment: str | None = None,  # Denormalized for audit/history display
        reminder_enabled: bool = True,  # Whether to send reminder notifications
        connection_id: str | None = None,  # WebSocket connection for push
        custom_expires_at: str | None = None,  # Feature 004: Override expiration (e.g., for ask tool)
    ) -> DecisionRequest:
        """
        Create a new decision request with timing calculated from urgency.

        Args:
            project_id: Project ID
            company_id: Company ID (for multi-tenancy)
            context_payload: Arbitrary domain data
            urgency: Urgency level (critical/standard/extended)
            assignees: List of human assignees (optional)
            assignees_with_priority: Enriched list with is_primary and approver_id
            title: Request title (max 100 chars)
            description: Request description (max 500 chars)
            metadata: Optional key-value pairs (max 5)
            pii_fields: Optional list of payload keys containing PII
            fallback_approver: Secondary approver for escalation (email:, slack:, slack_user: prefix)
            callback_url: URL to receive decision/expiry notifications
            callback_secret: HMAC secret for callback signature
            callback_events: Events to notify (defaults to ["decided", "expired"])
            request_id: Optional custom request ID (defaults to generated UUID)
            policy_id: Optional policy ID from Portal's Approver Directory
            project_name: Denormalized project name for audit/history display
            environment: Denormalized environment for audit/history display
            connection_id: Optional WebSocket connection ID for push

        Returns:
            Created DecisionRequest

        Raises:
            ValidationError: If validation fails
        """
        # Validate inputs
        self._validate_payload(context_payload, title, description, metadata)

        # Generate request ID
        if not request_id:
            request_id = f"req_{uuid.uuid4().hex[:16]}"

        # Validate urgency
        if urgency not in URGENCY_TIMINGS:
            raise ValidationError(f"Invalid urgency: {urgency}. Must be one of: critical, standard, extended")

        # Calculate timing from urgency (percentage-based)
        now = datetime.now(UTC)
        expire_minutes = URGENCY_TIMINGS[urgency]["expire_minutes"]

        # Percentage-based timing
        # Critical urgency: NO reminder, escalation at 50% (gives escalation approver time to respond)
        # Standard/Extended: reminder at 50%, escalation at 80%
        if urgency == "critical":
            reminder_at = None  # Skip reminder for critical - too short a window
            escalate_minutes = int(expire_minutes * CRITICAL_ESCALATION_PERCENT)  # 50% = 5 min
        else:
            reminder_minutes = int(expire_minutes * REMINDER_PERCENT)
            escalate_minutes = int(expire_minutes * ESCALATION_PERCENT)
            # reminder_at is optional based on policy's reminder_enabled setting
            reminder_at = (now + timedelta(minutes=reminder_minutes)).isoformat() if reminder_enabled else None

        escalate_at = (now + timedelta(minutes=escalate_minutes)).isoformat()
        expires_at = (now + timedelta(minutes=expire_minutes)).isoformat()

        # Feature 004: Allow custom expiration override (e.g., ask tool aligns with Lambda timeout)
        if custom_expires_at:
            expires_at = custom_expires_at
            # For custom expiration, set escalate_at to same time (no escalation window)
            escalate_at = custom_expires_at
            # No reminder for custom expiration
            reminder_at = None

        # Create request model
        request = DecisionRequest(
            request_id=request_id,
            project_id=project_id,
            project_name=project_name,
            environment=environment,
            company_id=company_id,
            title=title,
            description=description,
            context_payload=context_payload,
            status="pending",
            urgency=urgency,
            created_at=now.isoformat(),
            expires_at=expires_at,
            reminder_at=reminder_at,
            escalate_at=escalate_at,
            pii_fields=pii_fields,
            fallback_approver=fallback_approver,
            callback_url=callback_url,
            callback_secret=callback_secret,
            callback_events=callback_events or ["decided", "expired"],
            policy_id=policy_id,  # Store policy_id
            connection_id=connection_id,  # WebSocket connection
        )

        # Persist request
        created_request = self.request_repo.create(request)

        # Create approver records if assignees provided
        # Use enriched assignees_with_priority when available (has is_primary, approver_id)
        if assignees_with_priority:
            for assignee_info in assignees_with_priority:
                approver = HumanApprover(
                    user_id=assignee_info["user_id"],
                    request_id=request_id,
                    status="notified",
                    decision_made_at=now.isoformat(),
                    is_primary=assignee_info.get("is_primary", False),
                    approver_id=assignee_info.get("approver_id"),
                )
                self.approver_repo.create(approver)
        elif assignees:
            # Legacy: simple list of user IDs without priority info
            for assignee in assignees:
                approver = HumanApprover(
                    user_id=assignee, request_id=request_id, status="notified", decision_made_at=now.isoformat()
                )
                self.approver_repo.create(approver)

        # Log audit entry
        self.audit_service.log_event(
            request_id=request_id,
            company_id=company_id,
            actor="system",
            event_type=EventType.CREATED,
            details={
                "project_id": project_id,
                "urgency": urgency,
                "assignees": assignees or [],
                "expires_at": expires_at,
                "reminder_at": reminder_at,
                "escalate_at": escalate_at,
                "fallback_approver": fallback_approver,
                "policy_id": policy_id,
                "title": title,
                "description": description,
            },
            project_id=project_id,
        )

        return created_request

    def get_decision_request(
        self, request_id: str, company_id: str, include_history: bool = False, include_approvers: bool = False
    ) -> dict[str, Any]:
        """
        Get decision request with optional history and approvers.

        Args:
            request_id: Decision request ID
            company_id: Company ID (for multi-tenancy)
            include_history: Include audit trail
            include_approvers: Include approver list

        Returns:
            Dict with request and optional history/approvers

        Raises:
            NotFoundError: If request not found
            ForbiddenError: If cross-tenant access attempted
        """
        # Get request (multi-tenancy filtered)
        request = self.request_repo.get(request_id, company_id)

        result = {"request": request}

        # Optionally include audit history
        if include_history:
            history = self.audit_repo.get_by_request(request_id, company_id)
            result["history"] = history

        # Optionally include approvers
        if include_approvers:
            approvers = self.approver_repo.get_by_request(request_id)
            result["approvers"] = approvers

        return result

    def query_by_project(
        self, project_id: str, company_id: str, limit: int = 100, cursor: str | None = None
    ) -> dict[str, Any]:
        """
        Query decision requests by project (multi-tenancy filtered).

        Args:
            project_id: Project ID
            company_id: Company ID (for multi-tenancy)
            limit: Maximum number of results
            cursor: Pagination cursor

        Returns:
            Dict with items and optional next_cursor
        """
        return self.request_repo.query_by_project(project_id, company_id, limit, cursor)

    def _validate_payload(
        self,
        context_payload: dict[str, Any],
        title: str | None,
        description: str | None,
        metadata: dict[str, Any] | None,
    ) -> None:
        """
        Validate request payload against size limits.

        Raises:
            ValidationError: If validation fails
        """
        # Validate context_payload size
        import json

        payload_size = len(json.dumps(context_payload).encode("utf-8"))
        if payload_size > MAX_CONTEXT_PAYLOAD_SIZE:
            raise ValidationError(
                f"context_payload exceeds {MAX_CONTEXT_PAYLOAD_SIZE} bytes (got {payload_size} bytes)"
            )

        # Validate title length
        if title and len(title) > MAX_TITLE_LENGTH:
            raise ValidationError(f"title exceeds {MAX_TITLE_LENGTH} characters (got {len(title)} characters)")

        # Validate description length
        if description and len(description) > MAX_DESCRIPTION_LENGTH:
            raise ValidationError(
                f"description exceeds {MAX_DESCRIPTION_LENGTH} characters (got {len(description)} characters)"
            )

        # Validate metadata pairs
        if metadata and len(metadata) > MAX_METADATA_PAIRS:
            raise ValidationError(f"metadata exceeds {MAX_METADATA_PAIRS} pairs (got {len(metadata)} pairs)")
