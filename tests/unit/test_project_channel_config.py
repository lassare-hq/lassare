"""
Unit Tests for ProjectChannelConfig Model

Unit tests for ProjectChannelConfig model.

Tests:
- Validation of email, Slack ID, and webhook URL formats
- Serialization/deserialization to/from DynamoDB format
- Channel configuration validation
- Helper methods (get_email_recipients, get_enabled_channels, etc.)
"""

import pytest
from pydantic import ValidationError

from src.models.project_channel_config import (
    ChannelsConfig,
    EmailChannelConfig,
    EscalationConfig,
    ProjectChannelConfig,
    SlackChannelConfig,
    UrgencyLevel,
    WebhookChannelConfig,
)


class TestEmailChannelConfig:
    """Tests for EmailChannelConfig."""

    def test_valid_email_recipients(self):
        """Test valid email addresses are accepted."""
        config = EmailChannelConfig(
            enabled=True,
            recipients=["alice@example.com", "bob@company.org", "user.name+tag@domain.co.uk"],
        )
        assert len(config.recipients) == 3
        assert config.enabled is True

    def test_invalid_email_format_rejected(self):
        """Test invalid email formats are rejected."""
        with pytest.raises(ValidationError) as exc_info:
            EmailChannelConfig(
                enabled=True,
                recipients=["not-an-email"],
            )
        assert "Invalid email address" in str(exc_info.value)

    def test_empty_recipients_allowed(self):
        """Test empty recipients list is allowed."""
        config = EmailChannelConfig(enabled=True, recipients=[])
        assert config.recipients == []


class TestSlackChannelConfig:
    """Tests for SlackChannelConfig."""

    def test_valid_slack_config(self):
        """Test valid Slack configuration."""
        config = SlackChannelConfig(
            enabled=True,
            channelId="C1234567890",
            workspaceId="T9876543210",
        )
        assert config.channel_id == "C1234567890"
        assert config.workspace_id == "T9876543210"

    def test_invalid_channel_id_format(self):
        """Test invalid Slack channel ID format is rejected."""
        with pytest.raises(ValidationError) as exc_info:
            SlackChannelConfig(
                enabled=True,
                channelId="invalid_channel",
                workspaceId="T9876543210",
            )
        assert "Invalid Slack channel ID" in str(exc_info.value)

    def test_invalid_workspace_id_format(self):
        """Test invalid Slack workspace ID format is rejected."""
        with pytest.raises(ValidationError) as exc_info:
            SlackChannelConfig(
                enabled=True,
                channelId="C1234567890",
                workspaceId="invalid_workspace",
            )
        assert "Invalid Slack workspace ID" in str(exc_info.value)

    def test_enabled_requires_channel_id(self):
        """Test that enabled Slack requires channel_id."""
        with pytest.raises(ValidationError) as exc_info:
            SlackChannelConfig(
                enabled=True,
                channelId=None,
                workspaceId="T9876543210",
            )
        assert "channel_id is required" in str(exc_info.value)

    def test_disabled_allows_missing_ids(self):
        """Test that disabled Slack doesn't require IDs."""
        config = SlackChannelConfig(enabled=False)
        assert config.enabled is False
        assert config.channel_id is None


class TestWebhookChannelConfig:
    """Tests for WebhookChannelConfig."""

    def test_valid_webhook_config(self):
        """Test valid webhook configuration."""
        config = WebhookChannelConfig(
            enabled=True,
            url="https://hooks.example.com/lassare",
            secretArn="arn:aws:secretsmanager:us-east-1:123456789012:secret:webhook-secret",
            events=["request.decided", "request.expired"],
        )
        assert config.url == "https://hooks.example.com/lassare"
        assert "request.decided" in config.events

    def test_http_url_rejected(self):
        """Test that non-HTTPS URLs are rejected."""
        with pytest.raises(ValidationError) as exc_info:
            WebhookChannelConfig(
                enabled=True,
                url="http://hooks.example.com/lassare",
                secretArn="arn:aws:secretsmanager:us-east-1:123456789012:secret:webhook-secret",
            )
        assert "HTTPS" in str(exc_info.value)

    def test_enabled_requires_url(self):
        """Test that enabled webhook requires URL."""
        with pytest.raises(ValidationError) as exc_info:
            WebhookChannelConfig(
                enabled=True,
                url=None,
                secretArn="arn:aws:secretsmanager:us-east-1:123456789012:secret:webhook-secret",
            )
        assert "url is required" in str(exc_info.value)

    def test_enabled_requires_secret_arn(self):
        """Test that enabled webhook requires secret_arn."""
        with pytest.raises(ValidationError) as exc_info:
            WebhookChannelConfig(
                enabled=True,
                url="https://hooks.example.com/lassare",
                secretArn=None,
            )
        assert "secret_arn is required" in str(exc_info.value)


class TestEscalationConfig:
    """Tests for EscalationConfig."""

    def test_valid_escalation_config(self):
        """Test valid escalation configuration."""
        config = EscalationConfig(
            secondaryApprover="manager@example.com",
            reminderMinutes=30,
            escalationMinutes=60,
        )
        assert config.secondary_approver == "manager@example.com"
        assert config.reminder_minutes == 30
        assert config.escalation_minutes == 60

    def test_escalation_must_be_after_reminder(self):
        """Test that escalation minutes must be greater than reminder minutes."""
        with pytest.raises(ValidationError) as exc_info:
            EscalationConfig(
                reminderMinutes=60,
                escalationMinutes=30,  # Less than reminder
            )
        assert "greater than reminder_minutes" in str(exc_info.value)

    def test_reminder_min_value(self):
        """Test reminder minutes minimum value (5)."""
        with pytest.raises(ValidationError):
            EscalationConfig(reminderMinutes=4, escalationMinutes=60)

    def test_escalation_max_value(self):
        """Test escalation minutes maximum value (2880 = 48 hours)."""
        with pytest.raises(ValidationError):
            EscalationConfig(reminderMinutes=30, escalationMinutes=2881)


class TestProjectChannelConfig:
    """Tests for ProjectChannelConfig model."""

    def test_valid_full_config(self):
        """Test a fully configured ProjectChannelConfig."""
        config = ProjectChannelConfig(
            projectId="proj_123",
            companyId="comp_456",
            approvers=["alice@example.com", "slack:U1234567890", "slack:C9876543210"],
            channels=ChannelsConfig(
                email=EmailChannelConfig(enabled=True, recipients=["team@example.com"]),
                slack=SlackChannelConfig(enabled=True, channelId="C1234567890", workspaceId="T9876543210"),
                webhook=WebhookChannelConfig(
                    enabled=True,
                    url="https://hooks.example.com/lassare",
                    secretArn="arn:aws:secretsmanager:us-east-1:123456789012:secret:test",
                ),
            ),
            escalation=EscalationConfig(
                secondaryApprover="manager@example.com",
                reminderMinutes=30,
                escalationMinutes=60,
            ),
            urgencyDefault=UrgencyLevel.STANDARD,
            createdAt="2025-12-03T10:00:00Z",
            updatedAt="2025-12-03T10:00:00Z",
        )
        assert config.project_id == "proj_123"
        assert config.company_id == "comp_456"
        assert len(config.approvers) == 3

    def test_approver_email_format(self):
        """Test valid email approver format."""
        config = ProjectChannelConfig.create_default("proj_123", "comp_456")
        config.approvers = ["user@example.com"]
        # Should not raise

    def test_approver_slack_user_format(self):
        """Test valid Slack user approver format."""
        config = ProjectChannelConfig.create_default("proj_123", "comp_456")
        config.approvers = ["slack:U1234567890"]
        # Should not raise

    def test_approver_slack_channel_format(self):
        """Test valid Slack channel approver format."""
        config = ProjectChannelConfig.create_default("proj_123", "comp_456")
        config.approvers = ["slack:C1234567890"]
        # Should not raise

    def test_invalid_approver_format_rejected(self):
        """Test invalid approver format is rejected."""
        with pytest.raises(ValidationError) as exc_info:
            ProjectChannelConfig(
                projectId="proj_123",
                companyId="comp_456",
                approvers=["invalid-approver"],
                createdAt="2025-12-03T10:00:00Z",
                updatedAt="2025-12-03T10:00:00Z",
            )
        assert "Invalid approver format" in str(exc_info.value)

    def test_to_dynamodb_item(self):
        """Test serialization to DynamoDB item format."""
        config = ProjectChannelConfig.create_default("proj_123", "comp_456", created_by="user_789")
        config.approvers = ["alice@example.com"]

        item = config.to_dynamodb_item()

        assert item["PK"] == "PROJECT#proj_123"
        assert item["SK"] == "CHANNEL_CONFIG"
        assert item["GSI1PK"] == "COMPANY#comp_456"
        assert item["GSI1SK"] == "CHANNEL_CONFIG#proj_123"
        assert item["EntityType"] == "PROJECT_CHANNEL_CONFIG"
        assert item["project_id"] == "proj_123"
        assert item["company_id"] == "comp_456"
        assert item["approvers"] == ["alice@example.com"]
        assert "channels" in item
        assert "escalation" in item

    def test_from_dynamodb_item(self):
        """Test deserialization from DynamoDB item format."""
        item = {
            "PK": "PROJECT#proj_123",
            "SK": "CHANNEL_CONFIG",
            "project_id": "proj_123",
            "company_id": "comp_456",
            "approvers": ["alice@example.com", "slack:U123"],
            "channels": {
                "email": {"enabled": True, "recipients": ["team@example.com"]},
                "slack": {"enabled": False, "channel_id": None, "workspace_id": None},
                "webhook": {"enabled": False, "url": None, "secret_arn": None, "events": []},
            },
            "escalation": {
                "secondary_approver": "manager@example.com",
                "reminder_minutes": 30,
                "escalation_minutes": 60,
            },
            "urgency_default": "standard",
            "created_at": "2025-12-03T10:00:00Z",
            "updated_at": "2025-12-03T10:00:00Z",
        }

        config = ProjectChannelConfig.from_dynamodb_item(item)

        assert config.project_id == "proj_123"
        assert config.company_id == "comp_456"
        assert len(config.approvers) == 2
        assert config.channels.email.enabled is True
        assert config.channels.slack.enabled is False
        assert config.escalation.secondary_approver == "manager@example.com"
        assert config.urgency_default == UrgencyLevel.STANDARD

    def test_get_enabled_channels(self):
        """Test get_enabled_channels helper method."""
        config = ProjectChannelConfig.create_default("proj_123", "comp_456")
        config.channels.email.enabled = True
        config.channels.slack.enabled = False
        config.channels.webhook.enabled = True
        # Need to provide required fields for webhook
        config.channels.webhook.url = "https://test.com"
        config.channels.webhook.secret_arn = "arn:aws:secretsmanager:..."

        enabled = config.get_enabled_channels()
        assert "email" in enabled
        assert "slack" not in enabled
        assert "webhook" in enabled

    def test_get_email_recipients(self):
        """Test get_email_recipients helper method."""
        config = ProjectChannelConfig(
            projectId="proj_123",
            companyId="comp_456",
            approvers=["alice@example.com", "bob@example.com", "slack:U123"],
            channels=ChannelsConfig(
                email=EmailChannelConfig(enabled=True, recipients=["team@example.com"]),
            ),
            createdAt="2025-12-03T10:00:00Z",
            updatedAt="2025-12-03T10:00:00Z",
        )

        recipients = config.get_email_recipients()

        # Should include email approvers + explicit recipients
        assert "alice@example.com" in recipients
        assert "bob@example.com" in recipients
        assert "team@example.com" in recipients
        # Slack user should NOT be in email recipients
        assert "slack:U123" not in recipients

    def test_get_slack_user_ids(self):
        """Test get_slack_user_ids helper method."""
        config = ProjectChannelConfig(
            projectId="proj_123",
            companyId="comp_456",
            approvers=["alice@example.com", "slack:U123ABC", "slack:U456DEF", "slack:C789GHI"],
            createdAt="2025-12-03T10:00:00Z",
            updatedAt="2025-12-03T10:00:00Z",
        )

        user_ids = config.get_slack_user_ids()

        # Should include Slack user IDs only, not channels
        assert "U123ABC" in user_ids
        assert "U456DEF" in user_ids
        assert "C789GHI" not in user_ids  # This is a channel, not a user

    def test_create_default(self):
        """Test create_default factory method."""
        config = ProjectChannelConfig.create_default(
            project_id="proj_123",
            company_id="comp_456",
            created_by="user_789",
        )

        assert config.project_id == "proj_123"
        assert config.company_id == "comp_456"
        assert config.created_by == "user_789"
        assert config.approvers == []
        assert config.urgency_default == UrgencyLevel.STANDARD
        assert config.channels.email.enabled is True  # Email enabled by default
        assert config.channels.slack.enabled is False
        assert config.channels.webhook.enabled is False


class TestRoundTripSerialization:
    """Test round-trip serialization/deserialization."""

    def test_round_trip_full_config(self):
        """Test that a config survives round-trip to/from DynamoDB format."""
        original = ProjectChannelConfig(
            projectId="proj_123",
            companyId="comp_456",
            approvers=["alice@example.com", "slack:U1234567890"],
            channels=ChannelsConfig(
                email=EmailChannelConfig(enabled=True, recipients=["team@example.com"]),
                slack=SlackChannelConfig(enabled=True, channelId="C1234567890", workspaceId="T9876543210"),
                webhook=WebhookChannelConfig(enabled=False),
            ),
            escalation=EscalationConfig(
                secondaryApprover="manager@example.com",
                reminderMinutes=15,
                escalationMinutes=45,
            ),
            urgencyDefault=UrgencyLevel.CRITICAL,
            createdAt="2025-12-03T10:00:00Z",
            updatedAt="2025-12-03T10:00:00Z",
            createdBy="user_789",
            updatedBy="user_999",
        )

        # Serialize to DynamoDB format
        item = original.to_dynamodb_item()

        # Deserialize back
        restored = ProjectChannelConfig.from_dynamodb_item(item)

        # Verify all fields match
        assert restored.project_id == original.project_id
        assert restored.company_id == original.company_id
        assert restored.approvers == original.approvers
        assert restored.channels.email.enabled == original.channels.email.enabled
        assert restored.channels.email.recipients == original.channels.email.recipients
        assert restored.channels.slack.enabled == original.channels.slack.enabled
        assert restored.channels.slack.channel_id == original.channels.slack.channel_id
        assert restored.channels.webhook.enabled == original.channels.webhook.enabled
        assert restored.escalation.secondary_approver == original.escalation.secondary_approver
        assert restored.escalation.reminder_minutes == original.escalation.reminder_minutes
        assert restored.urgency_default == original.urgency_default
