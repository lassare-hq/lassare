"""
Unit tests for System Approver delivery behavior

- 4-attempt retry schedule (0s, 5s, 15s, 45s)
- Immediate escalation after 4th failure
- Reminder skip for System Approver requests
"""

from unittest.mock import AsyncMock, Mock, patch

import pytest


class TestSystemApproverRetrySchedule:
    """Test System Approver (webhook) retry behavior."""

    def test_retry_delays_correct(self):
        """Test that RETRY_DELAYS matches design spec: 0s, 5s, 15s, 45s."""
        from src.connectors.webhook import RETRY_DELAYS, MAX_RETRY_ATTEMPTS

        # Per design document: 4 attempts at 0s, 5s, 15s, 45s
        assert RETRY_DELAYS == [0, 5, 15, 45]
        assert MAX_RETRY_ATTEMPTS == 4

    def test_max_retry_attempts(self):
        """Test that MAX_RETRY_ATTEMPTS is 4."""
        from src.connectors.webhook import MAX_RETRY_ATTEMPTS

        assert MAX_RETRY_ATTEMPTS == 4

    def test_failure_reason_constant(self):
        """Test failure reason constant for webhook retries."""
        from src.lambdas.notification_worker import FAILURE_REASON_WEBHOOK_ALL_RETRIES_FAILED

        assert FAILURE_REASON_WEBHOOK_ALL_RETRIES_FAILED == "webhook_all_retries_failed"


class TestSystemApproverReminderSkip:
    """Test reminder skip for System Approver requests."""

    @pytest.fixture
    def mock_request_with_webhook(self):
        """Create mock DecisionRequest with webhook approver."""
        request = Mock()
        request.request_id = "req_123"
        request.company_id = "comp_456"
        request.project_id = "proj_789"
        request.policy_id = "policy_001"
        request.escalation_sent = False
        return request

    def test_should_skip_reminder_for_webhook_approver(self, mock_request_with_webhook):
        """Test that _should_skip_reminder returns True for webhook approvers."""
        # Patch where the import happens (inside _should_skip_reminder)
        with patch("src.repositories.request_repo.HumanApproverRepository") as mock_approver_repo_class:
            # Setup mock to return webhook approver
            mock_approver = Mock()
            mock_approver.user_id = "webhook:webhook_abc123"

            mock_repo = Mock()
            mock_repo.get_by_request.return_value = [mock_approver]
            mock_approver_repo_class.return_value = mock_repo

            from src.services.timeout_service import TimeoutService

            # Create service with mocks
            timeout_service = TimeoutService(
                request_repo=Mock(),
                notification_service=Mock(),
            )

            result = timeout_service._should_skip_reminder(mock_request_with_webhook)

            # Should return True (skip reminder for System Approver)
            assert result is True

    def test_should_not_skip_reminder_for_email_approver(self):
        """Test that _should_skip_reminder returns False for email approvers."""
        mock_request = Mock()
        mock_request.request_id = "req_123"
        mock_request.policy_id = "policy_001"
        mock_request.escalation_sent = False

        with patch("src.repositories.request_repo.HumanApproverRepository") as mock_approver_repo_class:
            # Setup mock to return email approver (Person type)
            mock_approver = Mock()
            mock_approver.user_id = "user@example.com"

            mock_repo = Mock()
            mock_repo.get_by_request.return_value = [mock_approver]
            mock_approver_repo_class.return_value = mock_repo

            from src.services.timeout_service import TimeoutService

            timeout_service = TimeoutService(
                request_repo=Mock(),
                notification_service=Mock(),
            )

            result = timeout_service._should_skip_reminder(mock_request)

            # Should return False (send reminder for Person Approver)
            assert result is False

    def test_should_skip_reminder_during_escalation(self):
        """Test that _should_skip_reminder returns True when escalation_sent=True."""
        mock_request = Mock()
        mock_request.request_id = "req_123"
        mock_request.policy_id = "policy_001"
        mock_request.escalation_sent = True  # Escalation already sent

        from src.services.timeout_service import TimeoutService

        timeout_service = TimeoutService(
            request_repo=Mock(),
            notification_service=Mock(),
        )

        result = timeout_service._should_skip_reminder(mock_request)

        # Should return True (skip reminder during escalation phase)
        assert result is True


class TestSystemApproverWebhookConnector:
    """Test WebhookConnector behavior for System Approvers."""

    def test_circuit_breaker_threshold(self):
        """Test circuit breaker threshold is 3 consecutive failures."""
        from src.connectors.webhook import CIRCUIT_BREAKER_THRESHOLD

        assert CIRCUIT_BREAKER_THRESHOLD == 3

    def test_webhook_timeout(self):
        """Test webhook timeout is 30 seconds."""
        from src.connectors.webhook import WEBHOOK_TIMEOUT_SECONDS

        assert WEBHOOK_TIMEOUT_SECONDS == 30

    def test_webhook_connector_exists(self):
        """Test that WebhookConnector can be imported."""
        from src.connectors.webhook import WebhookConnector, create_webhook_connector

        assert WebhookConnector is not None
        assert create_webhook_connector is not None
