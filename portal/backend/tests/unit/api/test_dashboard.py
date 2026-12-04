"""
Unit Tests for Dashboard Stats API

Tests that GET /dashboard/stats returns correct response shape and data.
Used as a regression test when optimizing query patterns.
"""

import os

# Set required env vars before any portal imports
os.environ.setdefault("PORTAL_TABLE_NAME", "test-portal-table")
os.environ.setdefault("AWS_REGION", "us-east-1")
os.environ.setdefault("COGNITO_USER_POOL_ID", "us-east-1_test")
os.environ.setdefault("COGNITO_CLIENT_ID", "test-client-id")
os.environ.setdefault("CURRENT_TERMS_VERSION", "2024.1")
os.environ.setdefault("CURRENT_PRIVACY_VERSION", "2024.1")
os.environ.setdefault("CURRENT_DPA_VERSION", "2024.1")

import pytest
from unittest.mock import MagicMock, patch
from datetime import datetime, UTC

from fastapi.testclient import TestClient
from portal.backend.src.main import app
from portal.backend.src.api.dependencies import get_current_user
from portal.backend.src.api import dashboard as dashboard_module


ADMIN_USER = {
    "company_id": "comp_TEST123",
    "role": "admin",
    "environment_access": ["staging", "production"],
    "email": "admin@test.com",
    "user_id": "user_TEST123",
}


def _make_mock_data():
    """Create mock repository data."""
    now = datetime.now(UTC)

    mock_project = MagicMock()
    mock_project.project_id = "proj_TEST123"
    mock_project.project_name = "Test Project"
    mock_project.description = "A test project"
    mock_project.environment_id = "production"

    mock_request_pending = MagicMock()
    mock_request_pending.project_id = "proj_TEST123"
    mock_request_pending.status = "pending"
    mock_request_pending.created_at = now.isoformat()

    mock_request_approved = MagicMock()
    mock_request_approved.project_id = "proj_TEST123"
    mock_request_approved.status = "approved"
    mock_request_approved.created_at = now.isoformat()

    mock_webhook = MagicMock()
    mock_webhook.project_id = "proj_TEST123"
    mock_webhook.circuit_breaker_open = False
    mock_webhook.live_failures = 0

    mock_approver = MagicMock()
    mock_approver.status = MagicMock()
    mock_approver.status.value = "verified"
    mock_approver.environment_id = "production"

    mock_api_key = MagicMock()
    mock_api_key.is_personal = False
    mock_api_key.environment = "production"

    mock_policy = MagicMock()

    mock_company = MagicMock()
    mock_company.timezone = "UTC"

    mock_invitation = MagicMock()

    return {
        "projects": [mock_project],
        "requests": [mock_request_pending, mock_request_approved],
        "webhooks": [mock_webhook],
        "approvers": [mock_approver],
        "api_keys": [mock_api_key],
        "policies": [mock_policy],
        "company": mock_company,
        "invitations": [mock_invitation],
    }


@pytest.fixture(autouse=True)
def override_auth():
    """Override auth dependency for all tests."""
    app.dependency_overrides[get_current_user] = lambda: ADMIN_USER
    yield
    app.dependency_overrides.clear()


@pytest.fixture
def mocks():
    """Patch all dashboard repositories and return mock handles."""
    data = _make_mock_data()

    with (
        patch.object(dashboard_module, "project_repo") as mock_project_repo,
        patch.object(dashboard_module, "company_repo") as mock_company_repo,
        patch.object(dashboard_module, "gateway_request_repo") as mock_gw_repo,
        patch.object(dashboard_module, "webhook_repo") as mock_webhook_repo,
        patch.object(dashboard_module, "team_invitation_repo") as mock_invitation_repo,
        patch.object(dashboard_module, "approver_repo") as mock_approver_repo,
        patch.object(dashboard_module, "api_key_repo") as mock_api_key_repo,
        patch.object(dashboard_module, "policy_repo") as mock_policy_repo,
    ):
        mock_project_repo.list_by_environment.return_value = data["projects"]
        mock_project_repo.list_by_company.return_value = data["projects"]
        mock_company_repo.get_by_id.return_value = data["company"]
        mock_gw_repo.query_by_company.return_value = (data["requests"], None)
        mock_webhook_repo.list_by_company.return_value = data["webhooks"]
        mock_invitation_repo.list_by_company.return_value = data["invitations"]
        mock_approver_repo.list_by_company.return_value = data["approvers"]
        mock_api_key_repo.list_by_company.return_value = data["api_keys"]
        mock_policy_repo.list_by_project.return_value = data["policies"]

        yield {
            "project_repo": mock_project_repo,
            "company_repo": mock_company_repo,
            "gateway_request_repo": mock_gw_repo,
            "webhook_repo": mock_webhook_repo,
            "team_invitation_repo": mock_invitation_repo,
            "approver_repo": mock_approver_repo,
            "api_key_repo": mock_api_key_repo,
            "policy_repo": mock_policy_repo,
        }


client = TestClient(app)


class TestDashboardStats:
    """Tests for GET /dashboard/stats endpoint."""

    def test_response_shape(self, mocks):
        """Verify response contains all expected fields with correct types."""
        response = client.get("/v1/dashboard/stats?environment=production")
        assert response.status_code == 200

        data = response.json()

        # Required top-level fields
        assert "environment" in data
        assert "availableEnvironments" in data
        assert "pendingApprovals" in data
        assert "requestsToday" in data
        assert "approvalRate7d" in data
        assert "webhookHealth" in data
        assert "webhookFailures24h" in data
        assert "projects" in data
        assert "alerts" in data

        # Types
        assert isinstance(data["environment"], str)
        assert isinstance(data["availableEnvironments"], list)
        assert isinstance(data["pendingApprovals"], int)
        assert isinstance(data["requestsToday"], int)
        assert isinstance(data["approvalRate7d"], (int, float))
        assert isinstance(data["webhookHealth"], str)
        assert isinstance(data["webhookFailures24h"], int)
        assert isinstance(data["projects"], list)
        assert isinstance(data["alerts"], list)

    def test_correct_stats(self, mocks):
        """Verify stats are computed correctly from mock data."""
        response = client.get("/v1/dashboard/stats?environment=production")
        data = response.json()

        assert data["environment"] == "production"
        assert data["pendingApprovals"] == 1  # 1 pending request
        assert data["requestsToday"] == 2  # both requests are "today"
        assert data["webhookHealth"] == "ok"
        assert data["webhookFailures24h"] == 0
        assert data["approvalRate7d"] == 100.0

    def test_project_summaries(self, mocks):
        """Verify project summaries are included."""
        response = client.get("/v1/dashboard/stats?environment=production")
        data = response.json()

        assert len(data["projects"]) == 1
        proj = data["projects"][0]
        assert proj["projectId"] == "proj_TEST123"
        assert proj["projectName"] == "Test Project"
        assert proj["requestsToday"] == 2
        assert proj["pendingCount"] == 1

    def test_admin_stats_present(self, mocks):
        """Admin users get team invitation and approver verification counts."""
        response = client.get("/v1/dashboard/stats?environment=production")
        data = response.json()

        assert "pendingTeamInvitations" in data
        assert "pendingApproverVerifications" in data

    def test_onboarding_complete(self, mocks):
        """When all onboarding steps complete, onboarding is null."""
        response = client.get("/v1/dashboard/stats?environment=production")
        data = response.json()

        # All checks pass (has project, approver, policy, api key, first request)
        assert data["onboarding"] is None

    def test_no_duplicate_approver_queries(self, mocks):
        """Approver repo should be called at most once."""
        response = client.get("/v1/dashboard/stats?environment=production")
        assert response.status_code == 200

        assert mocks["approver_repo"].list_by_company.call_count <= 1, (
            f"approver_repo.list_by_company called {mocks['approver_repo'].list_by_company.call_count}x, expected 1"
        )

    def test_no_duplicate_project_queries(self, mocks):
        """Project repo should not query company-wide when we already have env projects."""
        response = client.get("/v1/dashboard/stats?environment=production")
        assert response.status_code == 200

        assert mocks["project_repo"].list_by_company.call_count == 0, (
            f"project_repo.list_by_company called {mocks['project_repo'].list_by_company.call_count}x, expected 0"
        )

    def test_no_duplicate_gateway_queries(self, mocks):
        """Gateway request repo should be called at most once."""
        response = client.get("/v1/dashboard/stats?environment=production")
        assert response.status_code == 200

        assert mocks["gateway_request_repo"].query_by_company.call_count <= 1, (
            f"gateway_request_repo.query_by_company called {mocks['gateway_request_repo'].query_by_company.call_count}x, expected 1"
        )

    def test_invalid_environment(self, mocks):
        """Invalid environment returns 400."""
        response = client.get("/v1/dashboard/stats?environment=invalid")
        assert response.status_code == 400

    def test_default_environment(self, mocks):
        """No environment param defaults to production (admin has access)."""
        response = client.get("/v1/dashboard/stats")
        assert response.status_code == 200
        data = response.json()
        assert data["environment"] == "production"
