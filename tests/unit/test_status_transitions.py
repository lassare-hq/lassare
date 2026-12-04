"""
Unit tests for Failed/Cancelled Status Handling

- Failed status set correctly
- Cancelled status set correctly
- Agent callbacks include correct payloads
"""

from unittest.mock import Mock, patch

import pytest


class TestRequestStatusValues:
    """Test new request status values."""

    @pytest.fixture
    def base_request_data(self):
        """Base data for creating DecisionRequest."""
        return {
            "requestId": "req_123",
            "companyId": "comp_456",
            "projectId": "proj_789",
            "title": "Test Request",
            "description": "Test",
            "urgency": "standard",
            "contextPayload": {"test": "data"},
            "createdAt": "2025-12-20T10:00:00Z",
            "expiresAt": "2025-12-20T12:00:00Z",
            "escalateAt": "2025-12-20T11:30:00Z",
        }

    def test_failed_status_in_enum(self, base_request_data):
        """Test that 'failed' is a valid status value."""
        from src.models.decision_request import DecisionRequest

        base_request_data["status"] = "failed"
        request = DecisionRequest(**base_request_data)

        assert request.status == "failed"

    def test_cancelled_status_in_enum(self, base_request_data):
        """Test that 'cancelled' is a valid status value."""
        from src.models.decision_request import DecisionRequest

        base_request_data["status"] = "cancelled"
        request = DecisionRequest(**base_request_data)

        assert request.status == "cancelled"

    def test_all_valid_statuses(self, base_request_data):
        """Test all valid status values exist."""
        from src.models.decision_request import DecisionRequest

        valid_statuses = ["pending", "approved", "rejected", "expired", "failed", "cancelled"]

        for status in valid_statuses:
            base_request_data["status"] = status
            request = DecisionRequest(**base_request_data)
            assert request.status == status


class TestNewRequestFields:
    """Test new fields added to DecisionRequest per Phase 22."""

    @pytest.fixture
    def base_request_data(self):
        """Base data for creating DecisionRequest."""
        return {
            "requestId": "req_123",
            "companyId": "comp_456",
            "projectId": "proj_789",
            "title": "Test Request",
            "description": "Test",
            "status": "pending",
            "urgency": "standard",
            "contextPayload": {"test": "data"},
            "createdAt": "2025-12-20T10:00:00Z",
            "expiresAt": "2025-12-20T12:00:00Z",
            "escalateAt": "2025-12-20T11:30:00Z",
        }

    def test_delivery_blocked_field(self, base_request_data):
        """Test delivery_blocked field defaults to False."""
        from src.models.decision_request import DecisionRequest

        request = DecisionRequest(**base_request_data)

        assert request.delivery_blocked is False

    def test_failure_reason_field(self, base_request_data):
        """Test failure_reason field."""
        from src.models.decision_request import DecisionRequest

        base_request_data["status"] = "failed"
        base_request_data["failureReason"] = "all_channels_failed"
        request = DecisionRequest(**base_request_data)

        assert request.failure_reason == "all_channels_failed"

    def test_cancelled_by_field(self, base_request_data):
        """Test cancelled_by field."""
        from src.models.decision_request import DecisionRequest

        base_request_data["status"] = "cancelled"
        base_request_data["cancelledBy"] = "admin:user_123"
        request = DecisionRequest(**base_request_data)

        assert request.cancelled_by == "admin:user_123"

    def test_cancelled_at_field(self, base_request_data):
        """Test cancelled_at field."""
        from src.models.decision_request import DecisionRequest

        base_request_data["status"] = "cancelled"
        base_request_data["cancelledAt"] = "2025-12-20T10:00:00Z"
        request = DecisionRequest(**base_request_data)

        assert request.cancelled_at == "2025-12-20T10:00:00Z"


class TestFailedCallback:
    """Test send_failed_callback method."""

    @pytest.fixture
    def mock_request(self):
        """Create mock DecisionRequest for callback testing."""
        request = Mock()
        request.request_id = "req_123"
        request.company_id = "comp_456"
        request.project_id = "proj_789"
        request.callback_url = "https://agent.example.com/callback"
        request.callback_secret = "test_secret_123"
        return request

    def test_send_failed_callback_payload(self, mock_request):
        """Test that send_failed_callback includes failedAt and failureReason."""
        from src.services.agent_callback_service import AgentCallbackService

        with patch.object(AgentCallbackService, "send_callback", return_value=True) as mock_send:
            service = AgentCallbackService()
            service.send_failed_callback(
                request=mock_request,
                failed_at="2025-12-20T10:00:00Z",
                failure_reason="all_channels_failed",
            )

            mock_send.assert_called_once()
            call_args = mock_send.call_args[1]

            assert call_args["event_type"] == "request.failed"
            assert call_args["additional_data"]["failedAt"] == "2025-12-20T10:00:00Z"
            assert call_args["additional_data"]["failureReason"] == "all_channels_failed"

    def test_send_failed_callback_no_callback_url(self):
        """Test that send_failed_callback returns False when no callback_url."""
        mock_request = Mock()
        mock_request.callback_url = None

        from src.services.agent_callback_service import AgentCallbackService

        service = AgentCallbackService()
        result = service.send_failed_callback(
            request=mock_request,
            failed_at="2025-12-20T10:00:00Z",
            failure_reason="all_channels_failed",
        )

        assert result is False


class TestCancelledCallback:
    """Test send_cancelled_callback method."""

    @pytest.fixture
    def mock_request(self):
        """Create mock DecisionRequest for callback testing."""
        request = Mock()
        request.request_id = "req_123"
        request.company_id = "comp_456"
        request.project_id = "proj_789"
        request.callback_url = "https://agent.example.com/callback"
        request.callback_secret = "test_secret_123"
        return request

    def test_send_cancelled_callback_payload(self, mock_request):
        """Test that send_cancelled_callback includes cancelledBy and cancelledAt."""
        from src.services.agent_callback_service import AgentCallbackService

        with patch.object(AgentCallbackService, "send_callback", return_value=True) as mock_send:
            service = AgentCallbackService()
            service.send_cancelled_callback(
                request=mock_request,
                cancelled_by="admin:user_123",
                cancelled_at="2025-12-20T10:00:00Z",
                reason="Admin cancelled due to system maintenance",
            )

            mock_send.assert_called_once()
            call_args = mock_send.call_args[1]

            assert call_args["event_type"] == "request.cancelled"
            assert call_args["additional_data"]["cancelledBy"] == "admin:user_123"
            assert call_args["additional_data"]["cancelledAt"] == "2025-12-20T10:00:00Z"
            assert call_args["additional_data"]["reason"] == "Admin cancelled due to system maintenance"

    def test_send_cancelled_callback_no_reason(self, mock_request):
        """Test that send_cancelled_callback works without reason."""
        from src.services.agent_callback_service import AgentCallbackService

        with patch.object(AgentCallbackService, "send_callback", return_value=True) as mock_send:
            service = AgentCallbackService()
            service.send_cancelled_callback(
                request=mock_request,
                cancelled_by="admin:user_123",
                cancelled_at="2025-12-20T10:00:00Z",
            )

            mock_send.assert_called_once()
            call_args = mock_send.call_args[1]

            assert "reason" not in call_args["additional_data"]

    def test_send_cancelled_callback_no_callback_url(self):
        """Test that send_cancelled_callback returns False when no callback_url."""
        mock_request = Mock()
        mock_request.callback_url = None

        from src.services.agent_callback_service import AgentCallbackService

        service = AgentCallbackService()
        result = service.send_cancelled_callback(
            request=mock_request,
            cancelled_by="admin:user_123",
            cancelled_at="2025-12-20T10:00:00Z",
        )

        assert result is False


class TestAuditEventTypes:
    """Test new audit event types per Phase 22."""

    def test_cancelled_event_type_exists(self):
        """Test that CANCELLED event type exists."""
        from src.services.audit_service import EventType

        assert EventType.CANCELLED.value == "cancelled"

    def test_delivery_retry_event_type_exists(self):
        """Test that DELIVERY_RETRY event type exists."""
        from src.services.audit_service import EventType

        assert EventType.DELIVERY_RETRY.value == "delivery_retry"

    def test_failed_event_type_exists(self):
        """Test that FAILED event type exists."""
        from src.services.audit_service import EventType

        assert EventType.FAILED.value == "failed"
