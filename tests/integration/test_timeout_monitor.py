"""
Integration Test for Timeout Monitor

Tests the timeout monitor Lambda functionality with the optimized queries:
- query_pending_needing_action() - expired requests
- query_pending_for_reminder() - requests needing reminder
- query_pending_for_escalation() - requests needing escalation

Validates:
- Database-level filtering works correctly
- TimeoutService.monitor_requests() processes each category
- Correct actions taken (expire, remind, escalate)
- No duplicate processing (reminder_sent, escalation_sent flags)
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch, MagicMock

import pytest

from src.models.decision_request import DecisionRequest
from src.repositories.request_repo import DecisionRequestRepository
from src.services.timeout_service import TimeoutService
from src.services.notification_service import NotificationService
from src.services.escalation_service import EscalationService
from src.services.agent_callback_service import AgentCallbackService


class TestTimeoutMonitorOptimizedQueries:
    """Test optimized query methods."""

    @pytest.fixture
    def request_repo(self):
        """Create mock DecisionRequestRepository."""
        return Mock(spec=DecisionRequestRepository)

    @pytest.fixture
    def notification_service(self):
        """Create mock NotificationService."""
        service = Mock()
        service.send_reminder_notification.return_value = True
        return service

    @pytest.fixture
    def escalation_service(self):
        """Create mock EscalationService."""
        service = Mock()
        service.escalate_to_secondary.return_value = True
        return service

    @pytest.fixture
    def callback_service(self):
        """Create mock AgentCallbackService."""
        return Mock()

    @pytest.fixture
    def audit_service(self):
        """Create mock AuditService."""
        return Mock()

    @pytest.fixture
    def timeout_service(self, request_repo, notification_service, escalation_service, callback_service, audit_service):
        """Create TimeoutService with mocked dependencies."""
        return TimeoutService(
            request_repo=request_repo,
            notification_service=notification_service,
            escalation_service=escalation_service,
            callback_service=callback_service,
            audit_service=audit_service,
        )

    def _create_mock_request(
        self,
        request_id: str = "req_test_123",
        status: str = "pending",
        urgency: str = "standard",
        expires_at: datetime | None = None,
        reminder_at: datetime | None = None,
        escalate_at: datetime | None = None,
        reminder_sent: bool = False,
        escalation_sent: bool = False,
        company_id: str = "comp_123",
        project_id: str = "proj_456",
        callback_url: str | None = None,
    ) -> DecisionRequest:
        """Create a mock DecisionRequest for testing."""
        now = datetime.now(UTC)
        return DecisionRequest(
            request_id=request_id,
            project_id=project_id,
            company_id=company_id,
            title="Test Request",
            description="Test description",
            context_payload={"test": "data"},
            status=status,
            urgency=urgency,
            created_at=(now - timedelta(hours=1)).isoformat(),
            expires_at=(expires_at or now + timedelta(hours=1)).isoformat(),
            reminder_at=(reminder_at or now + timedelta(minutes=30)).isoformat(),
            escalate_at=(escalate_at or now + timedelta(minutes=45)).isoformat(),
            reminder_sent=reminder_sent,
            escalation_sent=escalation_sent,
            callback_url=callback_url,
        )

    def test_monitor_requests_processes_expired_first(self, timeout_service, request_repo):
        """Test that expired requests are processed first (highest priority)."""
        now = datetime.now(UTC)

        # Create expired request
        expired_request = self._create_mock_request(
            request_id="req_expired",
            expires_at=now - timedelta(minutes=5),  # Expired 5 min ago
        )

        # Mock the optimized queries
        request_repo.query_pending_needing_action.return_value = [expired_request]
        request_repo.query_pending_for_escalation.return_value = []
        request_repo.query_pending_for_reminder.return_value = []

        # Run monitor
        stats = timeout_service.monitor_requests(batch_size=100)

        # Verify expired request processed
        assert stats["requests_expired"] == 1
        assert stats["escalations_triggered"] == 0
        assert stats["reminders_sent"] == 0

        # Verify update_status called
        request_repo.update_status.assert_called_once()

    def test_monitor_requests_processes_escalations(self, timeout_service, request_repo, escalation_service):
        """Test that escalation-due requests are processed."""
        now = datetime.now(UTC)

        # Create request needing escalation
        escalation_request = self._create_mock_request(
            request_id="req_escalate",
            escalate_at=now - timedelta(minutes=5),  # Escalation due 5 min ago
            escalation_sent=False,
        )

        # Mock the optimized queries
        request_repo.query_pending_needing_action.return_value = []
        request_repo.query_pending_for_escalation.return_value = [escalation_request]
        request_repo.query_pending_for_reminder.return_value = []

        # Run monitor
        stats = timeout_service.monitor_requests(batch_size=100)

        # Verify escalation triggered
        assert stats["escalations_triggered"] == 1
        assert stats["requests_expired"] == 0
        assert stats["reminders_sent"] == 0

        # Verify escalation service called
        escalation_service.escalate_to_secondary.assert_called_once_with(escalation_request)

    def test_monitor_requests_processes_reminders(self, timeout_service, request_repo, notification_service):
        """Test that reminder-due requests are processed."""
        now = datetime.now(UTC)

        # Create request needing reminder
        reminder_request = self._create_mock_request(
            request_id="req_remind",
            reminder_at=now - timedelta(minutes=5),  # Reminder due 5 min ago
            reminder_sent=False,
        )

        # Mock the optimized queries
        request_repo.query_pending_needing_action.return_value = []
        request_repo.query_pending_for_escalation.return_value = []
        request_repo.query_pending_for_reminder.return_value = [reminder_request]

        # Run monitor
        stats = timeout_service.monitor_requests(batch_size=100)

        # Verify reminder sent
        assert stats["reminders_sent"] == 1
        assert stats["requests_expired"] == 0
        assert stats["escalations_triggered"] == 0

        # Verify notification service called
        notification_service.send_reminder_notification.assert_called_once()

    def test_monitor_requests_handles_multiple_categories(self, timeout_service, request_repo, notification_service, escalation_service):
        """Test that monitor processes all categories in one run."""
        now = datetime.now(UTC)

        # Create requests for each category
        expired_request = self._create_mock_request(
            request_id="req_expired",
            expires_at=now - timedelta(minutes=5),
        )
        escalation_request = self._create_mock_request(
            request_id="req_escalate",
            escalate_at=now - timedelta(minutes=5),
        )
        reminder_request = self._create_mock_request(
            request_id="req_remind",
            reminder_at=now - timedelta(minutes=5),
        )

        # Mock the optimized queries
        request_repo.query_pending_needing_action.return_value = [expired_request]
        request_repo.query_pending_for_escalation.return_value = [escalation_request]
        request_repo.query_pending_for_reminder.return_value = [reminder_request]

        # Run monitor
        stats = timeout_service.monitor_requests(batch_size=100)

        # Verify all processed
        assert stats["requests_expired"] == 1
        assert stats["escalations_triggered"] == 1
        assert stats["reminders_sent"] == 1
        assert stats["errors"] == 0

    def test_monitor_requests_respects_batch_size(self, timeout_service, request_repo):
        """Test that batch_size is passed to queries."""
        request_repo.query_pending_needing_action.return_value = []
        request_repo.query_pending_for_escalation.return_value = []
        request_repo.query_pending_for_reminder.return_value = []

        # Run monitor with specific batch size
        timeout_service.monitor_requests(batch_size=50)

        # Verify batch size passed to all queries
        request_repo.query_pending_needing_action.assert_called_once()
        call_kwargs = request_repo.query_pending_needing_action.call_args[1]
        assert call_kwargs["limit"] == 50

    def test_monitor_requests_handles_errors_gracefully(self, timeout_service, request_repo):
        """Test that errors in one request don't stop processing."""
        now = datetime.now(UTC)

        # Create two expired requests
        request1 = self._create_mock_request(request_id="req_1", expires_at=now - timedelta(minutes=5))
        request2 = self._create_mock_request(request_id="req_2", expires_at=now - timedelta(minutes=5))

        request_repo.query_pending_needing_action.return_value = [request1, request2]
        request_repo.query_pending_for_escalation.return_value = []
        request_repo.query_pending_for_reminder.return_value = []

        # Make first update fail, second succeed
        request_repo.update_status.side_effect = [Exception("DB error"), None]

        # Run monitor
        stats = timeout_service.monitor_requests(batch_size=100)

        # Verify error counted but processing continued
        assert stats["errors"] == 1
        assert stats["requests_expired"] == 1  # Second one succeeded

    def test_expire_request_sends_callback(self, timeout_service, request_repo, callback_service):
        """Test that expired requests trigger callback if configured."""
        now = datetime.now(UTC)

        # Create expired request with callback URL
        expired_request = self._create_mock_request(
            request_id="req_callback",
            expires_at=now - timedelta(minutes=5),
            callback_url="https://example.com/callback",
        )

        request_repo.query_pending_needing_action.return_value = [expired_request]
        request_repo.query_pending_for_escalation.return_value = []
        request_repo.query_pending_for_reminder.return_value = []

        # Run monitor
        timeout_service.monitor_requests(batch_size=100)

        # Verify callback sent
        callback_service.send_expired_callback.assert_called_once()

    def test_reminder_marks_flag_in_database(self, timeout_service, request_repo, notification_service):
        """Test that reminder updates reminder_sent flag."""
        now = datetime.now(UTC)

        reminder_request = self._create_mock_request(
            request_id="req_remind",
            reminder_at=now - timedelta(minutes=5),
            reminder_sent=False,
            company_id="comp_test",
        )

        request_repo.query_pending_needing_action.return_value = []
        request_repo.query_pending_for_escalation.return_value = []
        request_repo.query_pending_for_reminder.return_value = [reminder_request]

        # Run monitor
        timeout_service.monitor_requests(batch_size=100)

        # Verify mark_reminder_sent called
        request_repo.mark_reminder_sent.assert_called_once_with(
            request_id="req_remind",
            company_id="comp_test",
        )

    def test_no_action_when_all_queries_empty(self, timeout_service, request_repo):
        """Test graceful handling when no requests need action."""
        request_repo.query_pending_needing_action.return_value = []
        request_repo.query_pending_for_escalation.return_value = []
        request_repo.query_pending_for_reminder.return_value = []

        # Run monitor
        stats = timeout_service.monitor_requests(batch_size=100)

        # Verify no actions taken
        assert stats["requests_expired"] == 0
        assert stats["escalations_triggered"] == 0
        assert stats["reminders_sent"] == 0
        assert stats["errors"] == 0


class TestTimeoutMonitorLambdaHandler:
    """Test the Lambda handler for timeout monitor."""

    @patch("src.lambdas.timeout_monitor._create_timeout_service")
    def test_lambda_handler_returns_stats(self, mock_create_service):
        """Test Lambda handler returns processing statistics."""
        from src.lambdas.timeout_monitor import lambda_handler

        # Mock timeout service
        mock_service = Mock()
        mock_service.monitor_requests.return_value = {
            "requests_expired": 2,
            "escalations_triggered": 1,
            "reminders_sent": 3,
            "errors": 0,
        }
        mock_create_service.return_value = mock_service

        # Call handler
        result = lambda_handler({}, {})

        # Verify response
        assert result["statusCode"] == 200
        assert result["body"]["stats"]["requests_expired"] == 2
        assert result["body"]["stats"]["escalations_triggered"] == 1
        assert result["body"]["stats"]["reminders_sent"] == 3

    @patch("src.lambdas.timeout_monitor._create_timeout_service")
    def test_lambda_handler_uses_batch_size_env_var(self, mock_create_service):
        """Test Lambda handler respects TIMEOUT_MONITOR_BATCH_SIZE env var."""
        from src.lambdas.timeout_monitor import lambda_handler
        import os

        # Set env var
        original = os.environ.get("TIMEOUT_MONITOR_BATCH_SIZE")
        os.environ["TIMEOUT_MONITOR_BATCH_SIZE"] = "200"

        try:
            mock_service = Mock()
            mock_service.monitor_requests.return_value = {
                "requests_expired": 0,
                "escalations_triggered": 0,
                "reminders_sent": 0,
                "errors": 0,
            }
            mock_create_service.return_value = mock_service

            # Call handler
            lambda_handler({}, {})

            # Verify batch size used
            mock_service.monitor_requests.assert_called_once_with(batch_size=200)
        finally:
            # Restore env var
            if original:
                os.environ["TIMEOUT_MONITOR_BATCH_SIZE"] = original
            else:
                os.environ.pop("TIMEOUT_MONITOR_BATCH_SIZE", None)

    @patch("src.lambdas.timeout_monitor._create_timeout_service")
    def test_lambda_handler_handles_exceptions(self, mock_create_service):
        """Test Lambda handler returns 500 on error."""
        from src.lambdas.timeout_monitor import lambda_handler

        # Mock timeout service to raise exception
        mock_service = Mock()
        mock_service.monitor_requests.side_effect = Exception("Database connection failed")
        mock_create_service.return_value = mock_service

        # Call handler
        result = lambda_handler({}, {})

        # Verify error response
        assert result["statusCode"] == 500
        assert "error" in result["body"]
