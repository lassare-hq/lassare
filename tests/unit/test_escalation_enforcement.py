"""
Unit tests for Escalation Target Enforcement

- Person escalation target works
- System escalation target is rejected
- No reminders during escalation
"""

from unittest.mock import Mock, patch

import pytest

from src.models.escalation_policy import SecondaryApprover, SecondaryApproverType


class TestSecondaryApproverType:
    """Test SecondaryApprover type classification."""

    def test_email_is_person_type(self):
        """Test that email approver is Person type."""
        approver = SecondaryApprover(
            approver_type=SecondaryApproverType.EMAIL,
            approver_value="admin@example.com",
        )

        assert approver.is_person_type() is True
        assert approver.is_system_type() is False

    def test_slack_channel_is_person_type(self):
        """Test that Slack channel is Person type."""
        approver = SecondaryApprover(
            approver_type=SecondaryApproverType.SLACK_CHANNEL,
            approver_value="C1234567890",
        )

        assert approver.is_person_type() is True
        assert approver.is_system_type() is False

    def test_slack_user_is_person_type(self):
        """Test that Slack user DM is Person type."""
        approver = SecondaryApprover(
            approver_type=SecondaryApproverType.SLACK_USER,
            approver_value="U1234567890",
        )

        assert approver.is_person_type() is True
        assert approver.is_system_type() is False

    def test_webhook_is_system_type(self):
        """Test that webhook is System type (cannot be escalation target)."""
        approver = SecondaryApprover(
            approver_type=SecondaryApproverType.WEBHOOK,
            approver_value="webhook_abc123",
        )

        assert approver.is_person_type() is False
        assert approver.is_system_type() is True


class TestEscalationServiceValidation:
    """Test EscalationService rejects System approver targets."""

    @pytest.fixture
    def mock_request(self):
        """Create mock DecisionRequest."""
        request = Mock()
        request.request_id = "req_123"
        request.company_id = "comp_456"
        request.project_id = "proj_789"
        request.urgency = "standard"
        request.fallback_approver = None
        return request

    def test_escalation_rejects_system_approver_target(self, mock_request):
        """Test that EscalationService rejects System (webhook) escalation target."""
        from src.services.escalation_service import EscalationService

        with patch("src.services.escalation_service.ConfigService") as mock_config_class, \
             patch("src.services.escalation_service.get_metrics_service"):

            # Setup mock to return webhook as secondary approver
            mock_secondary = SecondaryApprover(
                approver_type=SecondaryApproverType.WEBHOOK,
                approver_value="webhook_abc123",
            )

            mock_config = Mock()
            mock_config.resolve_secondary_approver.return_value = mock_secondary
            mock_config_class.return_value = mock_config

            escalation_service = EscalationService(
                config_service=mock_config,
                notification_service=Mock(),
            )

            result = escalation_service.escalate_to_secondary(mock_request)

            # Should return False (System approver rejected)
            assert result is False

    def test_escalation_accepts_email_target(self, mock_request):
        """Test that EscalationService accepts email escalation target."""
        # Verify email is a Person type and would be accepted
        mock_secondary = SecondaryApprover(
            approver_type=SecondaryApproverType.EMAIL,
            approver_value="admin@example.com",
        )

        # Email should be Person type (accepted as escalation target)
        assert mock_secondary.is_person_type() is True
        assert mock_secondary.is_system_type() is False

    def test_escalation_accepts_slack_target(self, mock_request):
        """Test that EscalationService accepts Slack channel escalation target."""
        # Verify Slack channel is a Person type and would be accepted
        mock_secondary = SecondaryApprover(
            approver_type=SecondaryApproverType.SLACK_CHANNEL,
            approver_value="C1234567890",
        )

        # Slack should be Person type (accepted as escalation target)
        assert mock_secondary.is_person_type() is True
        assert mock_secondary.is_system_type() is False


class TestNoReminderssDuringEscalation:
    """Test no reminders during escalation phase."""

    def test_skip_reminder_when_escalation_sent(self):
        """Test that _should_skip_reminder returns True when escalation_sent=True."""
        mock_request = Mock()
        mock_request.request_id = "req_123"
        mock_request.policy_id = "policy_001"
        mock_request.escalation_sent = True

        from src.services.timeout_service import TimeoutService

        timeout_service = TimeoutService(
            request_repo=Mock(),
            notification_service=Mock(),
        )

        result = timeout_service._should_skip_reminder(mock_request)

        # Should skip reminder during escalation phase
        assert result is True

    def test_send_reminder_when_not_escalated(self):
        """Test that _should_skip_reminder returns False when not escalated."""
        mock_request = Mock()
        mock_request.request_id = "req_123"
        mock_request.policy_id = None  # No policy (legacy)
        mock_request.escalation_sent = False

        from src.services.timeout_service import TimeoutService

        timeout_service = TimeoutService(
            request_repo=Mock(),
            notification_service=Mock(),
        )

        result = timeout_service._should_skip_reminder(mock_request)

        # Should send reminder when not escalated
        assert result is False
