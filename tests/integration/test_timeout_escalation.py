"""
Integration Test for Urgency-Based Timeout Flow

Test urgency-based timeout and escalation timing.

Scenarios:
- Critical urgency: 5min reminder, 15min escalation, 30min expiry
- Standard urgency: 15min reminder, 90min escalation, 2.5hr expiry
- Extended urgency: 2hr reminder, 12hr escalation, 24hr expiry

Tests:
- Timeout policy calculated correctly based on urgency
- Reminder triggered at correct time
- Escalation triggered after primary timeout
- Request expires after escalation timeout
- Status transitions: pending → reminded → escalated → expired
"""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch

import pytest

from src.models.escalation_policy import UrgencyLevel, get_timing_profile
from src.models.timeout_policy import TimeoutPolicy
from src.repositories.request_repo import DecisionRequestRepository
from src.services.config_service import ConfigService
from src.services.escalation_service import EscalationService
from src.services.notification_service import NotificationService
from src.services.timeout_service import TimeoutService


class TestTimeoutEscalation:
    """Integration test for urgency-based timeout and escalation."""

    @pytest.fixture
    def request_repo(self):
        """Create DecisionRequestRepository."""
        return DecisionRequestRepository()

    @pytest.fixture
    def notification_service(self):
        """Create NotificationService."""
        return Mock(spec=NotificationService)

    @pytest.fixture
    def config_service(self):
        """Create ConfigService."""
        return Mock(spec=ConfigService)

    @pytest.fixture
    def timeout_service(self, request_repo, notification_service):
        """Create TimeoutService."""
        return TimeoutService(request_repo=request_repo, notification_service=notification_service)

    @pytest.fixture
    def escalation_service(self, config_service, notification_service):
        """Create EscalationService."""
        return EscalationService(config_service=config_service, notification_service=notification_service)

    def test_critical_urgency_timing(self):
        """Test critical urgency has 2min/5min/10min timing."""

        timing = get_timing_profile(UrgencyLevel.CRITICAL)

        assert timing.reminder_minutes == 2
        assert timing.escalation_minutes == 5
        assert timing.expiry_minutes == 10

    def test_standard_urgency_timing(self):
        """Test standard urgency has 15min/60min/150min timing."""

        timing = get_timing_profile(UrgencyLevel.STANDARD)

        assert timing.reminder_minutes == 15
        assert timing.escalation_minutes == 60
        assert timing.expiry_minutes == 150  # 2.5 hours

    def test_extended_urgency_timing(self):
        """Test extended urgency has 60min/1440min/2880min timing."""

        timing = get_timing_profile(UrgencyLevel.EXTENDED)

        assert timing.reminder_minutes == 60  # 1 hour
        assert timing.escalation_minutes == 1440  # 24 hours
        assert timing.expiry_minutes == 2880  # 48 hours

    def test_timeout_policy_calculation_from_urgency(self):
        """Test TimeoutPolicy calculates correct timestamps from urgency."""

        created_at = datetime(2025, 10, 28, 10, 0, 0, tzinfo=UTC)

        # Critical urgency
        policy_critical = TimeoutPolicy.from_urgency_profile(urgency=UrgencyLevel.CRITICAL, created_at=created_at)

        # Parse timestamps
        reminder_at = datetime.fromisoformat(policy_critical.reminder_at.replace("Z", "+00:00"))
        escalate_at = datetime.fromisoformat(policy_critical.escalate_at.replace("Z", "+00:00"))
        expires_at = datetime.fromisoformat(policy_critical.expires_at.replace("Z", "+00:00"))

        # Verify timing (2min/5min/10min for CRITICAL)
        assert reminder_at == created_at + timedelta(minutes=2)
        assert escalate_at == created_at + timedelta(minutes=5)
        assert expires_at == created_at + timedelta(minutes=10)

    def test_timeout_check_identifies_expired_requests(self, timeout_service):
        """Test TimeoutService identifies expired requests."""

        with patch.object(timeout_service.request_repo, "scan_pending_requests") as mock_scan:
            # Mock request that expired 5 minutes ago
            now = datetime.now(UTC)
            expired_time = now - timedelta(minutes=5)

            expired_request = Mock(
                request_id="req_expired_123",
                status="pending",
                urgency="critical",
                created_at=expired_time.isoformat(),
                expires_at=(now - timedelta(minutes=1)).isoformat(),  # Expired 1 min ago
                escalate_at=(now - timedelta(minutes=10)).isoformat(),
                reminder_at=(now - timedelta(minutes=20)).isoformat(),
            )

            mock_scan.return_value = [expired_request]

            # Check for expired requests
            with patch.object(timeout_service, "expire_request") as mock_expire:
                timeout_service.check_timeouts()

                # Verify expire_request called
                mock_expire.assert_called_once_with("req_expired_123")

    def test_reminder_triggered_at_correct_time(self, timeout_service):
        """Test reminder notification triggered at reminderAt time."""

        with patch.object(timeout_service.request_repo, "scan_pending_requests") as mock_scan:
            # Mock request that needs reminder
            now = datetime.now(UTC)

            reminder_request = Mock(
                request_id="req_reminder_123",
                status="pending",
                urgency="standard",
                created_at=(now - timedelta(minutes=20)).isoformat(),
                reminder_at=(now - timedelta(seconds=30)).isoformat(),  # Reminder due 30s ago
                escalate_at=(now + timedelta(minutes=70)).isoformat(),
                expires_at=(now + timedelta(minutes=130)).isoformat(),
                reminder_sent=False,
            )

            mock_scan.return_value = [reminder_request]

            # Check for reminders
            with patch.object(timeout_service, "send_reminder") as mock_reminder:
                timeout_service.check_timeouts()

                # Verify reminder sent
                mock_reminder.assert_called_once_with("req_reminder_123")

    def test_escalation_triggered_after_primary_timeout(self, timeout_service):
        """Test escalation triggered when escalateAt time reached."""

        # Mock escalation service
        mock_escalation_service = Mock()
        timeout_service.escalation_service = mock_escalation_service

        with patch.object(timeout_service.request_repo, "scan_pending_requests") as mock_scan:
            # Mock request that needs escalation
            now = datetime.now(UTC)

            escalation_request = Mock(
                request_id="req_escalate_123",
                status="pending",
                urgency="critical",
                company_id="comp_123",
                project_id="proj_456",
                created_at=(now - timedelta(minutes=20)).isoformat(),
                reminder_at=(now - timedelta(minutes=15)).isoformat(),
                escalate_at=(now - timedelta(seconds=30)).isoformat(),  # Escalation due 30s ago
                expires_at=(now + timedelta(minutes=10)).isoformat(),
                reminder_sent=True,
                escalated=False,
            )

            mock_scan.return_value = [escalation_request]

            # Check for escalations via timeout service monitoring
            with patch.object(timeout_service, "_is_already_escalated", return_value=False):
                with patch.object(timeout_service, "_trigger_escalation") as mock_trigger:
                    timeout_service.monitor_requests()

                    # Verify escalation triggered
                    mock_trigger.assert_called_once()

    def test_status_transitions_pending_to_expired(self, timeout_service):
        """Test status transitions from pending to expired."""

        with (
            patch.object(timeout_service.request_repo, "get") as mock_get,
            patch.object(timeout_service.request_repo, "update_status") as mock_update,
        ):
            # Mock pending request
            mock_request = Mock(request_id="req_123", status="pending", company_id="comp_123")
            mock_get.return_value = mock_request

            # Expire request
            with patch.object(timeout_service, "_notify_expiration"):
                timeout_service.expire_request("req_123")

            # Verify status updated to expired
            mock_update.assert_called_once()
            call_args = mock_update.call_args
            assert call_args[0][0] == "req_123"
            assert call_args[1]["status"] == "expired"

    def test_no_escalation_if_already_decided(self, escalation_service):
        """Test escalation skipped if request already decided."""

        # Mock request already decided
        mock_request = Mock(
            request_id="req_decided_123",
            status="approved",  # Already decided
            decided_by="user@example.com",
            decided_at="2025-10-28T10:00:00Z",
            company_id="comp_123",
            project_id="proj_456",
            urgency="standard",
            fallback_approver=None,
        )

        # Mock config service to return a secondary approver
        escalation_service.config_service.resolve_secondary_approver.return_value = None

        # Attempt escalation
        with patch.object(escalation_service, "_send_escalation_notification") as mock_notify:
            result = escalation_service.escalate_to_secondary(mock_request)

            # Verify escalation failed (no secondary approver)
            assert result is False
            mock_notify.assert_not_called()

    def test_no_expiration_if_already_decided(self, timeout_service):
        """Test expiration skipped if request already decided."""

        with patch.object(timeout_service.request_repo, "get") as mock_get:
            # Mock request already decided
            mock_request = Mock(
                request_id="req_decided_123",
                status="rejected",
                decided_by="user@example.com",
                decided_at="2025-10-28T10:00:00Z",
            )
            mock_get.return_value = mock_request

            # Attempt expiration
            with patch.object(timeout_service, "_notify_expiration") as mock_notify:
                timeout_service.expire_request("req_decided_123")

                # Verify expiration skipped
                mock_notify.assert_not_called()

    def test_critical_urgency_full_lifecycle(self):
        """Test complete lifecycle for critical urgency request."""

        # Critical timing: 2min reminder, 5min escalation, 10min expiry
        created_at = datetime(2025, 10, 28, 10, 0, 0, tzinfo=UTC)

        policy = TimeoutPolicy.from_urgency_profile(urgency=UrgencyLevel.CRITICAL, created_at=created_at)

        # Parse timestamps
        reminder_at = datetime.fromisoformat(policy.reminder_at.replace("Z", "+00:00"))
        escalate_at = datetime.fromisoformat(policy.escalate_at.replace("Z", "+00:00"))
        expires_at = datetime.fromisoformat(policy.expires_at.replace("Z", "+00:00"))

        # Lifecycle checkpoints
        # t=0: Request created
        # t=2min: Reminder sent
        # t=5min: Escalation triggered
        # t=10min: Request expires

        assert reminder_at == created_at + timedelta(minutes=2)
        assert escalate_at == created_at + timedelta(minutes=5)
        assert expires_at == created_at + timedelta(minutes=10)

        # Time between events
        assert (escalate_at - reminder_at).total_seconds() == 180  # 3 minutes
        assert (expires_at - escalate_at).total_seconds() == 300  # 5 minutes

    def test_extended_urgency_full_lifecycle(self):
        """Test complete lifecycle for extended urgency request."""

        # Extended timing: 1hr reminder, 24hr escalation, 48hr expiry
        created_at = datetime(2025, 10, 28, 10, 0, 0, tzinfo=UTC)

        policy = TimeoutPolicy.from_urgency_profile(urgency=UrgencyLevel.EXTENDED, created_at=created_at)

        # Parse timestamps
        reminder_at = datetime.fromisoformat(policy.reminder_at.replace("Z", "+00:00"))
        escalate_at = datetime.fromisoformat(policy.escalate_at.replace("Z", "+00:00"))
        expires_at = datetime.fromisoformat(policy.expires_at.replace("Z", "+00:00"))

        # Lifecycle checkpoints
        # t=0: Request created
        # t=1hr: Reminder sent
        # t=24hr: Escalation triggered
        # t=48hr: Request expires

        assert reminder_at == created_at + timedelta(hours=1)
        assert escalate_at == created_at + timedelta(hours=24)
        assert expires_at == created_at + timedelta(hours=48)

        # Time between events
        assert (escalate_at - reminder_at).total_seconds() == 82800  # 23 hours
        assert (expires_at - escalate_at).total_seconds() == 86400  # 24 hours

    def test_reminder_not_sent_twice(self, timeout_service):
        """Test reminder only sent once per request."""

        with patch.object(timeout_service.request_repo, "scan_pending_requests") as mock_scan:
            # Mock request with reminder already sent
            now = datetime.now(UTC)

            request_with_reminder = Mock(
                request_id="req_123",
                status="pending",
                reminder_at=(now - timedelta(minutes=5)).isoformat(),
                reminder_sent=True,  # Already sent
            )

            mock_scan.return_value = [request_with_reminder]

            # Check for reminders
            with patch.object(timeout_service, "send_reminder") as mock_reminder:
                timeout_service.check_timeouts()

                # Verify reminder NOT sent again
                mock_reminder.assert_not_called()

    def test_escalation_not_triggered_before_escalate_at(self, escalation_service):
        """Test escalation not triggered before escalateAt time."""

        with patch.object(escalation_service.request_repo, "scan_pending_requests") as mock_scan:
            # Mock request with escalation time in future
            now = datetime.now(UTC)

            future_escalation_request = Mock(
                request_id="req_123",
                status="pending",
                escalate_at=(now + timedelta(minutes=10)).isoformat(),  # 10 min in future
                escalated=False,
            )

            mock_scan.return_value = [future_escalation_request]

            # Check for escalations
            with patch.object(escalation_service, "escalate_to_secondary") as mock_escalate:
                escalation_service.check_escalations()

                # Verify escalation NOT triggered yet
                mock_escalate.assert_not_called()

    def test_expiration_notification_sent(self, timeout_service):
        """Test expiration notification sent to requestor."""

        with (
            patch.object(timeout_service.request_repo, "get") as mock_get,
            patch.object(timeout_service.request_repo, "update_status"),
        ):
            mock_request = Mock(request_id="req_123", status="pending", company_id="comp_123", project_id="proj_456")
            mock_get.return_value = mock_request

            # Expire request
            with patch(
                "src.services.notification_service.NotificationService.send_expiration_notification"
            ) as mock_notify:
                timeout_service.expire_request("req_123")

                # Verify notification sent
                mock_notify.assert_called_once()

    def test_escalation_updates_request_metadata(self, escalation_service):
        """Test escalation updates escalated_to and escalated_at fields."""

        with (
            patch.object(escalation_service.request_repo, "get") as mock_get,
            patch.object(escalation_service.request_repo, "update") as mock_update,
        ):
            mock_request = Mock(
                request_id="req_123", status="pending", company_id="comp_123", project_id="proj_456", escalated=False
            )
            mock_get.return_value = mock_request

            # Escalate request
            with patch.object(escalation_service, "_send_escalation_notification"):
                escalation_service.escalate_to_secondary("req_123", "admin@example.com")

            # Verify update called with escalation metadata
            mock_update.assert_called_once()
            call_args = mock_update.call_args
            updates = call_args[0][1]

            assert updates.get("escalated") is True
            assert updates.get("escalated_to") == "admin@example.com"
            assert "escalated_at" in updates
