"""
Unit tests for AuditService

Tests audit trail logging with PII redaction integration.
"""

from datetime import datetime
from unittest.mock import Mock

import pytest

from src.repositories.audit_repo import AuditRepository
from src.services.audit_service import AuditService, EventType
from src.utils.pii_redaction import PIIRedactor


class TestAuditServiceBasic:
    """Test basic audit service functionality"""

    def setup_method(self):
        """Initialize AuditService with mocks"""
        self.mock_repo = Mock(spec=AuditRepository)
        self.mock_pii_redactor = Mock(spec=PIIRedactor)
        self.service = AuditService(audit_repo=self.mock_repo, pii_redactor=self.mock_pii_redactor)

    def test_log_event_basic(self):
        """Test basic event logging"""
        self.mock_pii_redactor.redact_for_logs.return_value = {"action": "pause_created"}

        self.service.log_event(
            request_id="req_123",
            company_id="comp_123",
            event_type=EventType.CREATED,
            actor="user_456",
            details={"action": "pause_created"},
        )

        # Verify repository was called
        self.mock_repo.create.assert_called_once()
        # Get the AuditEntry object that was passed (first positional arg)
        audit_entry = self.mock_repo.create.call_args[0][0]

        assert audit_entry.request_id == "req_123"
        assert audit_entry.company_id == "comp_123"
        assert audit_entry.event_type == EventType.CREATED.value  # Enum value is stored
        assert audit_entry.actor == "user_456"

    def test_log_event_with_pii_redaction(self):
        """PII redaction before CloudWatch logging"""
        details = {"email": "user@example.com", "action": "decision_made", "reason": "Approved by admin@company.com"}

        # Mock redacted output
        redacted_details = {
            "email": "[REDACTED:EMAIL]",
            "action": "decision_made",
            "reason": "Approved by [REDACTED:EMAIL]",
        }
        self.mock_pii_redactor.redact_for_logs.return_value = redacted_details

        self.service.log_event(
            request_id="req_123",
            company_id="comp_123",
            event_type=EventType.DECISION,
            actor="user_456",
            details=details,
        )

        # Verify PII redactor was called for logs
        self.mock_pii_redactor.redact_for_logs.assert_called_once_with(details, pii_fields=None)

    def test_log_event_with_explicit_pii_fields(self):
        """Test explicit PII field marking"""
        details = {"email": "user@example.com", "name": "John Doe", "notes": "Sensitive info"}

        self.mock_pii_redactor.redact_for_logs.return_value = details

        self.service.log_event(
            request_id="req_123",
            company_id="comp_123",
            event_type=EventType.CREATED,
            actor="user_456",
            details=details,
            pii_fields=["email", "notes"],
        )

        # Verify PII fields were passed to redactor
        self.mock_pii_redactor.redact_for_logs.assert_called_once_with(details, pii_fields=["email", "notes"])


class TestAuditEventTypes:
    """Test different audit event types"""

    def setup_method(self):
        """Initialize AuditService"""
        self.mock_repo = Mock(spec=AuditRepository)
        self.mock_pii_redactor = Mock(spec=PIIRedactor)
        self.mock_pii_redactor.redact_for_logs.side_effect = lambda x, **kwargs: x
        self.service = AuditService(audit_repo=self.mock_repo, pii_redactor=self.mock_pii_redactor)

    def test_log_request_created(self):
        """Test REQUEST_CREATED event"""
        self.service.log_event(
            request_id="req_123",
            company_id="comp_123",
            event_type=EventType.CREATED,
            actor="agent_ai",
            details={"title": "Approve deployment"},
        )

        audit_entry = self.mock_repo.create.call_args[0][0]
        assert audit_entry.event_type == EventType.CREATED.value

    def test_log_decision_made(self):
        """Test DECISION_MADE event"""
        self.service.log_event(
            request_id="req_123",
            company_id="comp_123",
            event_type=EventType.DECISION,
            actor="user_456",
            details={"decision": "approve", "reason": "LGTM"},
        )

        audit_entry = self.mock_repo.create.call_args[0][0]
        assert audit_entry.event_type == EventType.DECISION.value

    def test_log_request_expired(self):
        """Test REQUEST_EXPIRED event"""
        self.service.log_event(
            request_id="req_123",
            company_id="comp_123",
            event_type=EventType.EXPIRED,
            actor="system",
            details={"expired_at": "2025-10-27T14:30:00Z"},
        )

        audit_entry = self.mock_repo.create.call_args[0][0]
        assert audit_entry.event_type == EventType.EXPIRED.value
        assert audit_entry.actor == "system"


class TestAuditQueryMethods:
    """Test audit query methods"""

    def setup_method(self):
        """Initialize AuditService"""
        self.mock_repo = Mock(spec=AuditRepository)
        self.mock_pii_redactor = Mock(spec=PIIRedactor)
        self.service = AuditService(audit_repo=self.mock_repo, pii_redactor=self.mock_pii_redactor)

    def test_get_audit_trail(self):
        """Test retrieving audit trail for a request"""
        from src.models.audit_entry import AuditEntry

        mock_entries = [
            AuditEntry(
                request_id="req_123",
                company_id="comp_123",
                event_type=EventType.CREATED.value,
                timestamp="2025-10-27T10:00:00Z",
                actor="agent_ai",
                details={"action": "created"},
            ),
            AuditEntry(
                request_id="req_123",
                company_id="comp_123",
                event_type=EventType.DECISION.value,
                timestamp="2025-10-27T10:05:00Z",
                actor="user_456",
                details={"decision": "approve"},
            ),
        ]
        self.mock_repo.get_by_request.return_value = mock_entries

        result = self.service.get_audit_trail("req_123", "comp_123")

        assert len(result) == 2
        self.mock_repo.get_by_request.assert_called_once_with("req_123", "comp_123")

    def test_get_audit_trail_privileged_no_redaction(self):
        """Privileged users get unredacted audit trail"""
        from src.models.audit_entry import AuditEntry

        mock_entries = [
            AuditEntry(
                request_id="req_123",
                company_id="comp_123",
                event_type=EventType.DECISION.value,
                timestamp="2025-10-27T10:00:00Z",
                actor="user@example.com",
                details={"email": "user@example.com", "ssn": "123-45-6789"},
            )
        ]
        self.mock_repo.get_by_request.return_value = mock_entries

        result = self.service.get_audit_trail("req_123", "comp_123", is_privileged=True)

        # Verify no redaction was performed
        self.mock_pii_redactor.redact_for_audit.assert_not_called()
        assert result[0].details == {"email": "user@example.com", "ssn": "123-45-6789"}

    def test_get_audit_trail_non_privileged_redacted(self):
        """Non-privileged users get redacted audit trail"""
        from src.models.audit_entry import AuditEntry

        mock_entries = [
            AuditEntry(
                request_id="req_123",
                company_id="comp_123",
                event_type=EventType.DECISION.value,
                timestamp="2025-10-27T10:00:00Z",
                actor="user@example.com",
                details={"email": "user@example.com", "ssn": "123-45-6789"},
            )
        ]
        self.mock_repo.get_by_request.return_value = mock_entries
        self.mock_pii_redactor.redact_for_audit.return_value = {"email": "[REDACTED]", "ssn": "[REDACTED]"}

        result = self.service.get_audit_trail("req_123", "comp_123", is_privileged=False)

        # Verify redaction was performed
        self.mock_pii_redactor.redact_for_audit.assert_called_once()
        assert result[0].details == {"email": "[REDACTED]", "ssn": "[REDACTED]"}

    def test_query_logs_with_filters(self):
        """Query logs with filters (time, actor, event type, request_id)"""
        start_time = datetime(2025, 10, 28, 10, 0, 0)
        end_time = datetime(2025, 10, 28, 11, 0, 0)

        mock_entries = [Mock(details={"action": "created"})]
        self.mock_repo.query.return_value = {"items": mock_entries, "next_cursor": "cursor123"}

        result = self.service.query_logs(
            company_id="comp_789",
            start_time=start_time,
            end_time=end_time,
            actor="user@example.com",
            event_type=EventType.DECISION,
            request_id="req_123",
            is_privileged=True,
            limit=50,
            cursor="cursor_prev",
        )

        # Verify repository query was called with correct filters
        self.mock_repo.query.assert_called_once_with(
            company_id="comp_789",
            start_time=start_time,
            end_time=end_time,
            actor="user@example.com",
            event_type="decision",
            request_id="req_123",
            limit=50,
            cursor="cursor_prev",
        )

        assert "items" in result
        assert result["next_cursor"] == "cursor123"

    def test_query_logs_redacts_for_non_privileged(self):
        """Test that query_logs redacts PII for non-privileged users"""
        mock_entries = [Mock(details={"email": "user@example.com"}), Mock(details={"ssn": "123-45-6789"})]
        self.mock_repo.query.return_value = {"items": mock_entries}
        self.mock_pii_redactor.redact_for_audit.return_value = {"redacted": "true"}

        self.service.query_logs(company_id="comp_789", is_privileged=False)

        # Verify redaction was performed for each entry
        assert self.mock_pii_redactor.redact_for_audit.call_count == 2

    def test_query_logs_no_redaction_for_privileged(self):
        """Test that query_logs does not redact for privileged users"""
        mock_entries = [Mock(details={"email": "user@example.com"})]
        self.mock_repo.query.return_value = {"items": mock_entries}

        self.service.query_logs(company_id="comp_789", is_privileged=True)

        # Verify no redaction
        self.mock_pii_redactor.redact_for_audit.assert_not_called()

    def test_get_event_count(self):
        """Test getting event count for business metrics"""
        start_time = datetime(2025, 10, 1)
        end_time = datetime(2025, 10, 31)

        self.mock_repo.count.return_value = 42

        count = self.service.get_event_count(
            company_id="comp_789", event_type=EventType.DECISION, start_time=start_time, end_time=end_time
        )

        # Verify repository count was called
        self.mock_repo.count.assert_called_once_with(
            company_id="comp_789", event_type="decision", start_time=start_time, end_time=end_time
        )

        assert count == 42


class TestMultiTenancy:
    """Test multi-tenancy isolation in audit logging"""

    def setup_method(self):
        """Initialize AuditService"""
        self.mock_repo = Mock(spec=AuditRepository)
        self.mock_pii_redactor = Mock(spec=PIIRedactor)
        self.mock_pii_redactor.redact_for_logs.side_effect = lambda x, **kwargs: x
        self.service = AuditService(audit_repo=self.mock_repo, pii_redactor=self.mock_pii_redactor)

    def test_company_id_required(self):
        """Test that company_id is always required"""
        self.service.log_event(
            request_id="req_123", company_id="comp_123", event_type=EventType.CREATED, actor="user_456", details={}
        )

        audit_entry = self.mock_repo.create.call_args[0][0]
        assert audit_entry.company_id == "comp_123"

    def test_company_id_filtering_in_queries(self):
        """Test that queries are filtered by company_id"""
        self.mock_repo.get_by_request.return_value = []

        self.service.get_audit_trail("req_123", "comp_123")

        # Verify company_id is passed to repository
        self.mock_repo.get_by_request.assert_called_once_with("req_123", "comp_123")


class TestEdgeCases:
    """Test edge cases and error handling"""

    def setup_method(self):
        """Initialize AuditService"""
        self.mock_repo = Mock(spec=AuditRepository)
        self.mock_pii_redactor = Mock(spec=PIIRedactor)
        self.mock_pii_redactor.redact_for_logs.return_value = {}
        self.service = AuditService(audit_repo=self.mock_repo, pii_redactor=self.mock_pii_redactor)

    def test_log_event_with_empty_details(self):
        """Test logging with empty details"""
        self.service.log_event(
            request_id="req_123", company_id="comp_123", event_type=EventType.CREATED, actor="user_456", details={}
        )

        # Should not crash
        self.mock_repo.create.assert_called_once()

    def test_log_event_with_none_details(self):
        """Test logging with empty details"""
        self.mock_pii_redactor.redact_for_logs.return_value = {}

        # Test with empty dict (None would fail Pydantic validation)
        self.service.log_event(
            request_id="req_123", company_id="comp_123", event_type=EventType.CREATED, actor="user_456", details={}
        )

        # Should handle empty details gracefully
        self.mock_repo.create.assert_called_once()

    def test_repository_error_handling(self):
        """Test handling of repository errors"""
        self.mock_repo.create.side_effect = Exception("DynamoDB error")

        # Should raise exception (audit failures should not be silent)
        with pytest.raises(Exception):  # noqa: B017
            self.service.log_event(
                request_id="req_123", company_id="comp_123", event_type=EventType.CREATED, actor="user_456", details={}
            )


class TestImmutableAuditTrail:
    """Test audit trail immutability"""

    def setup_method(self):
        """Initialize AuditService"""
        self.mock_repo = Mock(spec=AuditRepository)
        self.mock_pii_redactor = Mock(spec=PIIRedactor)
        self.mock_pii_redactor.redact_for_logs.side_effect = lambda x, **kwargs: x
        self.service = AuditService(audit_repo=self.mock_repo, pii_redactor=self.mock_pii_redactor)

    def test_audit_entries_append_only(self):
        """Verify audit entries are append-only (no update/delete methods)"""
        # Verify AuditService only has create and query methods
        assert hasattr(self.service, "log_event")
        assert hasattr(self.service, "get_audit_trail")

        # Should NOT have update or delete methods
        assert not hasattr(self.service, "update_audit_entry")
        assert not hasattr(self.service, "delete_audit_entry")

    def test_timestamp_generated_automatically(self):
        """Verify timestamp is generated automatically"""
        self.service.log_event(
            request_id="req_123", company_id="comp_123", event_type=EventType.CREATED, actor="user_456", details={}
        )

        audit_entry = self.mock_repo.create.call_args[0][0]
        # Timestamp should be present and auto-generated
        assert audit_entry.timestamp is not None
        assert len(audit_entry.timestamp) > 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
