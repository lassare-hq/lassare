"""
Unit tests for DecisionService

Tests:
- DecisionService.submit_decision with atomic locking
- First-response-wins pattern
- Decision validation
- Audit logging
"""

from datetime import UTC
from unittest.mock import Mock, patch

import pytest

from src.services.decision_service import DecisionService
from src.utils.exceptions import ConflictError, ValidationError


class TestDecisionService:
    """Test DecisionService business logic."""

    @pytest.fixture
    def mock_request_repo(self):
        """Mock DecisionRequestRepository."""
        return Mock()

    @pytest.fixture
    def mock_approver_repo(self):
        """Mock HumanApproverRepository."""
        return Mock()

    @pytest.fixture
    def mock_audit_service(self):
        """Mock AuditService."""
        return Mock()

    @pytest.fixture
    def decision_service(self, mock_request_repo, mock_approver_repo, mock_audit_service):
        """Create DecisionService with mocked dependencies."""
        return DecisionService(
            request_repo=mock_request_repo, approver_repo=mock_approver_repo, audit_service=mock_audit_service
        )

    def test_submit_decision_approve(self, decision_service, mock_request_repo, mock_audit_service):
        """Test submitting approve decision."""
        # Mock updated request
        updated_request = Mock(
            request_id="req_123", status="approved", decided_by="user@example.com", decided_at="2025-10-28T10:05:00Z"
        )
        mock_request_repo.update_status_atomic.return_value = updated_request

        # Submit decision
        result = decision_service.submit_decision(
            request_id="req_123", company_id="comp_789", decided_by="user@example.com", decision="approve"
        )

        # Verify atomic update was called
        mock_request_repo.update_status_atomic.assert_called_once()
        call_args = mock_request_repo.update_status_atomic.call_args[1]
        assert call_args["request_id"] == "req_123"
        assert call_args["company_id"] == "comp_789"
        assert call_args["new_status"] == "approved"
        assert call_args["decided_by"] == "user@example.com"

        # Verify audit entry was logged
        mock_audit_service.log_event.assert_called_once()
        audit_call = mock_audit_service.log_event.call_args[1]
        assert audit_call["event_type"] == "decision"
        assert audit_call["details"]["decision"] == "approve"
        assert audit_call["details"]["status"] == "approved"

        # Verify returned request
        assert result == updated_request

    def test_submit_decision_reject(self, decision_service, mock_request_repo):
        """Test submitting reject decision."""
        updated_request = Mock(request_id="req_123", status="rejected", decided_by="user@example.com")
        mock_request_repo.update_status_atomic.return_value = updated_request

        result = decision_service.submit_decision(
            request_id="req_123", company_id="comp_789", decided_by="user@example.com", decision="reject"
        )

        # Verify atomic update called with rejected status
        call_args = mock_request_repo.update_status_atomic.call_args[1]
        assert call_args["new_status"] == "rejected"

        assert result.status == "rejected"

    def test_submit_decision_with_comment(self, decision_service, mock_request_repo, mock_audit_service):
        """Test submitting decision with comment."""
        updated_request = Mock(request_id="req_123", status="approved")
        mock_request_repo.update_status_atomic.return_value = updated_request

        decision_service.submit_decision(
            request_id="req_123",
            company_id="comp_789",
            decided_by="user@example.com",
            decision="approve",
            comment="Looks good to me",
        )

        # Verify comment in audit log
        audit_call = mock_audit_service.log_event.call_args[1]
        assert audit_call["details"]["comment"] == "Looks good to me"

    def test_submit_decision_invalid_decision_type(self, decision_service):
        """Test submitting invalid decision type raises error."""
        with pytest.raises(ValidationError) as exc_info:
            decision_service.submit_decision(
                request_id="req_123",
                company_id="comp_789",
                decided_by="user@example.com",
                decision="invalid",  # Not approve or reject
            )

        assert "Invalid decision" in str(exc_info.value)

    def test_submit_decision_comment_too_long(self, decision_service):
        """Test submitting decision with comment >1000 chars raises error."""
        with pytest.raises(ValidationError) as exc_info:
            decision_service.submit_decision(
                request_id="req_123",
                company_id="comp_789",
                decided_by="user@example.com",
                decision="approve",
                comment="x" * 1001,  # 1001 characters
            )

        assert "Comment exceeds" in str(exc_info.value)

    def test_submit_decision_already_decided_conflict(self, decision_service, mock_request_repo):
        """Test submitting decision when request already decided raises ConflictError."""
        # Simulate atomic update failure (already decided)
        mock_request_repo.update_status_atomic.side_effect = ConflictError(
            "Request already approved by other@example.com at 2025-10-28T10:00:00Z"
        )

        with pytest.raises(ConflictError) as exc_info:
            decision_service.submit_decision(
                request_id="req_123", company_id="comp_789", decided_by="user@example.com", decision="approve"
            )

        assert "already approved" in str(exc_info.value)

    def test_submit_decision_already_decided_logs_dissenting_comment(
        self, decision_service, mock_request_repo, mock_audit_service
    ):
        """Test that dissenting comment is logged when request already decided."""
        # Simulate conflict
        mock_request_repo.update_status_atomic.side_effect = ConflictError("Already decided")

        # Mock get to return existing request
        existing_request = Mock(
            request_id="req_123", status="approved", decided_by="first@example.com", decided_at="2025-10-28T10:00:00Z"
        )
        mock_request_repo.get.return_value = existing_request

        # Try to submit decision with comment
        with pytest.raises(ConflictError):
            decision_service.submit_decision(
                request_id="req_123",
                company_id="comp_789",
                decided_by="second@example.com",
                decision="reject",
                comment="I disagree with this decision",
            )

        # Verify dissenting comment was logged
        assert mock_audit_service.log_event.call_count == 1
        audit_call = mock_audit_service.log_event.call_args[1]
        assert audit_call["event_type"] == "dissenting_comment"
        assert audit_call["details"]["decision_attempted"] == "reject"
        assert audit_call["details"]["actual_decision"] == "approved"
        assert audit_call["details"]["comment"] == "I disagree with this decision"

    def test_submit_decision_updates_approver_status(self, decision_service, mock_request_repo, mock_approver_repo):
        """Test that approver status is updated after decision."""
        updated_request = Mock(request_id="req_123", status="approved")
        mock_request_repo.update_status_atomic.return_value = updated_request

        decision_service.submit_decision(
            request_id="req_123", company_id="comp_789", decided_by="user@example.com", decision="approve"
        )

        # Verify approver status was updated
        mock_approver_repo.update_status.assert_called_once()
        call_args = mock_approver_repo.update_status.call_args[1]
        assert call_args["request_id"] == "req_123"
        assert call_args["user_id"] == "user@example.com"
        assert call_args["status"] == "approved"

    def test_validate_approver_in_list(self, decision_service, mock_request_repo, mock_approver_repo):
        """Test validating approver who is in the approver list."""
        mock_request = Mock(request_id="req_123", company_id="comp_789")
        mock_request_repo.get.return_value = mock_request

        mock_approvers = [Mock(user_id="user1@example.com"), Mock(user_id="user2@example.com")]
        mock_approver_repo.get_by_request.return_value = mock_approvers

        # User1 is in approver list
        is_authorized = decision_service.validate_approver(
            request_id="req_123", user_id="user1@example.com", company_id="comp_789"
        )

        assert is_authorized is True

    def test_validate_approver_not_in_list(self, decision_service, mock_request_repo, mock_approver_repo):
        """Test validating approver who is NOT in the approver list."""
        mock_request = Mock(request_id="req_123", company_id="comp_789")
        mock_request_repo.get.return_value = mock_request

        mock_approvers = [Mock(user_id="user1@example.com"), Mock(user_id="user2@example.com")]
        mock_approver_repo.get_by_request.return_value = mock_approvers

        # User3 is NOT in approver list
        is_authorized = decision_service.validate_approver(
            request_id="req_123", user_id="user3@example.com", company_id="comp_789"
        )

        assert is_authorized is False

    def test_get_decision_status(self, decision_service, mock_request_repo):
        """Test getting decision status."""
        with patch("src.services.decision_service.datetime") as mock_datetime:
            from datetime import datetime

            mock_datetime.now.return_value = datetime(2025, 10, 28, 11, 0, 0, tzinfo=UTC)
            mock_datetime.fromisoformat = datetime.fromisoformat

            mock_request = Mock(
                request_id="req_123",
                status="approved",
                urgency="standard",
                created_at="2025-10-28T10:00:00Z",
                expires_at="2025-10-28T12:00:00Z",  # Not expired yet
                decided_by="user@example.com",
                decided_at="2025-10-28T10:30:00Z",
            )
            mock_request_repo.get.return_value = mock_request

            status = decision_service.get_decision_status(request_id="req_123", company_id="comp_789")

            assert status["request_id"] == "req_123"
            assert status["status"] == "approved"
            assert status["decided_by"] == "user@example.com"
            assert status["is_pending"] is False
            assert status["is_expired"] is False
