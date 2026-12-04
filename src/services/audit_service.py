"""
Audit Service

Provides immutable audit trail logging for all decision events.
Integrates PII redaction for CloudWatch logs and audit trail queries.

- AuditService.log_event (immutable append, PII redaction)
- Use PIIRedactor.redact_for_logs before CloudWatch logging
- AuditService.query_logs (filter by time, actor, event type, request_id)
- log_notification_sent for unified notification audit logging

Comprehensive audit trail
PII redaction in logs
"""

import logging
from datetime import datetime
from enum import Enum
from typing import Any

from src.models.audit_entry import AuditEntry
from src.repositories.audit_repo import AuditRepository
from src.utils.observability import get_metrics_service
from src.utils.pii_redaction import PIIRedactor

logger = logging.getLogger(__name__)


class EventType(str, Enum):
    """Audit event types."""

    CREATED = "created"
    DECISION = "decision"
    DISSENTING_COMMENT = "dissenting_comment"
    NOTIFICATION_SENT = "notification_sent"
    EXPIRED = "expired"
    REMINDER_SENT = "reminder_sent"
    ESCALATED = "escalated"
    AUTO_DECISION = "auto_decision"
    # Approver Types & Escalation
    CANCELLED = "cancelled"  # Request cancelled by admin
    DELIVERY_RETRY = "delivery_retry"  # Admin retried delivery
    FAILED = "failed"  # Request failed (undeliverable)


class AuditService:
    """
    Service for managing immutable audit trail.

    Features:
    - Append-only audit logging
    - PII redaction for CloudWatch logs
    - Partial masking for non-privileged audit views
    - Filtering and pagination for audit queries
    """

    def __init__(self, audit_repo: AuditRepository | None = None, pii_redactor: PIIRedactor | None = None):
        """
        Initialize AuditService.

        Args:
            audit_repo: Repository for audit entries (default: creates new instance)
            pii_redactor: PII redaction utility (default: creates new instance)
        """
        self.audit_repo = audit_repo or AuditRepository()
        self.pii_redactor = pii_redactor or PIIRedactor()
        self.metrics = get_metrics_service()

    def log_event(
        self,
        request_id: str,
        company_id: str,
        event_type: EventType,
        actor: str,
        details: dict[str, Any],
        pii_fields: list[str] | None = None,
        project_id: str | None = None,
    ) -> AuditEntry:
        """
        Log an immutable audit event.

        Redacts PII before CloudWatch logging.
        Added project_id for project-level filtering.

        Args:
            request_id: Decision request ID
            company_id: Company ID for multi-tenancy
            event_type: Type of event
            actor: Actor who triggered the event (user ID, email, or "system")
            details: Event details (will be redacted for logs)
            pii_fields: Optional list of field names containing PII
            project_id: Optional project ID for project-level filtering

        Returns:
            Created AuditEntry

        Example:
            audit_service.log_event(
                request_id="req-123",
                company_id="comp-456",
                event_type=EventType.DECISION,
                actor="user@example.com",
                details={
                    "decision": "approved",
                    "comment": "Looks good",
                    "context": {"email": "contact@example.com"}
                },
                pii_fields=["context.email"],
                project_id="proj-789"  # project-level filtering
            )
        """
        try:
            # Create audit entry (unredacted in DynamoDB - encrypted at rest)
            entry = AuditEntry(
                request_id=request_id,
                company_id=company_id,
                project_id=project_id,  # project-level filtering
                event_type=event_type.value,
                actor=actor,
                details=details,
                timestamp=datetime.utcnow().isoformat(),
            )

            # Persist to DynamoDB (encrypted at rest via KMS)
            self.audit_repo.create(entry)

            # Redact PII for CloudWatch logging
            redacted_details = self.pii_redactor.redact_for_logs(details, pii_fields=pii_fields)

            # Log to CloudWatch with PII redacted
            logger.info(
                "Audit event logged",
                extra={
                    "request_id": request_id,
                    "company_id": company_id,
                    "project_id": project_id,  # project-level filtering
                    "event_type": event_type.value,
                    "actor": actor,
                    "details": redacted_details,  # PII redacted
                },
            )

            return entry

        except Exception as e:
            logger.error(
                f"Failed to log audit event: {e}",
                extra={"request_id": request_id, "event_type": event_type.value, "error": str(e)},
            )
            raise

    def get_audit_trail(self, request_id: str, company_id: str, is_privileged: bool = False) -> list[AuditEntry]:
        """
        Get complete audit trail for a request.

        Args:
            request_id: Decision request ID
            company_id: Company ID for multi-tenancy isolation
            is_privileged: If True, return full unmasked details (admin role required)

        Returns:
            List of audit entries (PII redacted if not privileged)
        """
        entries = self.audit_repo.get_by_request(request_id, company_id)

        # Redact PII for non-privileged views
        if not is_privileged:
            for entry in entries:
                entry.details = self.pii_redactor.redact_for_audit(entry.details)

        return entries

    def query_logs(
        self,
        company_id: str,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        actor: str | None = None,
        event_type: EventType | None = None,
        request_id: str | None = None,
        is_privileged: bool = False,
        limit: int = 100,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """
        Query audit logs with filters and pagination.

        Filter by time, actor, event type, request_id.
        Redact PII for non-privileged views.

        Args:
            company_id: Company ID for multi-tenancy isolation
            start_time: Filter events after this time
            end_time: Filter events before this time
            actor: Filter by actor
            event_type: Filter by event type
            request_id: Filter by request ID
            is_privileged: If True, return full unmasked details (admin role required)
            limit: Maximum number of results (default: 100)
            cursor: Pagination cursor

        Returns:
            Dict with:
                - items: List[AuditEntry] (PII redacted if not privileged)
                - next_cursor: Optional[str] for pagination
        """
        # Query audit repository with filters
        result = self.audit_repo.query(
            company_id=company_id,
            start_time=start_time,
            end_time=end_time,
            actor=actor,
            event_type=event_type.value if event_type else None,
            request_id=request_id,
            limit=limit,
            cursor=cursor,
        )

        entries = result["items"]

        # Redact PII for non-privileged views
        if not is_privileged:
            for entry in entries:
                entry.details = self.pii_redactor.redact_for_audit(entry.details)

        return {"items": entries, "next_cursor": result.get("next_cursor")}

    def get_event_count(
        self,
        company_id: str,
        event_type: EventType,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
    ) -> int:
        """
        Get count of events for a company.

        Useful for business metrics calculations.

        Args:
            company_id: Company ID
            event_type: Event type to count
            start_time: Count events after this time
            end_time: Count events before this time

        Returns:
            Count of matching events
        """
        return self.audit_repo.count(
            company_id=company_id, event_type=event_type.value, start_time=start_time, end_time=end_time
        )

    def log_notification_sent(
        self,
        request_id: str,
        company_id: str,
        project_id: str,
        channel: str,
        recipient: str,
        status: str,
        response_code: int | None = None,
        latency_ms: int | None = None,
        error_message: str | None = None,
    ) -> AuditEntry:
        """
        Log a notification_sent audit event.

        This unified logging method is called by all notification connectors
        (email, Slack, webhook) to record delivery attempts in a consistent format.

        Args:
            request_id: Decision request ID
            company_id: Company ID for multi-tenancy
            project_id: Project ID for project-level filtering
            channel: Notification channel ("email" | "slack" | "webhook")
            recipient: Recipient identifier (email address, Slack channel/user ID, webhook URL)
            status: Delivery status ("sent" | "failed")
            response_code: HTTP response code (for webhooks) or None
            latency_ms: Delivery latency in milliseconds
            error_message: Error message if delivery failed

        Returns:
            Created AuditEntry

        Example:
            # Email notification
            audit_service.log_notification_sent(
                request_id="req-123",
                company_id="comp-456",
                project_id="proj-789",
                channel="email",
                recipient="user@example.com",
                status="sent",
                latency_ms=234
            )

            # Webhook notification
            audit_service.log_notification_sent(
                request_id="req-123",
                company_id="comp-456",
                project_id="proj-789",
                channel="webhook",
                recipient="https://hooks.example.com/lassare",
                status="sent",
                response_code=200,
                latency_ms=567
            )

            # Failed Slack notification
            audit_service.log_notification_sent(
                request_id="req-123",
                company_id="comp-456",
                project_id="proj-789",
                channel="slack",
                recipient="C1234567890",
                status="failed",
                error_message="channel_not_found"
            )
        """
        # Build details dict with all notification-specific fields
        details: dict[str, Any] = {
            "channel": channel,
            "recipient": recipient,
            "status": status,
        }

        if response_code is not None:
            details["response_code"] = response_code

        if latency_ms is not None:
            details["latency_ms"] = latency_ms

        if error_message:
            details["error_message"] = error_message

        # Log using the standard log_event method
        return self.log_event(
            request_id=request_id,
            company_id=company_id,
            event_type=EventType.NOTIFICATION_SENT,
            actor="system",  # Notifications are sent by the system
            details=details,
            pii_fields=["recipient"] if channel == "email" else None,  # Redact email addresses
            project_id=project_id,
        )

    def get_notification_audit_trail(
        self,
        project_id: str,
        company_id: str,
        channel: str | None = None,
        status: str | None = None,
        limit: int = 100,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """
        Get notification audit trail for a project.

        Used by Portal to display notification delivery logs.

        Args:
            project_id: Project ID to query notifications for
            company_id: Company ID for multi-tenancy isolation
            channel: Optional filter by channel type ("email" | "slack" | "webhook")
            status: Optional filter by delivery status ("sent" | "failed")
            limit: Maximum number of results (default: 100)
            cursor: Pagination cursor

        Returns:
            Dict with:
                - items: List[AuditEntry] notification_sent events
                - next_cursor: Optional[str] for pagination
        """
        # Query all notification_sent events for this project
        result = self.audit_repo.query_by_project(
            project_id=project_id,
            company_id=company_id,
            event_type=EventType.NOTIFICATION_SENT.value,
            limit=limit,
            cursor=cursor,
        )

        entries = result["items"]

        # Apply in-memory filters if specified
        if channel:
            entries = [e for e in entries if e.details.get("channel") == channel]

        if status:
            entries = [e for e in entries if e.details.get("status") == status]

        return {"items": entries, "next_cursor": result.get("next_cursor")}


def create_audit_service() -> AuditService:
    """Factory function to create AuditService instance."""
    return AuditService()
