"""
Integration Tests for Email Bounce Handling

Test email bounce handling workflow.

Tests:
- Hard bounce → EmailSuppression created with HARD_BOUNCE type
- Soft bounce → EmailSuppression created, incremented on subsequent bounces
- Spam complaint → EmailSuppression created with COMPLAINT type
- Suppressed email → EmailConnector skips sending
"""

import json
from datetime import datetime
from unittest.mock import Mock, patch

import pytest

from src.connectors.base import NotificationContent, NotificationTarget, NotificationType, UrgencyLevel
from src.connectors.email import EmailConnector
from src.lambdas.email_bounce import EmailBounceHandler
from src.models.email_suppression import EmailSuppression, SuppressionType
from src.repositories.email_repo import EmailSuppressionRepository


class TestEmailBounceHandling:
    """Test email bounce handling workflow."""

    @pytest.fixture
    def email_repo(self):
        """Create email suppression repository."""
        return EmailSuppressionRepository()

    @pytest.fixture
    def bounce_handler(self, email_repo):
        """Create email bounce handler."""
        handler = EmailBounceHandler()
        handler.email_repo = email_repo
        return handler

    @pytest.fixture
    def ses_hard_bounce_event(self):
        """
        Create SNS event for SES hard bounce notification.

        Simulates permanent bounce (mailbox doesn't exist).
        """
        return {
            "Records": [
                {
                    "Sns": {
                        "Message": json.dumps(
                            {
                                "notificationType": "Bounce",
                                "bounce": {
                                    "bounceType": "Permanent",
                                    "bounceSubType": "General",
                                    "bouncedRecipients": [
                                        {
                                            "emailAddress": "bounced@example.com",
                                            "status": "5.1.1",
                                            "diagnosticCode": "smtp; 550 5.1.1 user unknown",
                                        }
                                    ],
                                },
                                "mail": {"tags": {"company_id": ["test-company-001"]}},
                            }
                        )
                    }
                }
            ]
        }

    @pytest.fixture
    def ses_soft_bounce_event(self):
        """
        Create SNS event for SES soft bounce notification.

        Simulates temporary bounce (mailbox full).
        """
        return {
            "Records": [
                {
                    "Sns": {
                        "Message": json.dumps(
                            {
                                "notificationType": "Bounce",
                                "bounce": {
                                    "bounceType": "Transient",
                                    "bounceSubType": "MailboxFull",
                                    "bouncedRecipients": [
                                        {
                                            "emailAddress": "fullbox@example.com",
                                            "status": "4.2.2",
                                            "diagnosticCode": "smtp; 452 4.2.2 mailbox full",
                                        }
                                    ],
                                },
                                "mail": {"tags": {"company_id": ["test-company-001"]}},
                            }
                        )
                    }
                }
            ]
        }

    @pytest.fixture
    def ses_complaint_event(self):
        """
        Create SNS event for SES spam complaint notification.
        """
        return {
            "Records": [
                {
                    "Sns": {
                        "Message": json.dumps(
                            {
                                "notificationType": "Complaint",
                                "complaint": {
                                    "complaintFeedbackType": "abuse",
                                    "complainedRecipients": [{"emailAddress": "spam@example.com"}],
                                },
                                "mail": {"tags": {"company_id": ["test-company-001"]}},
                            }
                        )
                    }
                }
            ]
        }

    @pytest.mark.asyncio
    async def test_hard_bounce_creates_suppression(self, bounce_handler, email_repo, ses_hard_bounce_event):
        """
        Test hard bounce creates EmailSuppression with HARD_BOUNCE type.

        Scenario:
        1. Receive SES hard bounce notification
        2. EmailBounceHandler processes notification
        3. EmailSuppression created with HARD_BOUNCE type
        4. Email is suppressed (should_suppress() returns True)
        """
        # Process bounce event
        result = bounce_handler.handle_sns_event(ses_hard_bounce_event)

        # Verify successful processing
        assert result["statusCode"] == 200
        body = json.loads(result["body"])
        assert body["processed"] == 1
        assert body["errors"] == 0

        # Verify EmailSuppression was created
        suppression = email_repo.get("bounced@example.com")
        assert suppression is not None
        assert suppression.email_address == "bounced@example.com"
        assert suppression.suppression_type == SuppressionType.HARD_BOUNCE
        assert suppression.bounce_count == 1
        assert suppression.company_id == "test-company-001"

        # Verify email is suppressed
        assert suppression.should_suppress() is True
        assert email_repo.is_suppressed("bounced@example.com") is True

    @pytest.mark.asyncio
    async def test_soft_bounce_increments_count(self, bounce_handler, email_repo, ses_soft_bounce_event):
        """
        Test soft bounces increment bounce_count.

        Scenario:
        1. Receive first soft bounce → bounce_count = 1, not suppressed
        2. Receive second soft bounce → bounce_count = 2, not suppressed
        3. Receive third soft bounce → bounce_count = 3, NOW suppressed
        """
        # First bounce
        bounce_handler.handle_sns_event(ses_soft_bounce_event)

        suppression = email_repo.get("fullbox@example.com")
        assert suppression is not None
        assert suppression.suppression_type == SuppressionType.SOFT_BOUNCE
        assert suppression.bounce_count == 1
        assert suppression.should_suppress() is False  # Not suppressed yet

        # Second bounce
        bounce_handler.handle_sns_event(ses_soft_bounce_event)

        suppression = email_repo.get("fullbox@example.com")
        assert suppression.bounce_count == 2
        assert suppression.should_suppress() is False  # Still not suppressed

        # Third bounce
        bounce_handler.handle_sns_event(ses_soft_bounce_event)

        suppression = email_repo.get("fullbox@example.com")
        assert suppression.bounce_count == 3
        assert suppression.should_suppress() is True  # NOW suppressed (>= 3 bounces)

    @pytest.mark.asyncio
    async def test_complaint_creates_suppression(self, bounce_handler, email_repo, ses_complaint_event):
        """
        Test spam complaint creates EmailSuppression with COMPLAINT type.

        Scenario:
        1. Receive SES spam complaint notification
        2. EmailBounceHandler processes notification
        3. EmailSuppression created with COMPLAINT type
        4. Email is immediately suppressed
        """
        # Process complaint event
        result = bounce_handler.handle_sns_event(ses_complaint_event)

        # Verify successful processing
        assert result["statusCode"] == 200
        body = json.loads(result["body"])
        assert body["processed"] == 1
        assert body["errors"] == 0

        # Verify EmailSuppression was created
        suppression = email_repo.get("spam@example.com")
        assert suppression is not None
        assert suppression.email_address == "spam@example.com"
        assert suppression.suppression_type == SuppressionType.COMPLAINT
        assert suppression.bounce_count == 1

        # Verify email is immediately suppressed (complaints are always suppressed)
        assert suppression.should_suppress() is True
        assert email_repo.is_suppressed("spam@example.com") is True

    @pytest.mark.asyncio
    async def test_email_connector_skips_suppressed_emails(self, email_repo):
        """
        Test EmailConnector skips sending to suppressed email addresses.

        Scenario:
        1. Create EmailSuppression for test@example.com
        2. Try to send email via EmailConnector
        3. Verify email was not sent (success=False)
        4. Verify error indicates suppression
        """
        # Create suppression
        suppression = EmailSuppression(
            email_address="suppressed@example.com",
            suppression_type=SuppressionType.HARD_BOUNCE,
            bounce_count=1,
            first_bounce_time=datetime.utcnow(),
            last_bounce_time=datetime.utcnow(),
            reason="Hard bounce - mailbox doesn't exist",
            created_at=datetime.utcnow(),
            company_id="test-company-001",
        )
        email_repo.create(suppression)

        # Try to send email
        mock_ses = Mock()
        connector = EmailConnector(ses_client=mock_ses, email_repo=email_repo)

        content = NotificationContent(
            request_id="test-request-001",
            company_id="comp_test123",
            title="Test Notification",
            description="This should not be sent",
            notification_type=NotificationType.APPROVAL_REQUEST,
            urgency=UrgencyLevel.STANDARD,
            created_at="2025-10-28T10:00:00Z",
            expires_at="2025-10-28T11:00:00Z",
            company_timezone="UTC",
            locale="en-US",
            metadata={},
        )

        target = NotificationTarget(target_type="email", target_id="suppressed@example.com")

        results = await connector.send_notification(content, [target])

        # Verify email was NOT sent
        assert len(results) == 1
        assert results[0].success is False
        assert "suppressed" in results[0].error.lower()
        assert results[0].metadata.get("suppressed") is True

        # Verify SES was not called
        mock_ses.send_email.assert_not_called()

    @pytest.mark.asyncio
    async def test_unsuppressed_email_sends_successfully(self, email_repo):
        """
        Test EmailConnector sends to non-suppressed email addresses.

        Scenario:
        1. Try to send email to unsuppressed address
        2. Verify email was sent successfully
        3. Verify SES send_email was called
        """
        # Mock SES client
        mock_ses = Mock()
        mock_ses.send_email.return_value = {"MessageId": "test-message-123"}

        # Mock quota monitor to allow sending
        with patch("src.connectors.email.get_ses_quota_monitor") as mock_quota:
            mock_quota_instance = Mock()
            mock_quota_instance.acquire_send_token.return_value = True
            mock_quota.return_value = mock_quota_instance

            connector = EmailConnector(ses_client=mock_ses, email_repo=email_repo)

            content = NotificationContent(
                request_id="test-request-002",
                company_id="comp_test123",
                title="Test Notification",
                description="This should be sent",
                notification_type=NotificationType.APPROVAL_REQUEST,
                urgency=UrgencyLevel.STANDARD,
                created_at="2025-10-28T10:00:00Z",
                expires_at="2025-10-28T11:00:00Z",
                company_timezone="UTC",
                locale="en-US",
                metadata={},
            )

            target = NotificationTarget(target_type="email", target_id="valid@example.com")

            results = await connector.send_notification(content, [target])

            # Verify email was sent
            assert len(results) == 1
            assert results[0].success is True
            assert results[0].message_id == "test-message-123"

            # Verify SES was called
            mock_ses.send_email.assert_called_once()
