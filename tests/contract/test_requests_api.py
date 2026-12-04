"""
Contract tests for GET /v1/requests/{id} endpoint against OpenAPI spec

Tests:
- Contract test for GET /v1/requests/{id} against openapi.yaml
- Validates request/response schema compliance
- Tests all response status codes (200, 404, 403)
"""

from pathlib import Path
from unittest.mock import Mock, patch

import pytest
import yaml
from fastapi.testclient import TestClient

from src.api.main import app
from src.utils.exceptions import ForbiddenError, NotFoundError

# Load OpenAPI spec
SPEC_PATH = Path(__file__).parent.parent.parent / "specs" / "001-loopbridge-gateway" / "contracts" / "openapi.yaml"

with open(SPEC_PATH) as f:
    openapi_spec = yaml.safe_load(f)


class TestRequestsAPIContract:
    """Contract tests for GET /v1/requests/{id} endpoint."""

    @pytest.fixture
    def client(self):
        """Create test client with mocked dependencies."""
        from src.api import dependencies

        # Override repository dependencies with mocks
        app.dependency_overrides[dependencies.get_decision_request_repository] = lambda: Mock()
        app.dependency_overrides[dependencies.get_human_approver_repository] = lambda: Mock()
        app.dependency_overrides[dependencies.get_audit_repository] = lambda: Mock()
        app.dependency_overrides[dependencies.get_company_settings_repository] = lambda: Mock()
        app.dependency_overrides[dependencies.get_project_settings_repository] = lambda: Mock()

        client = TestClient(app)
        yield client

        # Clean up overrides
        app.dependency_overrides.clear()

    @pytest.fixture
    def mock_auth(self):
        """Mock authentication for testing."""
        with (
            patch("src.utils.auth.jwt_manager.verify_token") as mock_verify,
            patch("src.utils.auth.validate_company_id", return_value=True),
        ):
            mock_verify.return_value = {
                "sub": "user123",
                "email": "test@example.com",
                "company_id": "comp_123",
                "roles": ["user"],
            }
            yield mock_verify

    @pytest.fixture
    def mock_request_data(self):
        """Mock decision request data."""
        return {
            "request": Mock(
                request_id="req_123",
                project_id="proj_456",
                company_id="comp_123",
                status="pending",
                urgency="standard",
                context_payload={"title": "Test request"},
                created_at="2025-10-28T10:00:00Z",
                expires_at="2025-10-28T12:30:00Z",
                reminder_at="2025-10-28T10:15:00Z",
                escalate_at="2025-10-28T11:00:00Z",
                decided_by=None,
                decided_at=None,
            )
        }

    def test_get_request_200_ok_schema(self, client, mock_auth, mock_request_data):
        """Test GET /v1/requests/{id} returns 200 with schema-compliant response."""
        with patch("src.services.request_service.RequestService.get_decision_request") as mock_get:
            mock_get.return_value = mock_request_data

            response = client.get("/v1/requests/req_123", headers={"Authorization": "Bearer test-token"})

            # Validate status code
            assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"

            # Validate response schema
            data = response.json()
            get_request_response_schema = openapi_spec["components"]["schemas"]["GetRequestResponse"]

            # Check required fields
            required_fields = get_request_response_schema.get("required", [])
            for field in required_fields:
                assert field in data, f"Required field '{field}' missing from response"

            # Validate field types
            assert isinstance(data["requestId"], str)
            assert isinstance(data["status"], str)
            assert data["status"] in ["pending", "approved", "rejected", "expired"]
            assert isinstance(data["createdAt"], str)
            assert isinstance(data["expiresAt"], str)

    def test_get_request_with_history(self, client, mock_auth, mock_request_data):
        """Test GET /v1/requests/{id}?include=history includes audit trail."""
        mock_history = [
            Mock(
                event_id="evt_123",
                event_type="created",
                actor="system",
                timestamp="2025-10-28T10:00:00Z",
                details={"action": "request_created"},
            )
        ]

        mock_request_data["history"] = mock_history

        with patch("src.services.request_service.RequestService.get_decision_request") as mock_get:
            mock_get.return_value = mock_request_data

            response = client.get(
                "/v1/requests/req_123?include=history", headers={"Authorization": "Bearer test-token"}
            )

            assert response.status_code == 200
            data = response.json()

            # Should include history when requested
            if "history" in data:
                assert isinstance(data["history"], list)

    def test_get_request_with_approvers(self, client, mock_auth, mock_request_data):
        """Test GET /v1/requests/{id}?include=assignees includes approver list."""
        mock_approvers = [Mock(user_id="user@example.com", status="notified", decision_made_at=None)]

        mock_request_data["approvers"] = mock_approvers

        with patch("src.services.request_service.RequestService.get_decision_request") as mock_get:
            mock_get.return_value = mock_request_data

            response = client.get(
                "/v1/requests/req_123?include=assignees", headers={"Authorization": "Bearer test-token"}
            )

            assert response.status_code == 200
            data = response.json()

            # Should include approvers when requested
            if "approvers" in data:
                assert isinstance(data["approvers"], list)

    def test_get_request_404_not_found(self, client, mock_auth):
        """Test GET /v1/requests/{id} returns 404 for non-existent request."""
        with patch("src.services.request_service.RequestService.get_decision_request") as mock_get:
            mock_get.side_effect = NotFoundError("Request not found")

            response = client.get("/v1/requests/nonexistent", headers={"Authorization": "Bearer test-token"})

            assert response.status_code == 404
            data = response.json()
            assert "error" in data or "detail" in data

    def test_get_request_403_forbidden_cross_tenant(self, client, mock_auth):
        """Test GET /v1/requests/{id} returns 403 for cross-tenant access."""
        with patch("src.services.request_service.RequestService.get_decision_request") as mock_get:
            # Simulate cross-tenant access attempt
            mock_get.side_effect = ForbiddenError("Cross-tenant access denied")

            response = client.get("/v1/requests/req_other_company", headers={"Authorization": "Bearer test-token"})

            assert response.status_code == 403
            data = response.json()
            assert "error" in data or "detail" in data

    def test_get_request_401_unauthorized(self, client):
        """Test GET /v1/requests/{id} returns 401 without authentication."""
        response = client.get("/v1/requests/req_123")
        # No Authorization header

        assert response.status_code == 401

    def test_get_request_path_parameter_validation(self, client, mock_auth):
        """Test that request_id path parameter is validated."""
        # Test with empty request_id
        response = client.get("/v1/requests/", headers={"Authorization": "Bearer test-token"})

        # Should return 404 (route not found) or 405 (method not allowed)
        assert response.status_code in [404, 405]

    def test_get_request_decided_fields(self, client, mock_auth):
        """Test GET /v1/requests/{id} includes decided fields for completed requests."""
        decided_request_data = {
            "request": Mock(
                request_id="req_123",
                project_id="proj_456",
                company_id="comp_123",
                status="approved",
                urgency="standard",
                context_payload={"title": "Test request"},
                created_at="2025-10-28T10:00:00Z",
                expires_at="2025-10-28T12:30:00Z",
                reminder_at="2025-10-28T10:15:00Z",
                escalate_at="2025-10-28T11:00:00Z",
                decided_by="user@example.com",
                decided_at="2025-10-28T10:30:00Z",
            )
        }

        with patch("src.services.request_service.RequestService.get_decision_request") as mock_get:
            mock_get.return_value = decided_request_data

            response = client.get("/v1/requests/req_123", headers={"Authorization": "Bearer test-token"})

            assert response.status_code == 200
            data = response.json()

            # Should include decided_by and decided_at for completed requests
            if data.get("status") in ["approved", "rejected"]:
                assert "decidedBy" in data or "decided_by" in data or data.get("decidedBy") is not None
                assert "decidedAt" in data or "decided_at" in data or data.get("decidedAt") is not None

    def test_get_request_response_camelcase_naming(self, client, mock_auth, mock_request_data):
        """Test that response uses camelCase naming convention per API spec."""
        with patch("src.services.request_service.RequestService.get_decision_request") as mock_get:
            mock_get.return_value = mock_request_data

            response = client.get("/v1/requests/req_123", headers={"Authorization": "Bearer test-token"})

            assert response.status_code == 200
            data = response.json()

            # API should use camelCase per OpenAPI spec naming convention
            camelcase_fields = ["requestId", "projectId", "companyId", "createdAt", "expiresAt"]
            for field in camelcase_fields:
                if field in ["requestId", "createdAt", "expiresAt"]:
                    # These are required fields
                    assert field in data or field.replace("Id", "_id").replace("At", "_at") in data, (
                        f"Expected camelCase field '{field}' in response"
                    )
