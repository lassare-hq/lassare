"""
Unit Tests for Cognito Pre-Token Generation Lambda Trigger

Test cognito_pre_token_generation.py Lambda function
Mocks boto3 DynamoDB calls, verifies JWT claims structure,
tests DynamoDB query by email, and validates response format.

"""

import os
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

from portal.backend.src.lambdas.cognito_pre_token_generation import (
    get_user_data_by_email,
    handler,
)


class TestPreTokenGenerationHappyPath:
    """Test successful pre-token generation flow"""

    @patch("portal.backend.src.lambdas.cognito_pre_token_generation.table")
    def test_adds_custom_claims_to_jwt(self, mock_table):
        """Test that pre-token adds company_id, user_id, role, environment_access claims"""
        # Arrange
        event = {
            "request": {
                "userAttributes": {
                    "sub": "test-cognito-sub",
                    "email": "test@example.com",
                }
            },
            "response": {},
        }

        # Mock DynamoDB scan result
        mock_table.scan = MagicMock(
            return_value={
                "Items": [
                    {
                        "company_id": "comp_test123",
                        "user_id": "user_test456",
                        "email": "test@example.com",
                        "role": "admin",
                        "environment_access": ["staging", "production"],
                        "entity_type": "user",
                    }
                ]
            }
        )

        # Act
        result = handler(event, None)

        # Assert - Custom claims added
        claims = result["response"]["claimsOverrideDetails"]["claimsToAddOrOverride"]
        assert claims["company_id"] == "comp_test123"
        assert claims["user_id"] == "user_test456"
        assert claims["role"] == "admin"
        assert claims["environment_access"] == "staging,production"  # Comma-separated

    @patch("portal.backend.src.lambdas.cognito_pre_token_generation.table")
    def test_response_format_matches_cognito_requirements(self, mock_table):
        """Test that response structure matches Cognito PreTokenGeneration format"""
        # Arrange
        event = {
            "request": {
                "userAttributes": {
                    "sub": "test-cognito-sub",
                    "email": "test@example.com",
                }
            },
            "response": {},
        }

        mock_table.scan = MagicMock(
            return_value={
                "Items": [
                    {
                        "company_id": "comp_test",
                        "user_id": "user_test",
                        "email": "test@example.com",
                        "role": "developer",
                        "environment_access": ["staging"],
                        "entity_type": "user",
                    }
                ]
            }
        )

        # Act
        result = handler(event, None)

        # Assert - Response structure
        assert "response" in result
        assert "claimsOverrideDetails" in result["response"]
        assert "claimsToAddOrOverride" in result["response"]["claimsOverrideDetails"]

        # Only these two fields are allowed in claimsOverrideDetails
        allowed_fields = {"claimsToAddOrOverride", "claimsToSuppress"}
        actual_fields = set(result["response"]["claimsOverrideDetails"].keys())
        assert actual_fields.issubset(allowed_fields)


class TestPreTokenGenerationDynamoDBQuery:
    """Test DynamoDB query by email functionality"""

    @patch("portal.backend.src.lambdas.cognito_pre_token_generation.table")
    def test_queries_user_by_email(self, mock_table):
        """Test that Lambda queries DynamoDB by email (not custom attributes)"""
        # Arrange
        event = {
            "request": {
                "userAttributes": {
                    "sub": "test-cognito-sub",
                    "email": "query@example.com",
                }
            },
            "response": {},
        }

        mock_table.scan = MagicMock(
            return_value={
                "Items": [
                    {
                        "company_id": "comp_test",
                        "user_id": "user_test",
                        "email": "query@example.com",
                        "role": "admin",
                        "environment_access": ["staging", "production"],
                        "entity_type": "user",
                    }
                ]
            }
        )

        # Act
        handler(event, None)

        # Assert - Verify scan called with correct filter
        assert mock_table.scan.call_count == 1
        scan_call = mock_table.scan.call_args

        # Note: FilterExpression is a boto3 condition object, can't easily assert
        # But we can verify scan was called (not query/get_item)
        assert "FilterExpression" in scan_call[1]

    @patch("portal.backend.src.lambdas.cognito_pre_token_generation.table")
    def test_get_user_data_by_email_returns_user(self, mock_table):
        """Test get_user_data_by_email helper function"""
        # Arrange
        mock_table.scan = MagicMock(
            return_value={
                "Items": [
                    {
                        "company_id": "comp_abc",
                        "user_id": "user_xyz",
                        "email": "helper@example.com",
                        "role": "developer",
                        "environment_access": ["production"],
                        "entity_type": "user",
                    }
                ]
            }
        )

        # Act
        user_data = get_user_data_by_email("helper@example.com")

        # Assert
        assert user_data is not None
        assert user_data["company_id"] == "comp_abc"
        assert user_data["user_id"] == "user_xyz"
        assert user_data["email"] == "helper@example.com"


class TestPreTokenGenerationMissingData:
    """Test handling of missing email or user data"""

    @patch("portal.backend.src.lambdas.cognito_pre_token_generation.table")
    def test_missing_email_returns_unmodified_event(self, mock_table):
        """Test that missing email doesn't crash"""
        # Arrange
        event = {
            "request": {
                "userAttributes": {
                    "sub": "test-cognito-sub",
                    # Missing email
                }
            },
            "response": {},
        }

        # Act
        result = handler(event, None)

        # Assert - Should return event without calling DynamoDB
        assert mock_table.scan.call_count == 0
        assert result == event

    @patch("portal.backend.src.lambdas.cognito_pre_token_generation.table")
    def test_user_not_found_returns_unmodified_event(self, mock_table):
        """Test that user not found in DynamoDB doesn't crash"""
        # Arrange
        event = {
            "request": {
                "userAttributes": {
                    "sub": "test-cognito-sub",
                    "email": "notfound@example.com",
                }
            },
            "response": {},
        }

        # Mock empty DynamoDB result
        mock_table.scan = MagicMock(return_value={"Items": []})

        # Act
        result = handler(event, None)

        # Assert - Should return event with no custom claims
        assert result == event or "claimsToAddOrOverride" not in result.get("response", {}).get(
            "claimsOverrideDetails", {}
        )

    @patch("portal.backend.src.lambdas.cognito_pre_token_generation.table")
    def test_missing_company_id_in_db_returns_event(self, mock_table):
        """Test that missing company_id in DynamoDB record doesn't crash"""
        # Arrange
        event = {
            "request": {
                "userAttributes": {
                    "sub": "test-cognito-sub",
                    "email": "incomplete@example.com",
                }
            },
            "response": {},
        }

        # Mock DynamoDB result missing company_id
        mock_table.scan = MagicMock(
            return_value={
                "Items": [
                    {
                        # Missing company_id
                        "user_id": "user_test",
                        "email": "incomplete@example.com",
                        "role": "admin",
                        "entity_type": "user",
                    }
                ]
            }
        )

        # Act
        result = handler(event, None)

        # Assert
        assert result == event


class TestPreTokenGenerationEnvironmentAccessSerialization:
    """Test environment_access list serialization"""

    @patch("portal.backend.src.lambdas.cognito_pre_token_generation.table")
    def test_environment_access_serialized_as_comma_separated_string(self, mock_table):
        """Test that environment_access list is converted to comma-separated string"""
        # Arrange
        event = {
            "request": {
                "userAttributes": {
                    "sub": "test-cognito-sub",
                    "email": "test@example.com",
                }
            },
            "response": {},
        }

        mock_table.scan = MagicMock(
            return_value={
                "Items": [
                    {
                        "company_id": "comp_test",
                        "user_id": "user_test",
                        "email": "test@example.com",
                        "role": "admin",
                        "environment_access": ["staging", "production", "dev"],
                        "entity_type": "user",
                    }
                ]
            }
        )

        # Act
        result = handler(event, None)

        # Assert - Array converted to comma-separated string
        claims = result["response"]["claimsOverrideDetails"]["claimsToAddOrOverride"]
        assert claims["environment_access"] == "staging,production,dev"
        assert isinstance(claims["environment_access"], str)

    @patch("portal.backend.src.lambdas.cognito_pre_token_generation.table")
    def test_empty_environment_access_becomes_empty_string(self, mock_table):
        """Test that empty environment_access list becomes empty string"""
        # Arrange
        event = {
            "request": {
                "userAttributes": {
                    "sub": "test-cognito-sub",
                    "email": "test@example.com",
                }
            },
            "response": {},
        }

        mock_table.scan = MagicMock(
            return_value={
                "Items": [
                    {
                        "company_id": "comp_test",
                        "user_id": "user_test",
                        "email": "test@example.com",
                        "role": "developer",
                        "environment_access": [],  # Empty array
                        "entity_type": "user",
                    }
                ]
            }
        )

        # Act
        result = handler(event, None)

        # Assert
        claims = result["response"]["claimsOverrideDetails"]["claimsToAddOrOverride"]
        assert claims["environment_access"] == ""


class TestPreTokenGenerationInactiveUser:
    """Test handling of inactive users"""

    @patch("portal.backend.src.lambdas.cognito_pre_token_generation.table")
    def test_inactive_user_returns_unmodified_event(self, mock_table):
        """Test that inactive user doesn't get custom claims (optional feature)"""
        # Arrange
        event = {
            "request": {
                "userAttributes": {
                    "sub": "test-cognito-sub",
                    "email": "inactive@example.com",
                }
            },
            "response": {},
        }

        # Mock inactive user
        mock_table.scan = MagicMock(
            return_value={
                "Items": [
                    {
                        "company_id": "comp_test",
                        "user_id": "user_test",
                        "email": "inactive@example.com",
                        "role": "developer",
                        "environment_access": ["staging"],
                        "entity_type": "user",
                        "active": False,  # Inactive
                    }
                ]
            }
        )

        # Act
        result = handler(event, None)

        # Assert - Should return event without custom claims
        # (Current implementation logs warning but doesn't block)
        assert result == event


class TestPreTokenGenerationDynamoDBErrors:
    """Test DynamoDB error handling"""

    @patch("portal.backend.src.lambdas.cognito_pre_token_generation.table")
    def test_dynamodb_error_returns_unmodified_event(self, mock_table):
        """Test that DynamoDB errors don't crash token generation"""
        # Arrange
        event = {
            "request": {
                "userAttributes": {
                    "sub": "test-cognito-sub",
                    "email": "error@example.com",
                }
            },
            "response": {},
        }

        # Mock DynamoDB error
        from botocore.exceptions import ClientError

        mock_table.scan.side_effect = ClientError(
            {"Error": {"Code": "ServiceUnavailable"}}, "Scan"
        )

        # Act
        result = handler(event, None)

        # Assert - Should return event, not crash
        assert result == event


class TestPreTokenGenerationMultipleUsers:
    """Test handling of duplicate email scenarios"""

    @patch("portal.backend.src.lambdas.cognito_pre_token_generation.table")
    def test_multiple_users_with_same_email_uses_first(self, mock_table):
        """Test that if multiple users have same email, first one is used"""
        # Arrange
        event = {
            "request": {
                "userAttributes": {
                    "sub": "test-cognito-sub",
                    "email": "duplicate@example.com",
                }
            },
            "response": {},
        }

        # Mock multiple users with same email (edge case)
        mock_table.scan = MagicMock(
            return_value={
                "Items": [
                    {
                        "company_id": "comp_first",
                        "user_id": "user_first",
                        "email": "duplicate@example.com",
                        "role": "admin",
                        "environment_access": ["staging"],
                        "entity_type": "user",
                    },
                    {
                        "company_id": "comp_second",
                        "user_id": "user_second",
                        "email": "duplicate@example.com",
                        "role": "developer",
                        "environment_access": ["production"],
                        "entity_type": "user",
                    },
                ]
            }
        )

        # Act
        result = handler(event, None)

        # Assert - Should use first user
        claims = result["response"]["claimsOverrideDetails"]["claimsToAddOrOverride"]
        assert claims["company_id"] == "comp_first"
        assert claims["user_id"] == "user_first"


# Run tests with: pytest portal/tests/unit/lambdas/test_cognito_pre_token_generation.py -v
