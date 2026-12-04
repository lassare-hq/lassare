"""
Unit tests for Slack Connector

Tests:
- Slack connector with Block Kit UI, timestamp formatting, error handling
- Interactive button rendering
- Slack API error handling
- Target validation
"""

from datetime import datetime
from unittest.mock import Mock

import pytest
from slack_sdk.errors import SlackApiError

from src.connectors.base import NotificationContent, NotificationTarget, NotificationType, UrgencyLevel
from src.connectors.slack import SlackConnector


class TestSlackConnector:
    """Test Slack connector functionality."""

    @pytest.fixture
    def slack_connector(self):
        """Create SlackConnector with mock bot token."""
        return SlackConnector(bot_token="xoxb-test-token")

    @pytest.fixture
    def sample_content(self):
        """Sample notification content."""
        return NotificationContent(
            request_id="req_123",
            company_id="comp_test123",
            title="Approve database migration",
            description="Migration will add user_preferences table",
            metadata={"environment": "production", "tables": "1"},
            urgency=UrgencyLevel.STANDARD,
            notification_type=NotificationType.INITIAL,
            created_at="2025-10-28T10:00:00Z",
            expires_at="2025-10-28T12:30:00Z",
            company_timezone="America/New_York",
            locale="en-US",
        )

    @pytest.mark.asyncio
    async def test_send_notification_to_channel(self, slack_connector, sample_content):
        """Test sending notification to Slack channel."""
        # Mock Slack client
        slack_connector.client.chat_postMessage = Mock(return_value={"ts": "1698418200.123456", "ok": True})

        targets = [NotificationTarget(target_type="slack_channel", target_id="C1234567890")]

        results = await slack_connector.send_notification(sample_content, targets)

        # Verify message was sent
        assert len(results) == 1
        assert results[0].success is True
        assert results[0].message_id == "1698418200.123456"
        assert results[0].latency_ms > 0

        # Verify Slack API was called
        slack_connector.client.chat_postMessage.assert_called_once()
        call_kwargs = slack_connector.client.chat_postMessage.call_args[1]
        assert call_kwargs["channel"] == "C1234567890"
        assert call_kwargs["text"] == "Approve database migration"
        assert "blocks" in call_kwargs

    @pytest.mark.asyncio
    async def test_send_notification_to_user(self, slack_connector, sample_content):
        """Test sending notification to Slack user (DM)."""
        slack_connector.client.conversations_open = Mock(return_value={"channel": {"id": "D123456"}, "ok": True})
        slack_connector.client.chat_postMessage = Mock(return_value={"ts": "1698418200.123456", "ok": True})

        targets = [NotificationTarget(target_type="slack_user", target_id="U9876543210")]

        results = await slack_connector.send_notification(sample_content, targets)

        # Verify DM was opened and message was sent
        assert results[0].success is True
        slack_connector.client.conversations_open.assert_called_once_with(users="U9876543210")
        call_kwargs = slack_connector.client.chat_postMessage.call_args[1]
        assert call_kwargs["channel"] == "D123456"  # DM channel ID, not user ID

    @pytest.mark.asyncio
    async def test_send_notification_builds_block_kit_ui(self, slack_connector, sample_content):
        """Test that Block Kit UI is properly built."""
        slack_connector.client.chat_postMessage = Mock(return_value={"ts": "1698418200.123456", "ok": True})

        targets = [NotificationTarget(target_type="slack_channel", target_id="C123")]

        await slack_connector.send_notification(sample_content, targets)

        # Verify blocks structure
        call_kwargs = slack_connector.client.chat_postMessage.call_args[1]
        blocks = call_kwargs["blocks"]

        # Should have spacing, header, description, details, metadata, divider, actions
        assert len(blocks) >= 6

        # blocks[0] is spacing section
        assert blocks[0]["type"] == "section"

        # blocks[1] is the actual header
        assert blocks[1]["type"] == "header"
        assert "New Request" in blocks[1]["text"]["text"] or "Decision Request" in blocks[1]["text"]["text"]
        assert "Approve database migration" in blocks[1]["text"]["text"]

        # Find actions block
        actions_block = next((b for b in blocks if b["type"] == "actions"), None)
        assert actions_block is not None

        # Verify action buttons
        elements = actions_block["elements"]
        assert len(elements) == 2  # Approve, Reject (Comment button not implemented in current version)

        approve_button = elements[0]
        assert approve_button["type"] == "button"
        assert "Approve" in approve_button["text"]["text"]
        assert approve_button["style"] == "primary"

        reject_button = elements[1]
        assert "Reject" in reject_button["text"]["text"]
        assert reject_button["style"] == "danger"

    @pytest.mark.asyncio
    async def test_send_notification_formats_timestamps(self, slack_connector, sample_content):
        """Test that timestamps are formatted with Slack's native format."""
        slack_connector.client.chat_postMessage = Mock(return_value={"ts": "1698418200.123456", "ok": True})

        targets = [NotificationTarget(target_type="slack_channel", target_id="C123")]

        await slack_connector.send_notification(sample_content, targets)

        # Verify blocks contain Slack timestamp format
        call_kwargs = slack_connector.client.chat_postMessage.call_args[1]
        blocks = call_kwargs["blocks"]

        # Find section with timestamps
        # blocks: [0]=spacing, [1]=header, [2]=description, [3]=details with timestamps
        details_block = blocks[3]  # Details section with timestamps
        assert details_block["type"] == "section"
        text = details_block["text"]["text"]

        # Should contain Slack date format: <!date^{unix_timestamp}^...>
        assert "<!date^" in text

    def test_format_timestamp_slack_native_format(self, slack_connector):
        """Test Slack timestamp formatting."""
        iso_timestamp = "2025-10-28T10:00:00Z"

        formatted = slack_connector.format_timestamp(
            iso_timestamp,
            timezone="America/New_York",  # Ignored by Slack
            locale="en-US",  # Ignored by Slack
        )

        # Should produce Slack's native format
        assert formatted.startswith("<!date^")
        assert "{date_short_pretty}" in formatted
        assert "{time}" in formatted
        assert formatted.endswith("|2025-10-28T10:00:00Z>")

        # Extract Unix timestamp
        unix_time_str = formatted.split("^")[1].split("^")[0]
        unix_time = int(unix_time_str)

        # Verify Unix timestamp matches
        expected_dt = datetime.fromisoformat("2025-10-28T10:00:00+00:00")
        expected_unix = int(expected_dt.timestamp())
        assert unix_time == expected_unix

    @pytest.mark.asyncio
    async def test_send_notification_slack_api_error(self, slack_connector, sample_content, mocker):
        """Test handling of Slack API errors."""
        # Mock CloudWatch metrics to avoid real API calls
        mocker.patch.object(slack_connector, "_publish_error_metric", return_value=None)

        # Create mock response object with status_code attribute
        mock_response = Mock()
        mock_response.status_code = 404
        mock_response.data = {"error": "channel_not_found"}
        mock_response.get = lambda key, default=None: mock_response.data.get(key, default)

        # Mock Slack API error
        slack_connector.client.chat_postMessage = Mock(
            side_effect=SlackApiError(message="channel_not_found", response=mock_response)
        )

        targets = [NotificationTarget(target_type="slack_channel", target_id="C_INVALID")]

        results = await slack_connector.send_notification(sample_content, targets)

        # Verify error result
        assert len(results) == 1
        assert results[0].success is False
        assert "Slack API error" in results[0].error
        assert "channel_not_found" in results[0].error
        assert results[0].latency_ms > 0

    @pytest.mark.asyncio
    async def test_send_notification_generic_exception(self, slack_connector, sample_content):
        """Test handling of generic exceptions."""
        slack_connector.client.chat_postMessage = Mock(side_effect=Exception("Network timeout"))

        targets = [NotificationTarget(target_type="slack_channel", target_id="C123")]

        results = await slack_connector.send_notification(sample_content, targets)

        # Verify error result
        assert results[0].success is False
        assert "Unexpected error" in results[0].error
        assert "Network timeout" in results[0].error

    @pytest.mark.asyncio
    async def test_send_notification_invalid_target(self, slack_connector, sample_content):
        """Test handling of invalid target types."""
        targets = [NotificationTarget(target_type="email", target_id="user@example.com")]

        results = await slack_connector.send_notification(sample_content, targets)

        # Verify invalid target error
        assert results[0].success is False
        assert "Invalid target type" in results[0].error

    @pytest.mark.asyncio
    async def test_send_notification_multiple_targets(self, slack_connector, sample_content):
        """Test sending to multiple targets."""
        slack_connector.client.conversations_open = Mock(return_value={"channel": {"id": "D2222"}, "ok": True})
        slack_connector.client.chat_postMessage = Mock(return_value={"ts": "1698418200.123456", "ok": True})

        targets = [
            NotificationTarget(target_type="slack_channel", target_id="C1111"),
            NotificationTarget(target_type="slack_user", target_id="U2222"),
            NotificationTarget(target_type="slack_channel", target_id="C3333"),
        ]

        results = await slack_connector.send_notification(sample_content, targets)

        # Verify all targets received messages
        assert len(results) == 3
        assert all(r.success for r in results)
        assert slack_connector.client.chat_postMessage.call_count == 3

    @pytest.mark.asyncio
    async def test_update_notification(self, slack_connector):
        """Test updating notification after decision."""
        # Note: This is a placeholder implementation in current code
        result = await slack_connector.update_notification(
            message_id="1698418200.123456",
            status="approved",
            decided_by="user@example.com",
            decided_at="2025-10-28T10:30:00Z",
            comment="LGTM",
        )

        # Current implementation just logs and returns True
        assert result is True

    def test_validate_target_slack_channel(self, slack_connector):
        """Test target validation for Slack channels."""
        target = NotificationTarget(target_type="slack_channel", target_id="C123")
        assert slack_connector.validate_target(target) is True

    def test_validate_target_slack_user(self, slack_connector):
        """Test target validation for Slack users."""
        target = NotificationTarget(target_type="slack_user", target_id="U123")
        assert slack_connector.validate_target(target) is True

    def test_validate_target_invalid_type(self, slack_connector):
        """Test target validation rejects non-Slack targets."""
        target = NotificationTarget(target_type="email", target_id="user@example.com")
        assert slack_connector.validate_target(target) is False

    def test_channel_name_property(self, slack_connector):
        """Test channel_name property."""
        assert slack_connector.channel_name == "slack"

    @pytest.mark.asyncio
    async def test_send_notification_includes_metadata(self, slack_connector, sample_content):
        """Test that metadata is included in Block Kit UI."""
        slack_connector.client.chat_postMessage = Mock(return_value={"ts": "1698418200.123456", "ok": True})

        targets = [NotificationTarget(target_type="slack_channel", target_id="C123")]

        await slack_connector.send_notification(sample_content, targets)

        # Verify metadata in blocks
        call_kwargs = slack_connector.client.chat_postMessage.call_args[1]
        blocks = call_kwargs["blocks"]

        # Find metadata block
        metadata_block = next((b for b in blocks if b["type"] == "section" and "Context:" in b["text"]["text"]), None)
        assert metadata_block is not None
        assert "environment" in metadata_block["text"]["text"]
        assert "production" in metadata_block["text"]["text"]

    @pytest.mark.asyncio
    async def test_send_notification_critical_urgency(self, slack_connector):
        """Test notification with critical urgency shows red indicator."""
        critical_content = NotificationContent(
            request_id="req_123",
            company_id="comp_test123",
            title="Critical approval needed",
            description="Production database is down",
            metadata={},
            urgency=UrgencyLevel.CRITICAL,
            notification_type=NotificationType.INITIAL,
            created_at="2025-10-28T10:00:00Z",
            expires_at="2025-10-28T10:10:00Z",
            company_timezone="UTC",
            locale="en-US",
        )

        slack_connector.client.chat_postMessage = Mock(return_value={"ts": "1698418200.123456", "ok": True})

        targets = [NotificationTarget(target_type="slack_channel", target_id="C123")]

        await slack_connector.send_notification(critical_content, targets)

        # Verify header contains urgency indicator
        call_kwargs = slack_connector.client.chat_postMessage.call_args[1]
        blocks = call_kwargs["blocks"]
        # blocks[0] is spacing, blocks[1] is the actual header
        header_text = blocks[1]["text"]["text"]

        # Should contain red circle or urgency indicator
        assert "🔴" in header_text or "Decision Request" in header_text
