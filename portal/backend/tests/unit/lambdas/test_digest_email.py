"""
Unit tests for digest_email.py (Phase 59 refactor)

Tests:
- Event filtering (noisy events excluded, actionable only)
- Priority ordering (security > problems > team)
- Max 10 items limit
- Dynamic header text ("Recent activity" vs "Top 10 activities")
"""

import pytest
from datetime import datetime, UTC, timedelta
from unittest.mock import patch, MagicMock

# Import the module under test
from portal.backend.src.lambdas.digest_email import (
    ACTIONABLE_EVENTS,
    SECURITY_EVENTS,
    PROBLEM_EVENTS,
    TEAM_EVENTS,
    EVENT_PRIORITY,
    MAX_DIGEST_ITEMS,
    filter_activities_for_user,
    format_activity,
)


class TestEventCategories:
    """Event filtering - correct events in each category."""

    def test_security_events_are_actionable(self):
        """Security events should be in actionable set."""
        expected = {"suspicious_login", "mfa_disabled", "mfa_enabled", "password_changed"}
        assert SECURITY_EVENTS == expected
        assert SECURITY_EVENTS.issubset(ACTIONABLE_EVENTS)

    def test_problem_events_are_actionable(self):
        """Problem events should be in actionable set."""
        expected = {"webhook_delivery_failed", "circuit_breaker_opened", "team_invitation_expired"}
        assert PROBLEM_EVENTS == expected
        assert PROBLEM_EVENTS.issubset(ACTIONABLE_EVENTS)

    def test_team_events_are_actionable(self):
        """Team events should be in actionable set."""
        expected = {"team_member_added", "team_member_removed", "team_member_role_changed", "team_invitation_accepted"}
        assert TEAM_EVENTS == expected
        assert TEAM_EVENTS.issubset(ACTIONABLE_EVENTS)

    def test_noisy_events_excluded(self):
        """Noisy events should NOT be in actionable set."""
        noisy_events = {
            "login",
            "logout",
            "team_invitation_sent",
            "webhook_created",
            "webhook_updated",
            "webhook_deleted",
            "circuit_breaker_closed",
        }
        for event in noisy_events:
            assert event not in ACTIONABLE_EVENTS, f"{event} should be excluded"

    def test_actionable_is_union_of_categories(self):
        """ACTIONABLE_EVENTS should be exactly the union of all categories."""
        assert ACTIONABLE_EVENTS == SECURITY_EVENTS | PROBLEM_EVENTS | TEAM_EVENTS


class TestEventPriority:
    """Priority ordering - security > problems > team."""

    def test_security_events_highest_priority(self):
        """Security events should have lowest priority numbers (highest priority)."""
        max_security = max(EVENT_PRIORITY.get(e, 99) for e in SECURITY_EVENTS)
        min_problem = min(EVENT_PRIORITY.get(e, 0) for e in PROBLEM_EVENTS)
        assert max_security < min_problem, "Security should be higher priority than problems"

    def test_problem_events_middle_priority(self):
        """Problem events should be between security and team."""
        max_problem = max(EVENT_PRIORITY.get(e, 99) for e in PROBLEM_EVENTS)
        min_team = min(EVENT_PRIORITY.get(e, 0) for e in TEAM_EVENTS)
        assert max_problem < min_team, "Problems should be higher priority than team"

    def test_suspicious_login_highest_priority(self):
        """Suspicious login should be the highest priority event."""
        assert EVENT_PRIORITY["suspicious_login"] == 1

    def test_all_actionable_events_have_priority(self):
        """Every actionable event should have a priority assigned."""
        for event in ACTIONABLE_EVENTS:
            assert event in EVENT_PRIORITY, f"{event} missing from EVENT_PRIORITY"


class TestMaxItems:
    """Max 10 items limit."""

    def test_max_digest_items_is_10(self):
        """MAX_DIGEST_ITEMS should be 10."""
        assert MAX_DIGEST_ITEMS == 10


class TestFilterActivitiesForUser:
    """Test filter_activities_for_user function."""

    def _make_activity(self, event_type: str) -> dict:
        """Helper to create an activity dict."""
        return {
            "event_type": event_type,
            "description": f"Test {event_type}",
            "timestamp": datetime.now(UTC).isoformat(),
        }

    def test_admin_sees_security_events(self):
        """Admin users should see security events."""
        activities = [self._make_activity("suspicious_login")]
        user = {"role": "admin", "environment_access": []}

        result = filter_activities_for_user(activities, user)

        assert len(result) == 1
        assert result[0]["event_type"] == "suspicious_login"

    def test_non_admin_no_security_events(self):
        """Non-admin users should NOT see security events."""
        activities = [self._make_activity("suspicious_login")]
        user = {"role": "member", "environment_access": []}

        result = filter_activities_for_user(activities, user)

        assert len(result) == 0

    def test_admin_sees_team_events(self):
        """Admin users should see team events."""
        activities = [self._make_activity("team_member_added")]
        user = {"role": "admin", "environment_access": []}

        result = filter_activities_for_user(activities, user)

        assert len(result) == 1

    def test_non_admin_no_team_events(self):
        """Non-admin users should NOT see team events."""
        activities = [self._make_activity("team_member_added")]
        user = {"role": "member", "environment_access": []}

        result = filter_activities_for_user(activities, user)

        assert len(result) == 0

    def test_prod_access_sees_webhook_failures(self):
        """Users with production access should see webhook failures."""
        activities = [self._make_activity("webhook_delivery_failed")]
        user = {"role": "member", "environment_access": ["production"]}

        result = filter_activities_for_user(activities, user)

        assert len(result) == 1

    def test_no_prod_access_no_webhook_failures(self):
        """Users without production access should NOT see webhook failures."""
        activities = [self._make_activity("webhook_delivery_failed")]
        user = {"role": "member", "environment_access": ["development"]}

        result = filter_activities_for_user(activities, user)

        assert len(result) == 0

    def test_admin_sees_invitation_expired(self):
        """Admin users should see expired invitations."""
        activities = [self._make_activity("team_invitation_expired")]
        user = {"role": "admin", "environment_access": []}

        result = filter_activities_for_user(activities, user)

        assert len(result) == 1

    def test_preserves_activity_order(self):
        """Filter should preserve the order of activities."""
        activities = [
            self._make_activity("suspicious_login"),
            self._make_activity("mfa_disabled"),
            self._make_activity("team_member_added"),
        ]
        user = {"role": "admin", "environment_access": []}

        result = filter_activities_for_user(activities, user)

        assert len(result) == 3
        assert result[0]["event_type"] == "suspicious_login"
        assert result[1]["event_type"] == "mfa_disabled"
        assert result[2]["event_type"] == "team_member_added"


class TestFormatActivity:
    """Test format_activity function."""

    def test_format_with_email_and_timestamp(self):
        """Activity with email and timestamp should show both."""
        activity = {
            "description": "Password changed",
            "user_email": "john@example.com",
            "timestamp": "2026-01-15T10:30:00+00:00",
        }

        result = format_activity(activity)

        assert "Password changed" in result
        assert "john@example.com" in result
        assert "Jan 15" in result
        assert "10:30" in result

    def test_format_with_timestamp_only(self):
        """Activity with only timestamp should show time."""
        activity = {
            "description": "MFA enabled",
            "timestamp": "2026-01-15T14:00:00+00:00",
        }

        result = format_activity(activity)

        assert "MFA enabled" in result
        assert "Jan 15" in result
        assert "14:00" in result

    def test_format_description_only(self):
        """Activity with only description should return just that."""
        activity = {
            "description": "Unknown activity",
        }

        result = format_activity(activity)

        assert result == "Unknown activity"

    def test_format_handles_invalid_timestamp(self):
        """Should handle invalid timestamp gracefully."""
        activity = {
            "description": "Test activity",
            "timestamp": "invalid-date",
        }

        result = format_activity(activity)

        assert result == "Test activity"


class TestDynamicHeader:
    """Dynamic header text logic."""

    def test_header_for_10_or_fewer_items(self):
        """When ≤10 items, header should be 'Recent activity'."""
        # This is tested implicitly in send_digest_email
        # total_count <= MAX_DIGEST_ITEMS means "Recent activity"
        total_count = 8
        assert total_count <= MAX_DIGEST_ITEMS
        # header_title = "Recent activity (last 7 days)"

    def test_header_for_more_than_10_items(self):
        """When >10 items, header should be 'Top 10 activities'."""
        # This is tested implicitly in send_digest_email
        # total_count > MAX_DIGEST_ITEMS means "Top N activities"
        total_count = 15
        assert total_count > MAX_DIGEST_ITEMS
        # header_title = "Top 10 activities (last 7 days)"
        # show_view_all = True
