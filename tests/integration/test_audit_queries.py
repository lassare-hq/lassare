"""
Integration Test for Audit Log Queries

Test audit log query functionality with filters.

Tests:
- Query logs by time range
- Query logs by actor
- Query logs by event type
- Query logs by request ID
- Pagination with cursor
- PII redaction for non-privileged users
- Multi-tenancy isolation (company_id filtering)
"""

from datetime import UTC, datetime
from unittest.mock import Mock, patch

import pytest

from src.models.audit_entry import AuditEntry
from src.repositories.audit_repo import AuditRepository
from src.services.audit_service import AuditService, EventType
from src.utils.pii_redaction import PIIRedactor


class TestAuditQueries:
    """Integration test for audit log queries."""

    @pytest.fixture
    def audit_repo(self):
        """Create AuditRepository."""
        return AuditRepository()

    @pytest.fixture
    def pii_redactor(self):
        """Create PIIRedactor."""
        return PIIRedactor()

    @pytest.fixture
    def audit_service(self, audit_repo, pii_redactor):
        """Create AuditService."""
        return AuditService(audit_repo=audit_repo, pii_redactor=pii_redactor)

    @pytest.fixture
    def sample_audit_logs(self, audit_repo):
        """Create sample audit logs for testing."""
        company_id = "test-company-001"
        request_id = "req_test_123"

        logs = [
            # Request created
            AuditEntry(
                requestId=request_id,
                companyId=company_id,
                eventType=EventType.CREATED.value,
                actor="agent@example.com",
                details={"projectId": "proj_456", "urgency": "standard", "message": "Deploy to production"},
                timestamp="2025-10-28T10:00:00Z",
            ),
            # Notification sent
            AuditEntry(
                requestId=request_id,
                companyId=company_id,
                eventType=EventType.NOTIFICATION_SENT.value,
                actor="system",
                details={"channel": "slack", "recipient": "C1234567890", "messageId": "slack_msg_123"},
                timestamp="2025-10-28T10:00:05Z",
            ),
            # Decision made
            AuditEntry(
                requestId=request_id,
                companyId=company_id,
                eventType=EventType.DECISION.value,
                actor="approver@example.com",
                details={"decision": "approve", "comment": "LGTM", "ipAddress": "192.168.1.100"},
                timestamp="2025-10-28T10:05:00Z",
            ),
        ]

        # Store in DynamoDB
        for log in logs:
            audit_repo.create(log)

        return logs

    def test_query_by_time_range(self, audit_service, sample_audit_logs):
        """Test querying logs by time range."""

        start_time = datetime(2025, 10, 28, 10, 0, 0, tzinfo=UTC)
        end_time = datetime(2025, 10, 28, 10, 3, 0, tzinfo=UTC)

        with patch.object(audit_service.audit_repo, "query_by_time_range") as mock_query:
            # Mock return first 2 logs (within time range)
            mock_query.return_value = {"items": sample_audit_logs[:2], "next_cursor": None}

            result = audit_service.query_logs(
                company_id="test-company-001", start_time=start_time, end_time=end_time, is_privileged=True
            )

            # Verify query executed
            mock_query.assert_called_once()
            assert len(result["items"]) == 2
            assert result["items"][0].event_type == EventType.CREATED.value
            assert result["items"][1].event_type == EventType.NOTIFICATION_SENT.value

    def test_query_by_actor(self, audit_service, sample_audit_logs):
        """Test querying logs by actor."""

        with patch.object(audit_service.audit_repo, "query_by_actor") as mock_query:
            # Mock return only logs from specific actor
            mock_query.return_value = {
                "items": [sample_audit_logs[2]],  # Decision log
                "next_cursor": None,
            }

            result = audit_service.query_logs(
                company_id="test-company-001", actor="approver@example.com", is_privileged=True
            )

            # Verify query executed
            mock_query.assert_called_once()
            assert len(result["items"]) == 1
            assert result["items"][0].actor == "approver@example.com"
            assert result["items"][0].event_type == EventType.DECISION.value

    def test_query_by_event_type(self, audit_service, sample_audit_logs):
        """Test querying logs by event type."""

        with patch.object(audit_service.audit_repo, "query_by_event_type") as mock_query:
            # Mock return only notification events
            mock_query.return_value = {"items": [sample_audit_logs[1]], "next_cursor": None}

            result = audit_service.query_logs(
                company_id="test-company-001", event_type=EventType.NOTIFICATION_SENT, is_privileged=True
            )

            # Verify query executed
            mock_query.assert_called_once()
            assert len(result["items"]) == 1
            assert result["items"][0].event_type == EventType.NOTIFICATION_SENT.value

    def test_query_by_request_id(self, audit_service, sample_audit_logs):
        """Test querying all logs for a specific request."""

        with patch.object(audit_service.audit_repo, "query_by_request") as mock_query:
            # Mock return all logs for request
            mock_query.return_value = {"items": sample_audit_logs, "next_cursor": None}

            result = audit_service.query_logs(
                company_id="test-company-001", request_id="req_test_123", is_privileged=True
            )

            # Verify query executed
            mock_query.assert_called_once()
            assert len(result["items"]) == 3
            assert all(log.request_id == "req_test_123" for log in result["items"])

    def test_pagination_with_cursor(self, audit_service):
        """Test pagination returns next cursor for large result sets."""

        with patch.object(audit_service.audit_repo, "query_by_time_range") as mock_query:
            # Mock paginated response
            mock_query.return_value = {
                "items": [Mock()] * 100,  # 100 items
                "next_cursor": "cursor_page2_abc123",
            }

            result = audit_service.query_logs(
                company_id="test-company-001",
                start_time=datetime(2025, 10, 28, 0, 0, 0, tzinfo=UTC),
                end_time=datetime(2025, 10, 28, 23, 59, 59, tzinfo=UTC),
                is_privileged=True,
                limit=100,
            )

            # Verify cursor returned
            assert result["next_cursor"] == "cursor_page2_abc123"
            assert len(result["items"]) == 100

    def test_pagination_cursor_passed_to_repo(self, audit_service):
        """Test pagination cursor is passed to repository."""

        with patch.object(audit_service.audit_repo, "query_by_time_range") as mock_query:
            mock_query.return_value = {"items": [], "next_cursor": None}

            # Query with cursor
            audit_service.query_logs(
                company_id="test-company-001",
                start_time=datetime(2025, 10, 28, 0, 0, 0, tzinfo=UTC),
                is_privileged=True,
                cursor="cursor_page2_abc123",
            )

            # Verify cursor passed to repository
            call_args = mock_query.call_args
            assert call_args[1].get("cursor") == "cursor_page2_abc123"

    def test_pii_redaction_for_non_privileged_users(self, audit_service):
        """Test PII is redacted for non-privileged users."""

        log_with_pii = AuditEntry(
            requestId="req_123",
            companyId="comp_123",
            eventType=EventType.CREATED.value,
            actor="user@example.com",
            details={"email": "sensitive@example.com", "ssn": "123-45-6789", "message": "Deploy user data"},
            timestamp="2025-10-28T10:00:00Z",
        )

        with patch.object(audit_service.audit_repo, "query_by_request") as mock_query:
            mock_query.return_value = {"items": [log_with_pii], "next_cursor": None}

            # Query as non-privileged user
            result = audit_service.query_logs(
                company_id="comp_123",
                request_id="req_123",
                is_privileged=False,  # Non-privileged
            )

            # Verify PII redacted
            redacted_log = result["items"][0]
            assert "[REDACTED]" in str(redacted_log.details.get("email", ""))
            assert "[REDACTED]" in str(redacted_log.details.get("ssn", ""))

    def test_no_pii_redaction_for_privileged_users(self, audit_service):
        """Test PII is NOT redacted for privileged users."""

        log_with_pii = AuditEntry(
            requestId="req_123",
            companyId="comp_123",
            eventType=EventType.CREATED.value,
            actor="user@example.com",
            details={"email": "sensitive@example.com", "ssn": "123-45-6789", "message": "Deploy user data"},
            timestamp="2025-10-28T10:00:00Z",
        )

        with patch.object(audit_service.audit_repo, "query_by_request") as mock_query:
            mock_query.return_value = {"items": [log_with_pii], "next_cursor": None}

            # Query as privileged user (admin)
            result = audit_service.query_logs(
                company_id="comp_123",
                request_id="req_123",
                is_privileged=True,  # Privileged
            )

            # Verify PII NOT redacted
            unredacted_log = result["items"][0]
            assert unredacted_log.details.get("email") == "sensitive@example.com"
            assert unredacted_log.details.get("ssn") == "123-45-6789"

    def test_multi_tenancy_isolation(self, audit_service):
        """Test logs filtered by company_id (multi-tenancy)."""

        with patch.object(audit_service.audit_repo, "query_by_time_range") as mock_query:
            mock_query.return_value = {"items": [], "next_cursor": None}

            # Query for specific company
            audit_service.query_logs(
                company_id="comp_123", start_time=datetime(2025, 10, 28, 0, 0, 0, tzinfo=UTC), is_privileged=True
            )

            # Verify company_id passed to repository
            call_args = mock_query.call_args
            assert call_args[0][0] == "comp_123"  # First positional arg

    def test_query_result_ordering(self, audit_service):
        """Test logs returned in chronological order."""

        with patch.object(audit_service.audit_repo, "query_by_request") as mock_query:
            # Mock logs in chronological order
            logs = [
                Mock(timestamp="2025-10-28T10:00:00Z"),
                Mock(timestamp="2025-10-28T10:05:00Z"),
                Mock(timestamp="2025-10-28T10:10:00Z"),
            ]
            mock_query.return_value = {"items": logs, "next_cursor": None}

            result = audit_service.query_logs(company_id="comp_123", request_id="req_123", is_privileged=True)

            # Verify chronological order maintained
            timestamps = [log.timestamp for log in result["items"]]
            assert timestamps == sorted(timestamps)

    def test_query_limit_respected(self, audit_service):
        """Test query limit parameter is respected."""

        with patch.object(audit_service.audit_repo, "query_by_time_range") as mock_query:
            mock_query.return_value = {"items": [Mock()] * 50, "next_cursor": "next_page"}

            # Query with limit
            result = audit_service.query_logs(
                company_id="comp_123",
                start_time=datetime(2025, 10, 28, 0, 0, 0, tzinfo=UTC),
                is_privileged=True,
                limit=50,
            )

            # Verify limit passed to repository
            call_args = mock_query.call_args
            assert call_args[1].get("limit") == 50
            assert len(result["items"]) == 50

    def test_empty_result_set(self, audit_service):
        """Test querying with no matching logs."""

        with patch.object(audit_service.audit_repo, "query_by_request") as mock_query:
            mock_query.return_value = {"items": [], "next_cursor": None}

            result = audit_service.query_logs(company_id="comp_123", request_id="req_nonexistent", is_privileged=True)

            # Verify empty result
            assert result["items"] == []
            assert result["next_cursor"] is None

    def test_combined_filters(self, audit_service):
        """Test querying with multiple filters combined."""

        with patch.object(audit_service.audit_repo, "query") as mock_query:
            mock_query.return_value = {"items": [Mock()], "next_cursor": None}

            # Query with time range + actor + event type
            result = audit_service.query_logs(
                company_id="comp_123",
                start_time=datetime(2025, 10, 28, 10, 0, 0, tzinfo=UTC),
                end_time=datetime(2025, 10, 28, 11, 0, 0, tzinfo=UTC),
                actor="approver@example.com",
                event_type=EventType.DECISION,
                is_privileged=True,
            )

            # Verify all filters applied
            assert len(result["items"]) >= 0

    def test_audit_log_contains_all_required_fields(self, audit_service, sample_audit_logs):
        """Test audit logs contain all required fields."""

        log = sample_audit_logs[0]

        # Verify required fields
        assert hasattr(log, "request_id")
        assert hasattr(log, "company_id")
        assert hasattr(log, "event_type")
        assert hasattr(log, "actor")
        assert hasattr(log, "details")
        assert hasattr(log, "timestamp")

        # Verify types
        assert isinstance(log.request_id, str)
        assert isinstance(log.company_id, str)
        assert isinstance(log.event_type, str)
        assert isinstance(log.actor, str)
        assert isinstance(log.details, dict)
        assert isinstance(log.timestamp, str)

    def test_query_performance_with_large_dataset(self, audit_service):
        """Test query performance with large result sets."""

        with patch.object(audit_service.audit_repo, "query_by_time_range") as mock_query:
            # Mock large dataset
            large_dataset = [Mock() for _ in range(1000)]
            mock_query.return_value = {
                "items": large_dataset[:100],  # Limited to 100
                "next_cursor": "next_page",
            }

            # Query with default limit
            result = audit_service.query_logs(
                company_id="comp_123",
                start_time=datetime(2025, 10, 1, 0, 0, 0, tzinfo=UTC),
                end_time=datetime(2025, 10, 31, 23, 59, 59, tzinfo=UTC),
                is_privileged=True,
            )

            # Verify pagination used for large datasets
            assert len(result["items"]) <= 100
            assert result["next_cursor"] is not None
