"""
Unit tests for notification_worker webhook dispatch

Unit tests for notification_worker webhook dispatch
- Test webhook channel routing
- Test circuit breaker check
- Test audit logging
- Test _dispatch_to_webhook function
- Test _get_channel_type_from_user_id for webhook type
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.connectors.base import NotificationContent, NotificationType, UrgencyLevel


@pytest.fixture
def notification_content():
    """Create NotificationContent for testing."""
    return NotificationContent(
        request_id="req_abc123",
        company_id="comp_456",
        title="Test Decision Request",
        description="Please review this test request",
        metadata={},
        urgency=UrgencyLevel.STANDARD,
        notification_type=NotificationType.INITIAL,
        created_at="2025-12-09T10:00:00Z",
        expires_at="2025-12-09T12:00:00Z",
        company_timezone="America/New_York",
        locale="en-US",
    )


class TestGetChannelTypeFromUserId:
    """Test _get_channel_type_from_user_id function."""

    def test_webhook_channel_type(self):
        """Test webhook user_id detection."""
        from src.lambdas.notification_worker import _get_channel_type_from_user_id

        result = _get_channel_type_from_user_id("webhook:wh_abc123")
        assert result == "webhook"

    def test_email_channel_type(self):
        """Test email user_id detection."""
        from src.lambdas.notification_worker import _get_channel_type_from_user_id

        result = _get_channel_type_from_user_id("user@example.com")
        assert result == "email"

    def test_slack_user_channel_type(self):
        """Test slack_user user_id detection."""
        from src.lambdas.notification_worker import _get_channel_type_from_user_id

        result = _get_channel_type_from_user_id("slack_user:U123456789")
        assert result == "slack_user"

    def test_slack_channel_type(self):
        """Test slack channel user_id detection."""
        from src.lambdas.notification_worker import _get_channel_type_from_user_id

        result = _get_channel_type_from_user_id("slack:C123456789")
        assert result == "slack_channel"

    def test_unknown_channel_type(self):
        """Test unknown user_id format."""
        from src.lambdas.notification_worker import _get_channel_type_from_user_id

        result = _get_channel_type_from_user_id("unknown_format")
        assert result == "unknown"


class TestDispatchToWebhook:
    """Test _dispatch_to_webhook function."""

    @pytest.mark.asyncio
    async def test_dispatch_to_webhook_success(self, notification_content):
        """Test successful webhook dispatch."""
        from src.lambdas.notification_worker import _dispatch_to_webhook

        mock_webhook_config = {
            "url": "https://example.com/webhook",
            "secret": "test_secret",
            "enabled": True,
            "circuit_breaker_open": False,
        }

        with patch("boto3.resource") as mock_boto3, patch(
            "src.lambdas.notification_worker.create_webhook_connector"
        ) as mock_create_connector, patch(
            "src.lambdas.notification_worker.AuditService"
        ) as mock_audit_service:
            # Mock DynamoDB
            mock_table = MagicMock()
            mock_table.get_item.return_value = {"Item": mock_webhook_config}
            mock_dynamodb = MagicMock()
            mock_dynamodb.Table.return_value = mock_table
            mock_boto3.return_value = mock_dynamodb

            # Mock WebhookConnector
            mock_connector = MagicMock()
            mock_result = MagicMock()
            mock_result.success = True
            mock_result.latency_ms = 100.0
            mock_result.error = None
            mock_connector.send_notification = AsyncMock(return_value=[mock_result])
            mock_create_connector.return_value = mock_connector

            # Mock AuditService
            mock_audit_instance = MagicMock()
            mock_audit_service.return_value = mock_audit_instance

            result = await _dispatch_to_webhook(
                webhook_id="wh_123",
                content=notification_content,
                company_id="comp_456",
                project_id="proj_789",
            )

            assert result is True
            mock_create_connector.assert_called_once()
            mock_connector.send_notification.assert_called_once()

    @pytest.mark.asyncio
    async def test_dispatch_to_webhook_not_found(self, notification_content):
        """Test webhook dispatch when webhook not found."""
        from src.lambdas.notification_worker import _dispatch_to_webhook

        with patch("boto3.resource") as mock_boto3:
            # Mock DynamoDB - return no item
            mock_table = MagicMock()
            mock_table.get_item.return_value = {}
            mock_dynamodb = MagicMock()
            mock_dynamodb.Table.return_value = mock_table
            mock_boto3.return_value = mock_dynamodb

            result = await _dispatch_to_webhook(
                webhook_id="wh_nonexistent",
                content=notification_content,
                company_id="comp_456",
                project_id="proj_789",
            )

            assert result is False

    @pytest.mark.asyncio
    async def test_dispatch_to_webhook_disabled(self, notification_content):
        """Test webhook dispatch when webhook is disabled."""
        from src.lambdas.notification_worker import _dispatch_to_webhook

        mock_webhook_config = {
            "url": "https://example.com/webhook",
            "secret": "test_secret",
            "enabled": False,  # Disabled
            "circuit_breaker_open": False,
        }

        with patch("boto3.resource") as mock_boto3:
            mock_table = MagicMock()
            mock_table.get_item.return_value = {"Item": mock_webhook_config}
            mock_dynamodb = MagicMock()
            mock_dynamodb.Table.return_value = mock_table
            mock_boto3.return_value = mock_dynamodb

            result = await _dispatch_to_webhook(
                webhook_id="wh_123",
                content=notification_content,
                company_id="comp_456",
                project_id="proj_789",
            )

            assert result is False

    @pytest.mark.asyncio
    async def test_dispatch_to_webhook_circuit_breaker_open(self, notification_content):
        """Test webhook dispatch when circuit breaker is open."""
        from src.lambdas.notification_worker import _dispatch_to_webhook

        mock_webhook_config = {
            "url": "https://example.com/webhook",
            "secret": "test_secret",
            "enabled": True,
            "circuit_breaker_open": True,  # Open
        }

        with patch("boto3.resource") as mock_boto3:
            mock_table = MagicMock()
            mock_table.get_item.return_value = {"Item": mock_webhook_config}
            mock_dynamodb = MagicMock()
            mock_dynamodb.Table.return_value = mock_table
            mock_boto3.return_value = mock_dynamodb

            result = await _dispatch_to_webhook(
                webhook_id="wh_123",
                content=notification_content,
                company_id="comp_456",
                project_id="proj_789",
            )

            assert result is False

    @pytest.mark.asyncio
    async def test_dispatch_to_webhook_delivery_failure(self, notification_content):
        """Test webhook dispatch when delivery fails."""
        from src.lambdas.notification_worker import _dispatch_to_webhook

        mock_webhook_config = {
            "url": "https://example.com/webhook",
            "secret": "test_secret",
            "enabled": True,
            "circuit_breaker_open": False,
        }

        with patch("boto3.resource") as mock_boto3, patch(
            "src.lambdas.notification_worker.create_webhook_connector"
        ) as mock_create_connector, patch(
            "src.lambdas.notification_worker.AuditService"
        ) as mock_audit_service:
            # Mock DynamoDB
            mock_table = MagicMock()
            mock_table.get_item.return_value = {"Item": mock_webhook_config}
            mock_dynamodb = MagicMock()
            mock_dynamodb.Table.return_value = mock_table
            mock_boto3.return_value = mock_dynamodb

            # Mock WebhookConnector - return failure
            mock_connector = MagicMock()
            mock_result = MagicMock()
            mock_result.success = False
            mock_result.latency_ms = 500.0
            mock_result.error = "Connection refused"
            mock_connector.send_notification = AsyncMock(return_value=[mock_result])
            mock_create_connector.return_value = mock_connector

            # Mock AuditService
            mock_audit_instance = MagicMock()
            mock_audit_service.return_value = mock_audit_instance

            result = await _dispatch_to_webhook(
                webhook_id="wh_123",
                content=notification_content,
                company_id="comp_456",
                project_id="proj_789",
            )

            assert result is False


class TestDispatchToSingleTarget:
    """Test _dispatch_to_single_target function for webhook channel."""

    @pytest.mark.asyncio
    async def test_dispatch_to_single_target_webhook(self, notification_content):
        """Test dispatch to webhook via single target function."""
        from src.lambdas.notification_worker import _dispatch_to_single_target

        with patch("src.lambdas.notification_worker._dispatch_to_webhook") as mock_dispatch_webhook:
            mock_dispatch_webhook.return_value = True

            result = await _dispatch_to_single_target(
                user_id="webhook:wh_abc123",
                content=notification_content,
                company_id="comp_456",
                email_connector=None,
                project_id="proj_789",
            )

            assert result is True
            mock_dispatch_webhook.assert_called_once_with(
                "wh_abc123",  # webhook_id extracted from user_id
                notification_content,
                "comp_456",
                "proj_789",
            )

    @pytest.mark.asyncio
    async def test_dispatch_to_single_target_webhook_no_project_id(self, notification_content):
        """Test that webhook dispatch requires project_id."""
        from src.lambdas.notification_worker import _dispatch_to_single_target

        result = await _dispatch_to_single_target(
            user_id="webhook:wh_abc123",
            content=notification_content,
            company_id="comp_456",
            email_connector=None,
            project_id=None,  # Missing project_id
        )

        # Should fail gracefully without project_id
        assert result is False


class TestWebhookAuditLogging:
    """Test audit logging for webhook delivery."""

    @pytest.mark.asyncio
    async def test_audit_log_on_success(self, notification_content):
        """Test that audit entry is logged on successful delivery."""
        from src.lambdas.notification_worker import _dispatch_to_webhook

        mock_webhook_config = {
            "url": "https://example.com/webhook",
            "secret": "test_secret",
            "enabled": True,
            "circuit_breaker_open": False,
        }

        with patch("boto3.resource") as mock_boto3, patch(
            "src.lambdas.notification_worker.create_webhook_connector"
        ) as mock_create_connector, patch(
            "src.lambdas.notification_worker.AuditService"
        ) as mock_audit_service:
            # Mock DynamoDB
            mock_table = MagicMock()
            mock_table.get_item.return_value = {"Item": mock_webhook_config}
            mock_dynamodb = MagicMock()
            mock_dynamodb.Table.return_value = mock_table
            mock_boto3.return_value = mock_dynamodb

            # Mock WebhookConnector
            mock_connector = MagicMock()
            mock_result = MagicMock()
            mock_result.success = True
            mock_result.latency_ms = 100.0
            mock_result.error = None
            mock_connector.send_notification = AsyncMock(return_value=[mock_result])
            mock_create_connector.return_value = mock_connector

            # Mock AuditService
            mock_audit_instance = MagicMock()
            mock_audit_service.return_value = mock_audit_instance

            await _dispatch_to_webhook(
                webhook_id="wh_123",
                content=notification_content,
                company_id="comp_456",
                project_id="proj_789",
            )

            # Verify audit logging was called
            mock_audit_instance.log_notification_sent.assert_called_once()
            call_kwargs = mock_audit_instance.log_notification_sent.call_args.kwargs
            assert call_kwargs["channel"] == "webhook"
            assert call_kwargs["status"] == "sent"
            assert call_kwargs["request_id"] == "req_abc123"
            assert call_kwargs["company_id"] == "comp_456"
            assert call_kwargs["project_id"] == "proj_789"

    @pytest.mark.asyncio
    async def test_audit_log_on_failure(self, notification_content):
        """Test that audit entry is logged on failed delivery."""
        from src.lambdas.notification_worker import _dispatch_to_webhook

        mock_webhook_config = {
            "url": "https://example.com/webhook",
            "secret": "test_secret",
            "enabled": True,
            "circuit_breaker_open": False,
        }

        with patch("boto3.resource") as mock_boto3, patch(
            "src.lambdas.notification_worker.create_webhook_connector"
        ) as mock_create_connector, patch(
            "src.lambdas.notification_worker.AuditService"
        ) as mock_audit_service:
            # Mock DynamoDB
            mock_table = MagicMock()
            mock_table.get_item.return_value = {"Item": mock_webhook_config}
            mock_dynamodb = MagicMock()
            mock_dynamodb.Table.return_value = mock_table
            mock_boto3.return_value = mock_dynamodb

            # Mock WebhookConnector - return failure
            mock_connector = MagicMock()
            mock_result = MagicMock()
            mock_result.success = False
            mock_result.latency_ms = 500.0
            mock_result.error = "HTTP 500: Server Error"
            mock_connector.send_notification = AsyncMock(return_value=[mock_result])
            mock_create_connector.return_value = mock_connector

            # Mock AuditService
            mock_audit_instance = MagicMock()
            mock_audit_service.return_value = mock_audit_instance

            await _dispatch_to_webhook(
                webhook_id="wh_123",
                content=notification_content,
                company_id="comp_456",
                project_id="proj_789",
            )

            # Verify audit logging was called with failure status
            mock_audit_instance.log_notification_sent.assert_called_once()
            call_kwargs = mock_audit_instance.log_notification_sent.call_args.kwargs
            assert call_kwargs["channel"] == "webhook"
            assert call_kwargs["status"] == "failed"
            assert call_kwargs["error_message"] == "HTTP 500: Server Error"

    @pytest.mark.asyncio
    async def test_audit_log_redacts_webhook_url(self, notification_content):
        """Test that webhook URL is redacted in audit log."""
        from src.lambdas.notification_worker import _dispatch_to_webhook

        mock_webhook_config = {
            "url": "https://hooks.example.com/webhooks/abc123secret",
            "secret": "test_secret",
            "enabled": True,
            "circuit_breaker_open": False,
        }

        with patch("boto3.resource") as mock_boto3, patch(
            "src.lambdas.notification_worker.create_webhook_connector"
        ) as mock_create_connector, patch(
            "src.lambdas.notification_worker.AuditService"
        ) as mock_audit_service:
            # Mock DynamoDB
            mock_table = MagicMock()
            mock_table.get_item.return_value = {"Item": mock_webhook_config}
            mock_dynamodb = MagicMock()
            mock_dynamodb.Table.return_value = mock_table
            mock_boto3.return_value = mock_dynamodb

            # Mock WebhookConnector
            mock_connector = MagicMock()
            mock_result = MagicMock()
            mock_result.success = True
            mock_result.latency_ms = 100.0
            mock_result.error = None
            mock_connector.send_notification = AsyncMock(return_value=[mock_result])
            mock_create_connector.return_value = mock_connector

            # Mock AuditService
            mock_audit_instance = MagicMock()
            mock_audit_service.return_value = mock_audit_instance

            await _dispatch_to_webhook(
                webhook_id="wh_123",
                content=notification_content,
                company_id="comp_456",
                project_id="proj_789",
            )

            # Verify URL is redacted
            call_kwargs = mock_audit_instance.log_notification_sent.call_args.kwargs
            recipient = call_kwargs["recipient"]
            assert "abc123secret" not in recipient
            assert "hooks.example.com" in recipient
            assert "***" in recipient  # Path should be redacted


class TestWebhookDynamoDBKeyFormat:
    """Test DynamoDB key format for webhook lookup."""

    @pytest.mark.asyncio
    async def test_dynamodb_key_format(self, notification_content):
        """Test that webhook is looked up with correct DynamoDB key format."""
        from src.lambdas.notification_worker import _dispatch_to_webhook

        with patch("boto3.resource") as mock_boto3:
            # Mock DynamoDB
            mock_table = MagicMock()
            mock_table.get_item.return_value = {}  # No item found
            mock_dynamodb = MagicMock()
            mock_dynamodb.Table.return_value = mock_table
            mock_boto3.return_value = mock_dynamodb

            await _dispatch_to_webhook(
                webhook_id="wh_xyz789",
                content=notification_content,
                company_id="comp_456",
                project_id="proj_789",
            )

            # Verify correct key format was used
            mock_table.get_item.assert_called_once()
            call_kwargs = mock_table.get_item.call_args.kwargs
            assert call_kwargs["Key"]["PK"] == "COMPANY#comp_456"
            assert call_kwargs["Key"]["SK"] == "PROJECT#proj_789#WEBHOOK#wh_xyz789"
