"""
Unit Tests for Slack Error Handling

- Unit tests for each Slack error code path

Tests:
- Permanent errors (account_inactive, invalid_auth, channel_not_found, not_in_channel, is_archived, msg_too_long)
- Temporary errors (rate_limited, internal_error)
- Error categorization logic
- CloudWatch metric publishing
"""

from unittest.mock import Mock, patch

import pytest
from slack_sdk.errors import SlackApiError

from src.connectors.base import NotificationContent, NotificationTarget, UrgencyLevel
from src.connectors.slack import SlackConnector


@pytest.fixture
def slack_connector():
    """Create SlackConnector instance for testing."""
    return SlackConnector(bot_token="xoxb-test-token", workspace_id="T123456")


@pytest.fixture
def notification_content():
    """Create sample notification content."""
    return NotificationContent(
        request_id="req_test123",
        company_id="comp_test123",
        title="Test Approval Request",
        description="Please approve this test request",
        urgency=UrgencyLevel.STANDARD,
        created_at="2025-10-31T10:00:00Z",
        expires_at="2025-10-31T11:00:00Z",
        company_timezone="America/New_York",
        locale="en_US",
        notification_type="initial",
        metadata={"test": "data"},
    )


@pytest.fixture
def slack_target():
    """Create Slack notification target."""
    return NotificationTarget(target_type="slack_channel", target_id="C987654321")


class TestSlackErrorCategorization:
    """Test error categorization logic."""

    def test_permanent_errors(self, slack_connector):
        """Test that permanent errors are categorized correctly."""
        permanent_errors = [
            "account_inactive",
            "invalid_auth",
            "channel_not_found",
            "not_in_channel",
            "is_archived",
            "msg_too_long",
        ]

        for error_code in permanent_errors:
            category = slack_connector._categorize_error(error_code)
            assert category == "permanent", f"{error_code} should be permanent"

    def test_temporary_errors(self, slack_connector):
        """Test that temporary errors are categorized correctly."""
        temporary_errors = ["rate_limited", "internal_error"]

        for error_code in temporary_errors:
            category = slack_connector._categorize_error(error_code)
            assert category == "temporary", f"{error_code} should be temporary"

    def test_unknown_error_defaults_to_temporary(self, slack_connector):
        """Test that unknown errors default to temporary (safe default)."""
        category = slack_connector._categorize_error("unknown_error_code")
        assert category == "temporary"


class TestSlackPermanentErrors:
    """Test handling of permanent Slack errors."""

    @pytest.mark.asyncio
    async def test_account_inactive_error(self, slack_connector, notification_content, slack_target):
        """Test handling of account_inactive error (workspace deauthorized)."""
        with patch.object(slack_connector.client, "chat_postMessage") as mock_post:
            # Simulate account_inactive error
            mock_response = Mock()
            mock_response.get.return_value = "account_inactive"
            mock_response.status_code = 403
            mock_post.side_effect = SlackApiError("Error", mock_response)

            with patch.object(slack_connector, "_publish_error_metric") as mock_metric:
                results = await slack_connector.send_notification(notification_content, [slack_target])

                assert len(results) == 1
                assert results[0].success is False
                assert "account_inactive" in results[0].error
                assert "permanent" in results[0].error

                # Verify metric was published
                mock_metric.assert_called_once()
                call_args = mock_metric.call_args[1]
                assert call_args["error_code"] == "account_inactive"
                assert call_args["error_category"] == "permanent"

    @pytest.mark.asyncio
    async def test_invalid_auth_error(self, slack_connector, notification_content, slack_target):
        """Test handling of invalid_auth error (bot token invalid)."""
        with patch.object(slack_connector.client, "chat_postMessage") as mock_post:
            mock_response = Mock()
            mock_response.get.return_value = "invalid_auth"
            mock_response.status_code = 401
            mock_post.side_effect = SlackApiError("Error", mock_response)

            with patch.object(slack_connector, "_publish_error_metric") as mock_metric:
                results = await slack_connector.send_notification(notification_content, [slack_target])

                assert len(results) == 1
                assert results[0].success is False
                assert "invalid_auth" in results[0].error
                mock_metric.assert_called_once()

    @pytest.mark.asyncio
    async def test_channel_not_found_error(self, slack_connector, notification_content, slack_target):
        """Test handling of channel_not_found error."""
        with patch.object(slack_connector.client, "chat_postMessage") as mock_post:
            mock_response = Mock()
            mock_response.get.return_value = "channel_not_found"
            mock_response.status_code = 404
            mock_post.side_effect = SlackApiError("Error", mock_response)

            with patch.object(slack_connector, "_publish_error_metric"):
                results = await slack_connector.send_notification(notification_content, [slack_target])

                assert len(results) == 1
                assert results[0].success is False
                assert "channel_not_found" in results[0].error
                assert "permanent" in results[0].error

    @pytest.mark.asyncio
    async def test_not_in_channel_error(self, slack_connector, notification_content, slack_target):
        """Test handling of not_in_channel error (bot not invited)."""
        with patch.object(slack_connector.client, "chat_postMessage") as mock_post:
            mock_response = Mock()
            mock_response.get.return_value = "not_in_channel"
            mock_response.status_code = 403
            mock_post.side_effect = SlackApiError("Error", mock_response)

            with patch.object(slack_connector, "_publish_error_metric"):
                results = await slack_connector.send_notification(notification_content, [slack_target])

                assert len(results) == 1
                assert results[0].success is False
                assert "not_in_channel" in results[0].error

    @pytest.mark.asyncio
    async def test_is_archived_error(self, slack_connector, notification_content, slack_target):
        """Test handling of is_archived error (channel archived)."""
        with patch.object(slack_connector.client, "chat_postMessage") as mock_post:
            mock_response = Mock()
            mock_response.get.return_value = "is_archived"
            mock_response.status_code = 403
            mock_post.side_effect = SlackApiError("Error", mock_response)

            with patch.object(slack_connector, "_publish_error_metric"):
                results = await slack_connector.send_notification(notification_content, [slack_target])

                assert len(results) == 1
                assert results[0].success is False
                assert "is_archived" in results[0].error
                assert "permanent" in results[0].error

    @pytest.mark.asyncio
    async def test_msg_too_long_error(self, slack_connector, notification_content, slack_target):
        """Test handling of msg_too_long error (validation error)."""
        with patch.object(slack_connector.client, "chat_postMessage") as mock_post:
            mock_response = Mock()
            mock_response.get.return_value = "msg_too_long"
            mock_response.status_code = 400
            mock_post.side_effect = SlackApiError("Error", mock_response)

            with patch.object(slack_connector, "_publish_error_metric"):
                results = await slack_connector.send_notification(notification_content, [slack_target])

                assert len(results) == 1
                assert results[0].success is False
                assert "msg_too_long" in results[0].error
                assert "permanent" in results[0].error


class TestSlackTemporaryErrors:
    """Test handling of temporary Slack errors."""

    @pytest.mark.asyncio
    async def test_internal_error(self, slack_connector, notification_content, slack_target):
        """Test handling of internal_error (Slack API internal error)."""
        with patch.object(slack_connector.client, "chat_postMessage") as mock_post:
            mock_response = Mock()
            mock_response.get.return_value = "internal_error"
            mock_response.status_code = 500
            mock_post.side_effect = SlackApiError("Error", mock_response)

            with patch.object(slack_connector, "_publish_error_metric") as mock_metric:
                results = await slack_connector.send_notification(notification_content, [slack_target])

                assert len(results) == 1
                assert results[0].success is False
                assert "internal_error" in results[0].error
                assert "temporary" in results[0].error

                # Verify error categorized as temporary
                mock_metric.assert_called_once()
                call_args = mock_metric.call_args[1]
                assert call_args["error_category"] == "temporary"


class TestCloudWatchMetrics:
    """Test CloudWatch metric publishing."""

    @pytest.mark.asyncio
    async def test_metric_published_on_error(self, slack_connector, notification_content, slack_target):
        """Test that CloudWatch metric is published when error occurs."""
        with patch.object(slack_connector.client, "chat_postMessage") as mock_post:
            mock_response = Mock()
            mock_response.get.return_value = "channel_not_found"
            mock_response.status_code = 404
            mock_post.side_effect = SlackApiError("Error", mock_response)

            with patch("src.connectors.slack.cloudwatch") as mock_cloudwatch:
                await slack_connector.send_notification(notification_content, [slack_target])

                # Verify CloudWatch metric was published
                mock_cloudwatch.put_metric_data.assert_called_once()
                call_args = mock_cloudwatch.put_metric_data.call_args[1]

                assert call_args["Namespace"] == "Lassare/Slack"
                metric_data = call_args["MetricData"][0]
                assert metric_data["MetricName"] == "NotificationError"
                assert metric_data["Value"] == 1
                assert metric_data["Unit"] == "Count"

                # Verify dimensions
                dimensions = {d["Name"]: d["Value"] for d in metric_data["Dimensions"]}
                assert dimensions["ErrorCode"] == "channel_not_found"
                assert dimensions["ErrorCategory"] == "permanent"
                assert dimensions["WorkspaceId"] == "T123456"

    def test_metric_publish_failure_doesnt_break_notification(self, slack_connector):
        """Test that metric publish failure doesn't break notification flow."""
        with patch("src.connectors.slack.cloudwatch") as mock_cloudwatch:
            mock_cloudwatch.put_metric_data.side_effect = Exception("CloudWatch unavailable")

            # Should not raise exception
            slack_connector._publish_error_metric(
                error_code="test_error", error_category="permanent", workspace_id="T123456", request_id="req_test"
            )


class TestErrorLogging:
    """Test comprehensive error logging."""

    @pytest.mark.asyncio
    async def test_error_logged_with_context(self, slack_connector, notification_content, slack_target, caplog):
        """Test that errors are logged with full context."""
        with patch.object(slack_connector.client, "chat_postMessage") as mock_post:
            mock_response = Mock()
            mock_response.get.return_value = "invalid_auth"
            mock_response.status_code = 401
            mock_post.side_effect = SlackApiError("Error", mock_response)

            with patch.object(slack_connector, "_publish_error_metric"):
                await slack_connector.send_notification(notification_content, [slack_target])

                # Verify comprehensive logging
                assert any(
                    "invalid_auth" in record.message and "permanent" in record.message for record in caplog.records
                )


class TestMultipleTargets:
    """Test error handling with multiple notification targets."""

    @pytest.mark.asyncio
    async def test_mixed_success_and_failure(self, slack_connector, notification_content):
        """Test handling of mixed success and failure across multiple targets."""
        targets = [
            NotificationTarget(target_type="slack_channel", target_id="C111111"),
            NotificationTarget(target_type="slack_channel", target_id="C222222"),
            NotificationTarget(target_type="slack_channel", target_id="C333333"),
        ]

        with patch.object(slack_connector.client, "chat_postMessage") as mock_post:
            # First target succeeds
            # Second target fails (channel_not_found)
            # Third target succeeds
            def side_effect(*args, **kwargs):
                channel = kwargs.get("channel")
                if channel == "C222222":
                    mock_response = Mock()
                    mock_response.get.return_value = "channel_not_found"
                    mock_response.status_code = 404
                    raise SlackApiError("Error", mock_response)
                return {"ts": "1234567890.123456", "ok": True}

            mock_post.side_effect = side_effect

            with patch.object(slack_connector, "_publish_error_metric") as mock_metric:
                results = await slack_connector.send_notification(notification_content, targets)

                assert len(results) == 3
                assert results[0].success is True
                assert results[1].success is False
                assert results[2].success is True

                # Verify metric only published for failed target
                mock_metric.assert_called_once()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
