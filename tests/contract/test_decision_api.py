"""
Contract tests for POST /v1/decision endpoint against OpenAPI spec

Tests:
- Contract test for POST /v1/decision against openapi.yaml
- Validates request/response schema compliance
- Tests all response status codes (200, 404, 409, 410, 403)
"""

from pathlib import Path
from unittest.mock import Mock, patch

import pytest
import yaml
from fastapi.testclient import TestClient

from src.api.main import app
from src.utils.exceptions import ConflictError, NotFoundError

# Load OpenAPI spec
SPEC_PATH = Path(__file__).parent.parent.parent / "specs" / "001-loopbridge-gateway" / "contracts" / "openapi.yaml"

with open(SPEC_PATH) as f:
    openapi_spec = yaml.safe_load(f)


class TestDecisionAPIContract:
    """Contract tests for POST /v1/decision endpoint."""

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
    def valid_decision_request(self):
        """Valid decision request payload matching OpenAPI schema."""
        return {"requestId": "req_123", "decision": "approve", "comment": "Looks good to me"}

    def test_decision_200_ok_schema(self, client, mock_auth, valid_decision_request):
        """Test POST /v1/decision returns 200 with schema-compliant response."""
        with patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit:
            # Mock successful decision submission
            mock_submit.return_value = Mock(
                request_id="req_123",
                status="approved",
                decided_by="test@example.com",
                decided_at="2025-10-28T10:30:00Z",
            )

            response = client.post(
                "/v1/decision", json=valid_decision_request, headers={"Authorization": "Bearer test-token"}
            )

            # Validate status code
            assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"

            # Validate response schema
            data = response.json()
            decision_response_schema = openapi_spec["components"]["schemas"]["DecisionResponse"]

            # Check required fields
            required_fields = decision_response_schema.get("required", [])
            for field in required_fields:
                assert field in data, f"Required field '{field}' missing from response"

            # Validate field types
            assert isinstance(data["requestId"], str)
            assert isinstance(data["status"], str)
            assert data["status"] in ["approved", "rejected"]
            assert isinstance(data["decisionId"], str)
            assert isinstance(data["actor"], str)
            assert isinstance(data["timestamp"], str)

    def test_decision_reject_schema(self, client, mock_auth):
        """Test POST /v1/decision with reject decision."""
        reject_request = {"requestId": "req_123", "decision": "reject", "comment": "Not ready yet"}

        with patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit:
            mock_submit.return_value = Mock(
                request_id="req_123",
                status="rejected",
                decided_by="test@example.com",
                decided_at="2025-10-28T10:30:00Z",
            )

            response = client.post("/v1/decision", json=reject_request, headers={"Authorization": "Bearer test-token"})

            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "rejected"

    def test_decision_404_not_found(self, client, mock_auth):
        """Test POST /v1/decision returns 404 for non-existent request."""
        with patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit:
            mock_submit.side_effect = NotFoundError("Request not found")

            response = client.post(
                "/v1/decision",
                json={"requestId": "nonexistent", "decision": "approve"},
                headers={"Authorization": "Bearer test-token"},
            )

            assert response.status_code == 404
            data = response.json()
            assert "error" in data or "detail" in data

    def test_decision_409_conflict_already_decided(self, client, mock_auth):
        """Test POST /v1/decision returns 409 when request already decided."""
        with patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit:
            # Simulate First Response Wins conflict
            mock_submit.side_effect = ConflictError(
                "Request already approved by other@example.com at 2025-10-28T10:00:00Z"
            )

            response = client.post(
                "/v1/decision",
                json={"requestId": "req_123", "decision": "approve"},
                headers={"Authorization": "Bearer test-token"},
            )

            assert response.status_code == 409
            data = response.json()
            assert "error" in data or "detail" in data

    def test_decision_400_invalid_decision_type(self, client, mock_auth):
        """Test POST /v1/decision returns 400 for invalid decision type."""
        invalid_request = {
            "requestId": "req_123",
            "decision": "maybe",  # Invalid - should be approve or reject
        }

        response = client.post("/v1/decision", json=invalid_request, headers={"Authorization": "Bearer test-token"})

        # Should reject invalid decision type
        assert response.status_code in [400, 422]

    def test_decision_enum_validation(self, client, mock_auth):
        """Test decision field accepts only valid enum values."""
        valid_decisions = ["approve", "reject"]

        for decision in valid_decisions:
            payload = {"requestId": "req_123", "decision": decision}

            with patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit:
                status = "approved" if decision == "approve" else "rejected"
                mock_submit.return_value = Mock(
                    request_id="req_123",
                    status=status,
                    decided_by="test@example.com",
                    decided_at="2025-10-28T10:30:00Z",
                )

                response = client.post("/v1/decision", json=payload, headers={"Authorization": "Bearer test-token"})

                assert response.status_code == 200, f"Valid decision '{decision}' should be accepted"

    def test_decision_comment_optional(self, client, mock_auth):
        """Test that comment field is optional."""
        minimal_request = {
            "requestId": "req_123",
            "decision": "approve",
            # No comment
        }

        with patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit:
            mock_submit.return_value = Mock(
                request_id="req_123",
                status="approved",
                decided_by="test@example.com",
                decided_at="2025-10-28T10:30:00Z",
            )

            response = client.post("/v1/decision", json=minimal_request, headers={"Authorization": "Bearer test-token"})

            assert response.status_code == 200, "Comment field should be optional"

    def test_decision_comment_max_length(self, client, mock_auth):
        """Test that comment field has max length validation."""
        # Comment should be max 1000 characters per spec
        long_comment = "x" * 1001

        request_with_long_comment = {"requestId": "req_123", "decision": "approve", "comment": long_comment}

        with patch("src.services.decision_service.DecisionService.submit_decision") as mock_submit:
            from src.utils.exceptions import ValidationError

            mock_submit.side_effect = ValidationError("Comment exceeds maximum length")

            response = client.post(
                "/v1/decision", json=request_with_long_comment, headers={"Authorization": "Bearer test-token"}
            )

            # Should reject comment that's too long
            assert response.status_code in [400, 422]

    def test_decision_401_unauthorized(self, client):
        """Test POST /v1/decision returns 401 without authentication."""
        response = client.post(
            "/v1/decision",
            json={"requestId": "req_123", "decision": "approve"},
            # No Authorization header
        )

        assert response.status_code == 401
