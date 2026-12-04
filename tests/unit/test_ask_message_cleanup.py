"""
Unit Tests for Ask Message Cleanup Functionality

Tests:
- _handle_ask_message_cleanup handles 'immediate' by deleting message
- _handle_ask_message_cleanup does nothing for 'never', 'hourly', 'daily'
  (those are handled by the hourly cleanup job based on askCleanupAfter set at creation)
- Immediate cleanup sets DynamoDB TTL on the record
- TTL not set when delete fails or cleanup is not immediate
- context_payload stripped after Slack delivery (repo handles missing field)

The new design:
- askCleanupAfter is set at request CREATION time (in websocket_default.py)
- immediate/hourly: created_at + 1h
- daily: created_at + 24h
- never: no askCleanupAfter

When answered:
- immediate: delete message right away, set TTL (tested here)
- others: do nothing (hourly job handles it)

When expired:
- hourly job deletes based on askCleanupAfter, sets TTL
"""

import time
from unittest.mock import MagicMock, patch

import pytest


class TestHandleAskMessageCleanup:
    """Test _handle_ask_message_cleanup function."""

    def test_immediate_cleanup_deletes_message(self):
        """Test 'immediate' cleanup deletes the Slack message when answered."""
        from src.lambdas.slack_events import _handle_ask_message_cleanup

        mock_request = MagicMock()
        mock_request.request_id = "ask_test123"
        mock_request.ask_message_cleanup = "immediate"

        with patch("src.services.ask_slack_service.delete_message_sync") as mock_delete:
            mock_delete.return_value = {"ok": True}

            _handle_ask_message_cleanup(
                request=mock_request,
                company_id="comp_test",
                channel_id="C123456",
                message_ts="1234567890.123456",
            )

            mock_delete.assert_called_once_with(
                "comp_test", "C123456", "1234567890.123456"
            )

    def test_never_cleanup_does_nothing(self):
        """Test 'never' cleanup does nothing (no deletion)."""
        from src.lambdas.slack_events import _handle_ask_message_cleanup

        mock_request = MagicMock()
        mock_request.request_id = "ask_test123"
        mock_request.ask_message_cleanup = "never"

        with patch("src.services.ask_slack_service.delete_message_sync") as mock_delete:
            _handle_ask_message_cleanup(
                request=mock_request,
                company_id="comp_test",
                channel_id="C123456",
                message_ts="1234567890.123456",
            )

            # Should not delete - hourly job handles cleanup based on askCleanupAfter=None
            mock_delete.assert_not_called()

    def test_hourly_cleanup_does_nothing_at_answer_time(self):
        """Test 'hourly' cleanup does nothing at answer time (hourly job handles it)."""
        from src.lambdas.slack_events import _handle_ask_message_cleanup

        mock_request = MagicMock()
        mock_request.request_id = "ask_test123"
        mock_request.ask_message_cleanup = "hourly"

        with patch("src.services.ask_slack_service.delete_message_sync") as mock_delete:
            _handle_ask_message_cleanup(
                request=mock_request,
                company_id="comp_test",
                channel_id="C123456",
                message_ts="1234567890.123456",
            )

            # Should not delete at answer time - hourly job handles cleanup
            mock_delete.assert_not_called()

    def test_daily_cleanup_does_nothing_at_answer_time(self):
        """Test 'daily' cleanup does nothing at answer time (hourly job handles it)."""
        from src.lambdas.slack_events import _handle_ask_message_cleanup

        mock_request = MagicMock()
        mock_request.request_id = "ask_test123"
        mock_request.ask_message_cleanup = "daily"

        with patch("src.services.ask_slack_service.delete_message_sync") as mock_delete:
            _handle_ask_message_cleanup(
                request=mock_request,
                company_id="comp_test",
                channel_id="C123456",
                message_ts="1234567890.123456",
            )

            # Should not delete at answer time - hourly job handles cleanup
            mock_delete.assert_not_called()

    def test_defaults_to_daily_behavior_when_not_set(self):
        """Test that cleanup defaults to 'daily' behavior when not set on request."""
        from src.lambdas.slack_events import _handle_ask_message_cleanup

        mock_request = MagicMock(spec=[])  # No ask_message_cleanup attribute
        mock_request.request_id = "ask_test123"

        with patch("src.services.ask_slack_service.delete_message_sync") as mock_delete:
            _handle_ask_message_cleanup(
                request=mock_request,
                company_id="comp_test",
                channel_id="C123456",
                message_ts="1234567890.123456",
            )

            # Should default to daily behavior (no immediate delete)
            mock_delete.assert_not_called()

    def test_handles_delete_error_gracefully(self):
        """Test that delete errors are handled gracefully (don't fail the answer)."""
        from src.lambdas.slack_events import _handle_ask_message_cleanup

        mock_request = MagicMock()
        mock_request.request_id = "ask_test123"
        mock_request.ask_message_cleanup = "immediate"

        with patch("src.services.ask_slack_service.delete_message_sync") as mock_delete:
            mock_delete.side_effect = Exception("Slack API error")

            # Should not raise - just log warning
            _handle_ask_message_cleanup(
                request=mock_request,
                company_id="comp_test",
                channel_id="C123456",
                message_ts="1234567890.123456",
            )

            mock_delete.assert_called_once()

    def test_immediate_cleanup_sets_ttl(self):
        """Immediate cleanup sets DynamoDB TTL (7 days) after successful delete."""
        from src.lambdas.slack_events import _handle_ask_message_cleanup

        mock_request = MagicMock()
        mock_request.request_id = "ask_test123"
        mock_request.ask_message_cleanup = "immediate"

        mock_repo = MagicMock()

        with patch("src.services.ask_slack_service.delete_message_sync") as mock_delete:
            mock_delete.return_value = {"ok": True}

            before = int(time.time())
            _handle_ask_message_cleanup(
                request=mock_request,
                company_id="comp_test",
                channel_id="C123456",
                message_ts="1234567890.123456",
                request_repo=mock_repo,
            )
            after = int(time.time())

            # Verify TTL was set via request_repo.update()
            mock_repo.update.assert_called_once()
            call_kwargs = mock_repo.update.call_args
            assert call_kwargs[1]["request_id"] == "ask_test123"
            assert call_kwargs[1]["company_id"] == "comp_test"
            ttl_value = call_kwargs[1]["updates"]["ttl"]
            # TTL should be ~7 days from now
            seven_days = 7 * 24 * 60 * 60
            assert before + seven_days <= ttl_value <= after + seven_days

    def test_immediate_cleanup_no_ttl_when_delete_fails(self):
        """TTL should NOT be set when Slack message deletion fails."""
        from src.lambdas.slack_events import _handle_ask_message_cleanup

        mock_request = MagicMock()
        mock_request.request_id = "ask_test123"
        mock_request.ask_message_cleanup = "immediate"

        mock_repo = MagicMock()

        with patch("src.services.ask_slack_service.delete_message_sync") as mock_delete:
            mock_delete.return_value = {"ok": False, "error": "message_not_found"}

            _handle_ask_message_cleanup(
                request=mock_request,
                company_id="comp_test",
                channel_id="C123456",
                message_ts="1234567890.123456",
                request_repo=mock_repo,
            )

            # TTL should NOT be set since delete failed
            mock_repo.update.assert_not_called()

    def test_non_immediate_cleanup_no_ttl(self):
        """TTL should NOT be set for non-immediate cleanup modes."""
        from src.lambdas.slack_events import _handle_ask_message_cleanup

        mock_repo = MagicMock()

        for cleanup_mode in ("daily", "hourly", "never"):
            mock_request = MagicMock()
            mock_request.request_id = "ask_test123"
            mock_request.ask_message_cleanup = cleanup_mode
            mock_repo.reset_mock()

            with patch("src.services.ask_slack_service.delete_message_sync") as mock_delete:
                _handle_ask_message_cleanup(
                    request=mock_request,
                    company_id="comp_test",
                    channel_id="C123456",
                    message_ts="1234567890.123456",
                    request_repo=mock_repo,
                )

                # No TTL for non-immediate modes (hourly job handles it)
                mock_repo.update.assert_not_called()

    def test_immediate_cleanup_no_repo_still_works(self):
        """Immediate cleanup works without request_repo (backwards compat)."""
        from src.lambdas.slack_events import _handle_ask_message_cleanup

        mock_request = MagicMock()
        mock_request.request_id = "ask_test123"
        mock_request.ask_message_cleanup = "immediate"

        with patch("src.services.ask_slack_service.delete_message_sync") as mock_delete:
            mock_delete.return_value = {"ok": True}

            # No request_repo passed — should not raise
            _handle_ask_message_cleanup(
                request=mock_request,
                company_id="comp_test",
                channel_id="C123456",
                message_ts="1234567890.123456",
            )

            mock_delete.assert_called_once()


class TestContextPayloadStripping:
    """Test that context_payload can be missing after stripping."""

    def test_repo_handles_missing_context_payload(self):
        """_item_to_decision_request handles stripped context_payload."""
        from src.repositories.request_repo import DecisionRequestRepository

        repo = DecisionRequestRepository.__new__(DecisionRequestRepository)

        item = {
            "request_id": "ask_test123",
            "project_id": "ask",
            "company_id": "comp_test",
            # context_payload intentionally missing (stripped after delivery)
            "status": "answered",
            "urgency": "standard",
            "created_at": "2026-02-21T00:00:00+00:00",
            "expires_at": "2026-02-21T01:00:00+00:00",
            "escalate_at": "2026-02-21T00:30:00+00:00",
        }

        result = repo._item_to_decision_request(item)
        assert result.context_payload == {}
        assert result.request_id == "ask_test123"

    def test_repo_handles_present_context_payload(self):
        """_item_to_decision_request still works with context_payload present."""
        from src.repositories.request_repo import DecisionRequestRepository

        repo = DecisionRequestRepository.__new__(DecisionRequestRepository)

        item = {
            "request_id": "ask_test456",
            "project_id": "ask",
            "company_id": "comp_test",
            "context_payload": {"request_type": "ask", "project": "My Project"},
            "status": "pending",
            "urgency": "standard",
            "created_at": "2026-02-21T00:00:00+00:00",
            "expires_at": "2026-02-21T01:00:00+00:00",
            "escalate_at": "2026-02-21T00:30:00+00:00",
        }

        result = repo._item_to_decision_request(item)
        assert result.context_payload == {"request_type": "ask", "project": "My Project"}
