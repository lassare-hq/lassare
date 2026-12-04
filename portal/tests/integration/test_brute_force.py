"""
Integration Tests for Brute Force Detection

Tests for login attempt tracking, lockout, and admin notification.
"""

import os
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Set env vars before importing
os.environ["PORTAL_TABLE_NAME"] = "test-portal-table"
os.environ["LOG_LEVEL"] = "DEBUG"
os.environ["AWS_REGION"] = "us-east-1"
os.environ["COGNITO_USER_POOL_ID"] = "us-east-1_test"
os.environ["COGNITO_CLIENT_ID"] = "test-client-id"

# Add portal directory to sys.path for imports
portal_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(portal_root))


class TestCheckBruteForce:
    """Tests for _check_brute_force() function."""

    @patch("portal.backend.src.api.auth.portal_table")
    def test_no_record_allows_login(self, mock_table):
        """First attempt for email should pass through."""
        from portal.backend.src.api.auth import _check_brute_force

        mock_table.get_item.return_value = {}
        _check_brute_force("test@example.com", "1.2.3.4")

    @patch("portal.backend.src.api.auth.portal_table")
    def test_below_threshold_allows_login(self, mock_table):
        """Below threshold should pass through."""
        from portal.backend.src.api.auth import _check_brute_force

        mock_table.get_item.return_value = {
            "Item": {
                "attempt_count": 3,
                "last_attempt_epoch": int(time.time()) - 60,
                "locked_until_epoch": 0,
            }
        }
        _check_brute_force("test@example.com", "1.2.3.4")

    @patch("portal.backend.src.api.auth.portal_table")
    def test_active_lockout_blocks_login(self, mock_table):
        """Active lockout should raise UnauthorizedError."""
        from portal.backend.src.api.auth import _check_brute_force
        from portal.backend.src.utils.exceptions import UnauthorizedError

        mock_table.get_item.return_value = {
            "Item": {
                "attempt_count": 5,
                "last_attempt_epoch": int(time.time()) - 30,
                "locked_until_epoch": int(time.time()) + 600,  # Locked for 10 more minutes
            }
        }
        with pytest.raises(UnauthorizedError, match="Too many failed login attempts"):
            _check_brute_force("test@example.com", "1.2.3.4")

    @patch("portal.backend.src.api.auth.portal_table")
    def test_expired_lockout_allows_login(self, mock_table):
        """Expired lockout should pass through."""
        from portal.backend.src.api.auth import _check_brute_force

        mock_table.get_item.return_value = {
            "Item": {
                "attempt_count": 5,
                "last_attempt_epoch": int(time.time()) - 1200,
                "locked_until_epoch": int(time.time()) - 300,  # Expired 5 min ago
            }
        }
        _check_brute_force("test@example.com", "1.2.3.4")

    @patch("portal.backend.src.api.auth.portal_table")
    def test_expired_window_allows_login(self, mock_table):
        """Attempts outside the time window should be ignored."""
        from portal.backend.src.api.auth import _check_brute_force

        mock_table.get_item.return_value = {
            "Item": {
                "attempt_count": 10,
                "last_attempt_epoch": int(time.time()) - 700,  # >10 min ago
                "locked_until_epoch": 0,
            }
        }
        _check_brute_force("test@example.com", "1.2.3.4")

    @patch("portal.backend.src.api.auth.portal_table")
    def test_dynamo_error_allows_login(self, mock_table):
        """DynamoDB errors should not block login."""
        from portal.backend.src.api.auth import _check_brute_force

        mock_table.get_item.side_effect = Exception("DynamoDB error")
        _check_brute_force("test@example.com", "1.2.3.4")  # Should not raise


class TestRecordFailedAttempt:
    """Tests for _record_failed_attempt() function."""

    @patch("portal.backend.src.api.auth.admin_notification_service")
    @patch("portal.backend.src.api.auth.portal_table")
    def test_first_attempt_creates_record(self, mock_table, mock_notify):
        """First failed attempt should create tracker with count=1."""
        from portal.backend.src.api.auth import _record_failed_attempt

        mock_table.get_item.return_value = {}
        _record_failed_attempt("test@example.com", "1.2.3.4")

        call_args = mock_table.put_item.call_args[1]["Item"]
        assert call_args["attempt_count"] == 1
        assert call_args["PK"] == "BRUTEFORCE#test@example.com"
        assert "locked_until_epoch" not in call_args
        mock_notify.notify_brute_force_detected.assert_not_called()

    @patch("portal.backend.src.api.auth.admin_notification_service")
    @patch("portal.backend.src.api.auth.portal_table")
    def test_increments_within_window(self, mock_table, mock_notify):
        """Subsequent attempts within window should increment count."""
        from portal.backend.src.api.auth import _record_failed_attempt

        mock_table.get_item.return_value = {
            "Item": {
                "attempt_count": 3,
                "last_attempt_epoch": int(time.time()) - 60,
            }
        }
        _record_failed_attempt("test@example.com", "1.2.3.4")

        call_args = mock_table.put_item.call_args[1]["Item"]
        assert call_args["attempt_count"] == 4
        mock_notify.notify_brute_force_detected.assert_not_called()

    @patch("portal.backend.src.api.auth.admin_notification_service")
    @patch("portal.backend.src.api.auth.portal_table")
    def test_resets_after_window_expires(self, mock_table, mock_notify):
        """Attempts after window should reset count to 1."""
        from portal.backend.src.api.auth import _record_failed_attempt

        mock_table.get_item.return_value = {
            "Item": {
                "attempt_count": 4,
                "last_attempt_epoch": int(time.time()) - 700,  # >10 min ago
            }
        }
        _record_failed_attempt("test@example.com", "1.2.3.4")

        call_args = mock_table.put_item.call_args[1]["Item"]
        assert call_args["attempt_count"] == 1

    @patch("portal.backend.src.api.auth.admin_notification_service")
    @patch("portal.backend.src.api.auth.portal_table")
    def test_threshold_triggers_lockout_and_notification(self, mock_table, mock_notify):
        """Reaching threshold should set lockout and notify admins."""
        from portal.backend.src.api.auth import (
            BRUTE_FORCE_LOCKOUT_SECONDS,
            BRUTE_FORCE_THRESHOLD,
            _record_failed_attempt,
        )

        mock_table.get_item.return_value = {
            "Item": {
                "attempt_count": BRUTE_FORCE_THRESHOLD - 1,
                "last_attempt_epoch": int(time.time()) - 30,
            }
        }
        _record_failed_attempt("test@example.com", "1.2.3.4")

        call_args = mock_table.put_item.call_args[1]["Item"]
        assert call_args["attempt_count"] == BRUTE_FORCE_THRESHOLD
        assert "locked_until_epoch" in call_args
        now = int(time.time())
        assert call_args["locked_until_epoch"] >= now + BRUTE_FORCE_LOCKOUT_SECONDS - 5

        mock_notify.notify_brute_force_detected.assert_called_once()
        notify_args = mock_notify.notify_brute_force_detected.call_args
        assert notify_args[1]["target_email"] == "test@example.com"
        assert notify_args[1]["ip_address"] == "1.2.3.4"
        assert notify_args[1]["attempt_count"] == BRUTE_FORCE_THRESHOLD

    @patch("portal.backend.src.api.auth.admin_notification_service")
    @patch("portal.backend.src.api.auth.portal_table")
    def test_notification_failure_does_not_block(self, mock_table, mock_notify):
        """Admin notification failure should not prevent recording."""
        from portal.backend.src.api.auth import BRUTE_FORCE_THRESHOLD, _record_failed_attempt

        mock_table.get_item.return_value = {
            "Item": {
                "attempt_count": BRUTE_FORCE_THRESHOLD - 1,
                "last_attempt_epoch": int(time.time()) - 30,
            }
        }
        mock_notify.notify_brute_force_detected.side_effect = Exception("SES error")

        _record_failed_attempt("test@example.com", "1.2.3.4")  # Should not raise
        mock_table.put_item.assert_called_once()

    @patch("portal.backend.src.api.auth.portal_table")
    def test_dynamo_error_does_not_raise(self, mock_table):
        """DynamoDB errors should be swallowed."""
        from portal.backend.src.api.auth import _record_failed_attempt

        mock_table.get_item.side_effect = Exception("DynamoDB error")
        _record_failed_attempt("test@example.com", "1.2.3.4")  # Should not raise

    @patch("portal.backend.src.api.auth.portal_table")
    def test_email_normalized_to_lowercase(self, mock_table):
        """Email should be lowercased for consistent tracking."""
        from portal.backend.src.api.auth import _record_failed_attempt

        mock_table.get_item.return_value = {}
        _record_failed_attempt("Test@Example.COM", "1.2.3.4")

        call_args = mock_table.put_item.call_args[1]["Item"]
        assert call_args["PK"] == "BRUTEFORCE#test@example.com"
        assert call_args["email"] == "test@example.com"

    @patch("portal.backend.src.api.auth.portal_table")
    def test_ttl_set_for_auto_cleanup(self, mock_table):
        """Records should have TTL for automatic DynamoDB cleanup."""
        from portal.backend.src.api.auth import _record_failed_attempt

        mock_table.get_item.return_value = {}
        _record_failed_attempt("test@example.com", "1.2.3.4")

        call_args = mock_table.put_item.call_args[1]["Item"]
        assert "ttl" in call_args
        assert call_args["ttl"] > int(time.time())


class TestClearFailedAttempts:
    """Tests for _clear_failed_attempts() function."""

    @patch("portal.backend.src.api.auth.portal_table")
    def test_deletes_tracker_record(self, mock_table):
        """Successful login should delete the tracker."""
        from portal.backend.src.api.auth import _clear_failed_attempts

        _clear_failed_attempts("test@example.com")
        mock_table.delete_item.assert_called_once_with(
            Key={"PK": "BRUTEFORCE#test@example.com", "SK": "ATTEMPTS"}
        )

    @patch("portal.backend.src.api.auth.portal_table")
    def test_dynamo_error_does_not_raise(self, mock_table):
        """DynamoDB errors should be swallowed."""
        from portal.backend.src.api.auth import _clear_failed_attempts

        mock_table.delete_item.side_effect = Exception("DynamoDB error")
        _clear_failed_attempts("test@example.com")  # Should not raise


class TestBruteForceConstants:
    """Tests for brute force configuration constants."""

    def test_threshold_is_reasonable(self):
        from portal.backend.src.api.auth import BRUTE_FORCE_THRESHOLD

        assert 3 <= BRUTE_FORCE_THRESHOLD <= 10

    def test_window_is_reasonable(self):
        from portal.backend.src.api.auth import BRUTE_FORCE_WINDOW_SECONDS

        assert 300 <= BRUTE_FORCE_WINDOW_SECONDS <= 1800  # 5-30 min

    def test_lockout_is_reasonable(self):
        from portal.backend.src.api.auth import BRUTE_FORCE_LOCKOUT_SECONDS

        assert 300 <= BRUTE_FORCE_LOCKOUT_SECONDS <= 3600  # 5-60 min
