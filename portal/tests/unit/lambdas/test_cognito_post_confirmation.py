"""
Unit Tests for Cognito Post-Confirmation Lambda Trigger

Test cognito_post_confirmation.py Lambda function
Mocks boto3 DynamoDB/SES calls, verifies custom attribute handling,
tests welcome email sending, and validates error handling.

"""

import os
from unittest.mock import MagicMock, patch

import pytest

# Set env vars before importing Lambda
os.environ["PORTAL_TABLE_NAME"] = "test-portal-table"
os.environ["LOG_LEVEL"] = "DEBUG"
os.environ["SES_SENDER_EMAIL"] = "notifications@lassare.com"
os.environ["PORTAL_URL"] = "https://app-dev.lassare.com"

# Add portal directory to sys.path for imports
import sys
from pathlib import Path

portal_root = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(portal_root))

from portal.backend.src.lambdas.cognito_post_confirmation import handler, send_welcome_email


class TestPostConfirmationHappyPath:
    """Test successful post-confirmation flow"""

    @patch("portal.backend.src.lambdas.cognito_post_confirmation.ses_client")
    @patch("portal.backend.src.lambdas.cognito_post_confirmation.table")
    def test_updates_user_record_and_sends_email(self, mock_table, mock_ses):
        """Test that post-confirmation updates User and sends welcome email"""
        # Arrange
        event = {
            "userName": "test-cognito-sub",
            "request": {
                "userAttributes": {
                    "sub": "test-cognito-sub",
                    "email": "test@example.com",
                    "email_verified": "true",
                    "custom:company_id": "comp_test123",
                    "custom:user_id": "user_test456",
                }
            },
        }

        mock_table.update_item = MagicMock()
        mock_ses.send_email = MagicMock(return_value={"MessageId": "test-msg-id"})

        # Act
        result = handler(event, None)

        # Assert - User record updated
        assert mock_table.update_item.call_count == 1
        update_call = mock_table.update_item.call_args

        # Verify key format
        assert update_call[1]["Key"]["PK"] == "COMPANY#comp_test123"
        assert update_call[1]["Key"]["SK"] == "USER#user_test456"

        # Verify update expression
        assert "updated_at" in update_call[1]["UpdateExpression"]
        assert "last_login_at" in update_call[1]["UpdateExpression"]

        # Verify email sent
        assert mock_ses.send_email.call_count == 1
        email_call = mock_ses.send_email.call_args
        assert email_call[1]["Destination"]["ToAddresses"] == ["test@example.com"]

        # Verify event returned unmodified
        assert result == event

    @patch("portal.backend.src.lambdas.cognito_post_confirmation.ses_client")
    @patch("portal.backend.src.lambdas.cognito_post_confirmation.table")
    def test_returns_unmodified_event(self, mock_table, mock_ses):
        """Test that response is unmodified event (required by Cognito)"""
        # Arrange
        event = {
            "userName": "test-cognito-sub",
            "request": {
                "userAttributes": {
                    "sub": "test-cognito-sub",
                    "email": "test@example.com",
                    "custom:company_id": "comp_test",
                    "custom:user_id": "user_test",
                }
            },
        }

        mock_table.update_item = MagicMock()
        mock_ses.send_email = MagicMock(return_value={"MessageId": "test-msg-id"})

        # Act
        result = handler(event, None)

        # Assert - Post-confirmation MUST return unmodified event
        assert result == event
        assert "response" not in result or result.get("response") == {}


class TestPostConfirmationMissingCustomAttributes:
    """Test handling of missing custom attributes (Issue #3 from testing-issues.md)"""

    @patch("portal.backend.src.lambdas.cognito_post_confirmation.table")
    def test_missing_company_id_returns_event(self, mock_table):
        """Test that missing custom:company_id doesn't crash"""
        # Arrange
        event = {
            "userName": "test-cognito-sub",
            "request": {
                "userAttributes": {
                    "sub": "test-cognito-sub",
                    "email": "test@example.com",
                    # Missing custom:company_id
                    "custom:user_id": "user_test",
                }
            },
        }

        # Act
        result = handler(event, None)

        # Assert - Should return event without calling DynamoDB
        assert mock_table.update_item.call_count == 0
        assert result == event

    @patch("portal.backend.src.lambdas.cognito_post_confirmation.table")
    def test_missing_user_id_returns_event(self, mock_table):
        """Test that missing custom:user_id doesn't crash"""
        # Arrange
        event = {
            "userName": "test-cognito-sub",
            "request": {
                "userAttributes": {
                    "sub": "test-cognito-sub",
                    "email": "test@example.com",
                    "custom:company_id": "comp_test",
                    # Missing custom:user_id
                }
            },
        }

        # Act
        result = handler(event, None)

        # Assert
        assert mock_table.update_item.call_count == 0
        assert result == event


class TestPostConfirmationDynamoDBErrors:
    """Test DynamoDB error handling"""

    @patch("portal.backend.src.lambdas.cognito_post_confirmation.ses_client")
    @patch("portal.backend.src.lambdas.cognito_post_confirmation.table")
    def test_user_not_found_returns_event(self, mock_table, mock_ses):
        """Test that ConditionalCheckFailedException (user not found) doesn't crash"""
        # Arrange
        event = {
            "userName": "test-cognito-sub",
            "request": {
                "userAttributes": {
                    "sub": "test-cognito-sub",
                    "email": "test@example.com",
                    "custom:company_id": "comp_nonexistent",
                    "custom:user_id": "user_nonexistent",
                }
            },
        }

        # Mock ConditionalCheckFailedException
        from botocore.exceptions import ClientError

        mock_table.update_item.side_effect = ClientError(
            {"Error": {"Code": "ConditionalCheckFailedException"}}, "UpdateItem"
        )

        # Act
        result = handler(event, None)

        # Assert - Should return event, not crash
        assert result == event
        assert mock_ses.send_email.call_count == 0  # No email if DB fails

    @patch("portal.backend.src.lambdas.cognito_post_confirmation.ses_client")
    @patch("portal.backend.src.lambdas.cognito_post_confirmation.table")
    def test_dynamodb_error_returns_event(self, mock_table, mock_ses):
        """Test that DynamoDB errors don't crash confirmation"""
        # Arrange
        event = {
            "userName": "test-cognito-sub",
            "request": {
                "userAttributes": {
                    "sub": "test-cognito-sub",
                    "email": "test@example.com",
                    "custom:company_id": "comp_test",
                    "custom:user_id": "user_test",
                }
            },
        }

        # Mock generic DynamoDB error
        from botocore.exceptions import ClientError

        mock_table.update_item.side_effect = ClientError(
            {"Error": {"Code": "ServiceUnavailable"}}, "UpdateItem"
        )

        # Act
        result = handler(event, None)

        # Assert
        assert result == event


class TestPostConfirmationEmailSending:
    """Test welcome email functionality"""

    @patch("portal.backend.src.lambdas.cognito_post_confirmation.ses_client")
    @patch("portal.backend.src.lambdas.cognito_post_confirmation.table")
    def test_email_failure_doesnt_crash(self, mock_table, mock_ses):
        """Test that SES email failures don't prevent confirmation"""
        # Arrange
        event = {
            "userName": "test-cognito-sub",
            "request": {
                "userAttributes": {
                    "sub": "test-cognito-sub",
                    "email": "test@example.com",
                    "custom:company_id": "comp_test",
                    "custom:user_id": "user_test",
                }
            },
        }

        mock_table.update_item = MagicMock()

        # Mock SES error
        from botocore.exceptions import ClientError

        mock_ses.send_email.side_effect = ClientError(
            {"Error": {"Code": "MessageRejected"}}, "SendEmail"
        )

        # Act
        result = handler(event, None)

        # Assert - Should complete successfully despite email failure
        assert mock_table.update_item.call_count == 1
        assert result == event

    @patch("portal.backend.src.lambdas.cognito_post_confirmation.ses_client")
    def test_send_welcome_email_structure(self, mock_ses):
        """Test welcome email contains required elements"""
        # Arrange
        mock_ses.send_email = MagicMock(return_value={"MessageId": "test-id"})

        # Act
        send_welcome_email("test@example.com", "comp_test123")

        # Assert
        email_call = mock_ses.send_email.call_args
        message = email_call[1]["Message"]

        # Verify email structure
        assert message["Subject"]["Data"] == "Welcome to Lassare Customer Portal"
        assert "test@example.com" in email_call[1]["Destination"]["ToAddresses"]
        assert "notifications@lassare.com" == email_call[1]["Source"]

        # Verify email body contains key elements
        html_body = message["Body"]["Html"]["Data"]
        text_body = message["Body"]["Text"]["Data"]

        assert "Welcome to Lassare" in html_body
        assert "Welcome to Lassare" in text_body
        assert "app-dev.lassare.com/auth/signin" in html_body
        assert "app-dev.lassare.com/auth/signin" in text_body


class TestPostConfirmationKeyFormats:
    """Test DynamoDB key format correctness"""

    @patch("portal.backend.src.lambdas.cognito_post_confirmation.ses_client")
    @patch("portal.backend.src.lambdas.cognito_post_confirmation.table")
    def test_key_format_correctness(self, mock_table, mock_ses):
        """Test that DynamoDB keys use correct format (COMPANY#, USER#)"""
        # Arrange
        event = {
            "userName": "test-cognito-sub",
            "request": {
                "userAttributes": {
                    "sub": "test-cognito-sub",
                    "email": "test@example.com",
                    "custom:company_id": "comp_abc123",
                    "custom:user_id": "user_xyz789",
                }
            },
        }

        mock_table.update_item = MagicMock()
        mock_ses.send_email = MagicMock(return_value={"MessageId": "test-msg"})

        # Act
        handler(event, None)

        # Assert
        update_call = mock_table.update_item.call_args
        key = update_call[1]["Key"]

        # CRITICAL: Must use uppercase prefixes
        assert key["PK"] == "COMPANY#comp_abc123"
        assert key["SK"] == "USER#user_xyz789"
        assert not key["PK"].startswith("company#")
        assert not key["SK"].startswith("user#")


# Run tests with: pytest portal/tests/unit/lambdas/test_cognito_post_confirmation.py -v
