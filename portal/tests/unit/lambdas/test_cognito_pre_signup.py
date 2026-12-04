"""
Unit Tests for Cognito Pre-Signup Lambda Trigger

Test cognito_pre_signup.py Lambda function
Mocks boto3 DynamoDB calls, verifies event structure validation,
tests ValidationData parsing, and verifies response format.

"""

import os
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import pytest

# Set env vars before importing Lambda
os.environ["PORTAL_TABLE_NAME"] = "test-portal-table"
os.environ["LOG_LEVEL"] = "DEBUG"

# Add portal directory to sys.path for imports
import sys
from pathlib import Path

portal_root = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(portal_root))

from portal.backend.src.lambdas.cognito_pre_signup import handler


class TestPreSignupHappyPath:
    """Test successful pre-signup flow"""

    @patch("portal.backend.src.lambdas.cognito_pre_signup.table")
    def test_creates_company_and_user_records(self, mock_table):
        """Test that pre-signup creates both Company and User DynamoDB records"""
        # Arrange
        event = {
            "request": {
                "userAttributes": {"email": "test@example.com"},
                "validationData": [
                    {"Name": "company_name", "Value": "Acme Corp"}
                ],
            },
            "response": {},
        }

        mock_table.put_item = MagicMock()

        # Act
        result = handler(event, None)

        # Assert
        assert mock_table.put_item.call_count == 2  # Company + User

        # Verify Company record structure
        company_call = mock_table.put_item.call_args_list[0]
        company_item = company_call[1]["Item"]
        assert company_item["PK"].startswith("COMPANY#comp_")
        assert company_item["SK"] == "METADATA"
        assert company_item["entity_type"] == "company"
        assert company_item["company_name"] == "Acme Corp"

        # Verify User record structure
        user_call = mock_table.put_item.call_args_list[1]
        user_item = user_call[1]["Item"]
        assert user_item["PK"].startswith("COMPANY#comp_")
        assert user_item["SK"].startswith("USER#user_")
        assert user_item["entity_type"] == "user"
        assert user_item["email"] == "test@example.com"
        assert user_item["role"] == "admin"
        assert user_item["environment_access"] == ["staging", "production"]

        # Verify GSI1 for user lookup
        assert user_item["GSI1PK"].startswith("USER#user_")
        assert user_item["GSI1SK"] == "METADATA"

    @patch("portal.backend.src.lambdas.cognito_pre_signup.table")
    def test_returns_correct_response_format(self, mock_table):
        """Test that response only contains allowed Cognito fields"""
        # Arrange
        event = {
            "request": {
                "userAttributes": {"email": "test@example.com"},
                "validationData": [{"Name": "company_name", "Value": "Test Co"}],
            },
            "response": {},
        }

        mock_table.put_item = MagicMock()

        # Act
        result = handler(event, None)

        # Assert - Pre-signup response can ONLY modify these fields
        assert "autoConfirmUser" in result["response"]
        assert "autoVerifyEmail" in result["response"]
        assert result["response"]["autoConfirmUser"] is False
        assert result["response"]["autoVerifyEmail"] is False

        # Verify no extra fields (would cause "Unrecognizable lambda output")
        allowed_fields = {"autoConfirmUser", "autoVerifyEmail", "autoVerifyPhone"}
        actual_fields = set(result["response"].keys())
        assert actual_fields.issubset(allowed_fields)


class TestPreSignupValidationDataParsing:
    """Test ValidationData parsing (array vs dict formats)"""

    @patch("portal.backend.src.lambdas.cognito_pre_signup.table")
    def test_parses_validation_data_array_format(self, mock_table):
        """Test parsing ValidationData in Cognito array format"""
        # Arrange - Cognito passes as array
        event = {
            "request": {
                "userAttributes": {"email": "test@example.com"},
                "validationData": [
                    {"Name": "company_name", "Value": "Array Format Co"},
                    {"Name": "extra_field", "Value": "ignored"},
                ],
            },
            "response": {},
        }

        mock_table.put_item = MagicMock()

        # Act
        result = handler(event, None)

        # Assert
        company_item = mock_table.put_item.call_args_list[0][1]["Item"]
        assert company_item["company_name"] == "Array Format Co"

    @patch("portal.backend.src.lambdas.cognito_pre_signup.table")
    def test_parses_validation_data_dict_format(self, mock_table):
        """Test parsing ValidationData in dict format (edge case)"""
        # Arrange - Sometimes passed as dict
        event = {
            "request": {
                "userAttributes": {"email": "test@example.com"},
                "validationData": {"company_name": "Dict Format Co"},
            },
            "response": {},
        }

        mock_table.put_item = MagicMock()

        # Act
        result = handler(event, None)

        # Assert
        company_item = mock_table.put_item.call_args_list[0][1]["Item"]
        assert company_item["company_name"] == "Dict Format Co"


class TestPreSignupValidation:
    """Test validation error cases"""

    @patch("portal.backend.src.lambdas.cognito_pre_signup.table")
    def test_missing_email_returns_unmodified_event(self, mock_table):
        """Test that missing email doesn't crash (returns event)"""
        # Arrange
        event = {
            "request": {
                "userAttributes": {},  # Missing email
                "validationData": [{"Name": "company_name", "Value": "Test"}],
            },
            "response": {},
        }

        # Act
        result = handler(event, None)

        # Assert - Should return event without calling DynamoDB
        assert mock_table.put_item.call_count == 0
        assert result == event

    @patch("portal.backend.src.lambdas.cognito_pre_signup.table")
    def test_missing_company_name_returns_unmodified_event(self, mock_table):
        """Test that missing company_name doesn't crash"""
        # Arrange
        event = {
            "request": {
                "userAttributes": {"email": "test@example.com"},
                "validationData": [],  # Missing company_name
            },
            "response": {},
        }

        # Act
        result = handler(event, None)

        # Assert
        assert mock_table.put_item.call_count == 0
        assert result == event


class TestPreSignupDynamoDBErrors:
    """Test DynamoDB error handling"""

    @patch("portal.backend.src.lambdas.cognito_pre_signup.table")
    def test_conditional_check_failure_returns_event(self, mock_table):
        """Test that duplicate company/user returns event (doesn't crash)"""
        # Arrange
        event = {
            "request": {
                "userAttributes": {"email": "test@example.com"},
                "validationData": [{"Name": "company_name", "Value": "Duplicate"}],
            },
            "response": {},
        }

        # Mock ConditionalCheckFailedException
        from botocore.exceptions import ClientError

        mock_table.put_item.side_effect = ClientError(
            {"Error": {"Code": "ConditionalCheckFailedException"}}, "PutItem"
        )

        # Act
        result = handler(event, None)

        # Assert - Should return event, not raise
        assert result == event

    @patch("portal.backend.src.lambdas.cognito_pre_signup.table")
    def test_dynamodb_error_returns_event(self, mock_table):
        """Test that DynamoDB errors don't crash signup"""
        # Arrange
        event = {
            "request": {
                "userAttributes": {"email": "test@example.com"},
                "validationData": [{"Name": "company_name", "Value": "Test"}],
            },
            "response": {},
        }

        # Mock generic DynamoDB error
        from botocore.exceptions import ClientError

        mock_table.put_item.side_effect = ClientError(
            {"Error": {"Code": "ServiceUnavailable"}}, "PutItem"
        )

        # Act
        result = handler(event, None)

        # Assert - Should return event, not crash
        assert result == event


class TestPreSignupKeyFormats:
    """Test DynamoDB key format correctness (prevents schema inconsistencies)"""

    @patch("portal.backend.src.lambdas.cognito_pre_signup.table")
    def test_company_pk_format(self, mock_table):
        """Test Company partition key uses correct COMPANY# prefix"""
        # Arrange
        event = {
            "request": {
                "userAttributes": {"email": "test@example.com"},
                "validationData": [{"Name": "company_name", "Value": "Test"}],
            },
            "response": {},
        }

        mock_table.put_item = MagicMock()

        # Act
        handler(event, None)

        # Assert
        company_item = mock_table.put_item.call_args_list[0][1]["Item"]

        # CRITICAL: Must use uppercase COMPANY# (not company#)
        assert company_item["PK"].startswith("COMPANY#")
        assert not company_item["PK"].startswith("company#")

    @patch("portal.backend.src.lambdas.cognito_pre_signup.table")
    def test_user_sk_format(self, mock_table):
        """Test User sort key uses correct USER# prefix"""
        # Arrange
        event = {
            "request": {
                "userAttributes": {"email": "test@example.com"},
                "validationData": [{"Name": "company_name", "Value": "Test"}],
            },
            "response": {},
        }

        mock_table.put_item = MagicMock()

        # Act
        handler(event, None)

        # Assert
        user_item = mock_table.put_item.call_args_list[1][1]["Item"]

        # CRITICAL: Must use uppercase USER# (not user#)
        assert user_item["SK"].startswith("USER#")
        assert not user_item["SK"].startswith("user#")


# Run tests with: pytest portal/tests/unit/lambdas/test_cognito_pre_signup.py -v
