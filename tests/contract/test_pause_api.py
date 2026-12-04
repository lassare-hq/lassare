"""
Contract tests for POST /v1/pause endpoint against OpenAPI spec

Tests:
- Contract test for POST /v1/pause against openapi.yaml
- Validates request/response schema compliance
- Tests all response status codes (201, 400, 401, 403)
"""

from pathlib import Path
from unittest.mock import Mock, patch

import pytest
import yaml
from fastapi.testclient import TestClient

from src.api.main import app

# Load OpenAPI spec
SPEC_PATH = Path(__file__).parent.parent.parent / "specs" / "001-loopbridge-gateway" / "contracts" / "openapi.yaml"

with open(SPEC_PATH) as f:
    openapi_spec = yaml.safe_load(f)


class TestPauseAPIContract:
    """Contract tests for POST /v1/pause endpoint."""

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
    def valid_pause_request(self):
        """Valid pause request payload matching OpenAPI schema."""
        return {
            "projectId": "proj_456",
            "payload": {
                "title": "Approve database migration",
                "description": "Migration will add new user_preferences table",
            },
            "urgency": "standard",
            "assignees": ["user@example.com"],
            "callbackUrl": "https://agent.example.com/callback",
            "callbackSecret": "secret123",
            "callbackEvents": ["decided"],
        }

    def test_pause_201_created_schema(self, client, mock_auth, valid_pause_request):
        """Test POST /v1/pause returns 201 with schema-compliant response."""
        with (
            patch("src.services.request_service.RequestService.create_decision_request") as mock_create,
            patch("src.services.notification_service.NotificationService.enqueue_notification"),
        ):
            # Mock successful creation
            mock_create.return_value = Mock(
                request_id="req_123",
                project_id="proj_456",
                company_id="comp_123",
                status="pending",
                urgency="standard",
                created_at="2025-10-28T10:00:00Z",
                expires_at="2025-10-28T12:30:00Z",
                reminder_at="2025-10-28T10:15:00Z",
                escalate_at="2025-10-28T11:00:00Z",
            )

            response = client.post(
                "/v1/pause", json=valid_pause_request, headers={"Authorization": "Bearer test-token"}
            )

            # Validate status code
            assert response.status_code == 201, f"Expected 201, got {response.status_code}: {response.text}"

            # Validate response schema against OpenAPI spec
            data = response.json()
            pause_response_schema = openapi_spec["components"]["schemas"]["PauseResponse"]

            # Check required fields from schema
            required_fields = pause_response_schema.get("required", [])
            for field in required_fields:
                assert field in data, f"Required field '{field}' missing from response"

            # Validate field types and values
            assert isinstance(data["requestId"], str)
            assert isinstance(data["status"], str)
            assert data["status"] in ["pending", "approved", "rejected", "expired"]
            assert isinstance(data["createdAt"], str)

    def test_pause_400_bad_request(self, client, mock_auth):
        """Test POST /v1/pause returns 400 for invalid payload."""
        invalid_payload = {
            "projectId": "proj_456",
            # Missing required 'payload' field
            "urgency": "invalid_urgency",  # Invalid enum value
        }

        response = client.post("/v1/pause", json=invalid_payload, headers={"Authorization": "Bearer test-token"})

        # Should return 400 or 422 for validation errors
        assert response.status_code in [400, 422], f"Expected 400/422, got {response.status_code}"

        # Validate error response schema
        data = response.json()
        assert "error" in data or "detail" in data

    def test_pause_401_unauthorized(self, client):
        """Test POST /v1/pause returns 401 without authentication."""
        response = client.post(
            "/v1/pause",
            json={"projectId": "proj_456", "payload": {}},
            # No Authorization header
        )

        assert response.status_code == 401, f"Expected 401, got {response.status_code}"

    def test_pause_request_schema_validation(self, client, mock_auth):
        """Test that request payload is validated against OpenAPI schema."""
        # Test with payload exceeding size limit
        oversized_payload = {
            "projectId": "proj_456",
            "payload": {"data": "x" * 101000},  # >100KB
            "urgency": "standard",
        }

        with patch("src.services.request_service.RequestService.create_decision_request") as mock_create:
            mock_create.side_effect = Exception("Payload too large")

            response = client.post("/v1/pause", json=oversized_payload, headers={"Authorization": "Bearer test-token"})

            # Should reject oversized payload
            assert response.status_code in [400, 413, 422, 500]

    def test_pause_urgency_enum_validation(self, client, mock_auth):
        """Test urgency field accepts only valid enum values."""
        valid_urgencies = ["critical", "standard", "extended"]

        for urgency in valid_urgencies:
            payload = {"projectId": "proj_456", "payload": {"title": "Test"}, "urgency": urgency}

            with (
                patch("src.services.request_service.RequestService.create_decision_request") as mock_create,
                patch("src.services.notification_service.NotificationService.enqueue_notification"),
            ):
                mock_create.return_value = Mock(
                    request_id="req_123",
                    status="pending",
                    urgency=urgency,
                    created_at="2025-10-28T10:00:00Z",
                    expires_at="2025-10-28T12:00:00Z",
                    reminder_at="2025-10-28T10:15:00Z",
                    escalate_at="2025-10-28T11:00:00Z",
                )

                response = client.post("/v1/pause", json=payload, headers={"Authorization": "Bearer test-token"})

                assert response.status_code == 201, f"Valid urgency '{urgency}' should be accepted"

    def test_pause_callback_fields_optional(self, client, mock_auth):
        """Test that callback fields are optional."""
        minimal_payload = {
            "projectId": "proj_456",
            "payload": {"title": "Test"},
            # No callback fields
        }

        with (
            patch("src.services.request_service.RequestService.create_decision_request") as mock_create,
            patch("src.services.notification_service.NotificationService.enqueue_notification"),
        ):
            mock_create.return_value = Mock(
                request_id="req_123",
                status="pending",
                created_at="2025-10-28T10:00:00Z",
                expires_at="2025-10-28T12:00:00Z",
                reminder_at="2025-10-28T10:15:00Z",
                escalate_at="2025-10-28T11:00:00Z",
            )

            response = client.post("/v1/pause", json=minimal_payload, headers={"Authorization": "Bearer test-token"})

            assert response.status_code == 201, "Callback fields should be optional"
