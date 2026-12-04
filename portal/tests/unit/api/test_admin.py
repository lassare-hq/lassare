"""
Unit Tests for Admin API Endpoints

Tests for portal/backend/src/api/admin.py

Covers:
- GET /admin/companies/{id}/users returns correct data
"""

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

# Set env vars before importing
os.environ["PORTAL_TABLE_NAME"] = "test-portal-table"
os.environ["LOG_LEVEL"] = "DEBUG"
os.environ["AWS_REGION"] = "us-east-1"
os.environ["COGNITO_USER_POOL_ID"] = "us-east-1_test"
os.environ["COGNITO_CLIENT_ID"] = "test-client-id"

# Add portal directory to sys.path for imports
portal_root = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(portal_root))


class TestListCompanyUsersEndpoint:
    """Tests for GET /admin/companies/{id}/users"""

    @patch("portal.backend.src.api.admin.dynamodb")
    async def test_list_users_success(self, mock_dynamodb):
        """Test listing users returns correct data"""
        from portal.backend.src.api.admin import list_company_users

        mock_table = MagicMock()
        mock_dynamodb.Table.return_value = mock_table
        mock_table.query.return_value = {
            "Items": [
                {
                    "PK": "COMPANY#comp_123",
                    "SK": "USER#user_1",
                    "user_id": "user_1",
                    "email": "admin@test.com",
                    "full_name": "Admin User",
                    "role": "admin",
                    "status": "active",
                    "last_login": "2026-01-15T10:00:00Z",
                },
                {
                    "PK": "COMPANY#comp_123",
                    "SK": "USER#user_2",
                    "user_id": "user_2",
                    "email": "member@test.com",
                    "full_name": "Team Member",
                    "role": "member",
                    "status": "active",
                    "last_login": None,
                },
            ],
            "Count": 2,
        }

        admin_user = {"user_id": "admin_123", "email": "admin@lassare.com"}

        result = await list_company_users(
            company_id="comp_123",
            admin_user=admin_user,
        )

        assert len(result.users) == 2
        assert result.users[0].email == "admin@test.com"
        assert result.users[0].role == "admin"
        assert result.users[1].email == "member@test.com"
        assert result.users[1].role == "member"

    @patch("portal.backend.src.api.admin.dynamodb")
    async def test_list_users_empty(self, mock_dynamodb):
        """Test listing users for company with no users"""
        from portal.backend.src.api.admin import list_company_users

        mock_table = MagicMock()
        mock_dynamodb.Table.return_value = mock_table
        mock_table.query.return_value = {"Items": [], "Count": 0}

        admin_user = {"user_id": "admin_123", "email": "admin@lassare.com"}

        result = await list_company_users(
            company_id="comp_empty",
            admin_user=admin_user,
        )

        assert len(result.users) == 0
