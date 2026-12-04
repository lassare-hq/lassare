"""
Contract tests for GET /v1/logs endpoint against OpenAPI spec

Tests:
- Contract test for GET /v1/logs against openapi.yaml
- Validates request/response schema compliance
- Tests all response status codes (200, 400, 401, 403)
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


class TestLogsAPIContract:
    """Contract tests for GET /v1/logs endpoint."""

    @pytest.fixture
    def client(self):
        """Create test client with mocked dependencies."""
        from src.api import dependencies

        # Override repository dependencies with mocks
        app.dependency_overrides[dependencies.get_audit_repository] = lambda: Mock()

        client = TestClient(app)
        yield client

        # Clean up overrides
        app.dependency_overrides.clear()

    @pytest.fixture
    def mock_admin_auth(self):
        """Mock admin authentication for testing."""
        with (
            patch("src.utils.auth.jwt_manager.verify_token") as mock_verify,
            patch("src.utils.auth.validate_company_id", return_value=True),
        ):
            mock_verify.return_value = {
                "sub": "admin123",
                "email": "admin@example.com",
                "company_id": "comp_123",
                "roles": ["admin"],
            }
            yield mock_verify

    @pytest.fixture
    def mock_non_admin_auth(self):
        """Mock non-admin authentication for testing."""
        with (
            patch("src.utils.auth.jwt_manager.verify_token") as mock_verify,
            patch("src.utils.auth.validate_company_id", return_value=True),
        ):
            mock_verify.return_value = {
                "sub": "user123",
                "email": "user@example.com",
                "company_id": "comp_123",
                "roles": ["user"],
            }
            yield mock_verify

    def test_logs_200_success_schema(self, client, mock_admin_auth):
        """Test GET /v1/logs returns 200 with schema-compliant response."""
        with patch("src.services.audit_service.AuditService.query_logs") as mock_query:
            # Mock successful query with sample audit entries
            mock_query.return_value = {
                "items": [
                    Mock(
                        request_id="req_123",
                        company_id="comp_123",
                        event_type="request.created",
                        actor="user@example.com",
                        details={"message": "Request created"},
                        timestamp="2025-10-28T10:00:00Z",
                    ),
                    Mock(
                        request_id="req_123",
                        company_id="comp_123",
                        event_type="request.decided",
                        actor="admin@example.com",
                        details={"decision": "approve"},
                        timestamp="2025-10-28T10:05:00Z",
                    ),
                ],
                "next_cursor": "cursor_abc123",
            }

            response = client.get("/v1/logs", headers={"Authorization": "Bearer test-token"})

            # Validate status code
            assert response.status_code == 200, f"Expected 200, got {response.status_code}: {response.text}"

            # Validate response schema against OpenAPI spec
            data = response.json()

            # Check top-level structure
            assert "items" in data, "Response must contain 'items' array"
            assert isinstance(data["items"], list), "'items' must be an array"

            # Check optional pagination cursor
            assert "nextCursor" in data, "Response must contain 'nextCursor' field"

            # Validate each audit entry structure
            for item in data["items"]:
                assert "requestId" in item
                assert "companyId" in item
                assert "eventType" in item
                assert "actor" in item
                assert "details" in item
                assert "timestamp" in item

                assert isinstance(item["requestId"], str)
                assert isinstance(item["companyId"], str)
                assert isinstance(item["eventType"], str)
                assert isinstance(item["actor"], str)
                assert isinstance(item["details"], dict)
                assert isinstance(item["timestamp"], str)

    def test_logs_200_with_filters(self, client, mock_admin_auth):
        """Test GET /v1/logs with query parameters."""
        with patch("src.services.audit_service.AuditService.query_logs") as mock_query:
            mock_query.return_value = {"items": [], "next_cursor": None}

            response = client.get(
                "/v1/logs",
                params={
                    "start": "2025-10-28T00:00:00Z",
                    "end": "2025-10-28T23:59:59Z",
                    "actorId": "user@example.com",
                    "eventType": "request.created",
                    "requestId": "req_123",
                    "limit": 50,
                },
                headers={"Authorization": "Bearer test-token"},
            )

            assert response.status_code == 200
            assert mock_query.called

    def test_logs_400_invalid_time_format(self, client, mock_admin_auth):
        """Test GET /v1/logs returns 400 for invalid time format."""
        response = client.get(
            "/v1/logs", params={"start": "invalid-timestamp"}, headers={"Authorization": "Bearer test-token"}
        )

        assert response.status_code == 400, f"Expected 400 for invalid timestamp, got {response.status_code}"

        data = response.json()
        assert "detail" in data
        assert "invalid" in data["detail"].lower() or "format" in data["detail"].lower()

    def test_logs_400_start_after_end(self, client, mock_admin_auth):
        """Test GET /v1/logs returns 400 when start > end."""
        response = client.get(
            "/v1/logs",
            params={"start": "2025-10-28T23:59:59Z", "end": "2025-10-28T00:00:00Z"},
            headers={"Authorization": "Bearer test-token"},
        )

        assert response.status_code == 400
        data = response.json()
        assert "detail" in data
        assert "before" in data["detail"].lower()

    def test_logs_400_invalid_event_type(self, client, mock_admin_auth):
        """Test GET /v1/logs returns 400 for invalid event type."""
        response = client.get(
            "/v1/logs", params={"eventType": "invalid_event_type"}, headers={"Authorization": "Bearer test-token"}
        )

        assert response.status_code == 400
        data = response.json()
        assert "detail" in data
        assert "invalid" in data["detail"].lower()

    def test_logs_401_unauthorized(self, client):
        """Test GET /v1/logs returns 401 without authentication."""
        response = client.get("/v1/logs")

        assert response.status_code == 401, f"Expected 401, got {response.status_code}"
        data = response.json()
        assert "error" in data

    def test_logs_403_non_admin(self, client, mock_non_admin_auth):
        """Test GET /v1/logs returns 403 for non-admin users."""
        response = client.get("/v1/logs", headers={"Authorization": "Bearer test-token"})

        # Admin-only endpoint should return 403 for non-admins
        assert response.status_code == 403, f"Expected 403 for non-admin, got {response.status_code}"

    def test_logs_pagination_cursor(self, client, mock_admin_auth):
        """Test GET /v1/logs pagination with cursor."""
        with patch("src.services.audit_service.AuditService.query_logs") as mock_query:
            mock_query.return_value = {"items": [], "next_cursor": None}

            response = client.get(
                "/v1/logs",
                params={"cursor": "cursor_abc123", "limit": 100},
                headers={"Authorization": "Bearer test-token"},
            )

            assert response.status_code == 200
            assert mock_query.called

            # Verify cursor was passed to service
            call_args = mock_query.call_args
            assert call_args.kwargs.get("cursor") == "cursor_abc123"
            assert call_args.kwargs.get("limit") == 100

    def test_logs_limit_validation(self, client, mock_admin_auth):
        """Test GET /v1/logs validates limit parameter."""
        # Test limit too small
        response = client.get("/v1/logs", params={"limit": 0}, headers={"Authorization": "Bearer test-token"})
        assert response.status_code in [400, 422], "Limit 0 should be rejected"

        # Test limit too large
        response = client.get("/v1/logs", params={"limit": 10000}, headers={"Authorization": "Bearer test-token"})
        assert response.status_code in [400, 422], "Limit >1000 should be rejected"

        # Test valid limit
        with patch("src.services.audit_service.AuditService.query_logs") as mock_query:
            mock_query.return_value = {"items": [], "next_cursor": None}

            response = client.get("/v1/logs", params={"limit": 100}, headers={"Authorization": "Bearer test-token"})
            assert response.status_code == 200, "Valid limit should be accepted"

    def test_logs_multi_tenancy(self, client, mock_admin_auth):
        """Test GET /v1/logs enforces multi-tenancy isolation."""
        with patch("src.services.audit_service.AuditService.query_logs") as mock_query:
            mock_query.return_value = {"items": [], "next_cursor": None}

            response = client.get("/v1/logs", headers={"Authorization": "Bearer test-token"})

            assert response.status_code == 200
            assert mock_query.called

            # Verify company_id from JWT was passed to query
            call_args = mock_query.call_args
            assert call_args.kwargs.get("company_id") == "comp_123"

    def test_logs_empty_result(self, client, mock_admin_auth):
        """Test GET /v1/logs handles empty results correctly."""
        with patch("src.services.audit_service.AuditService.query_logs") as mock_query:
            mock_query.return_value = {"items": [], "next_cursor": None}

            response = client.get("/v1/logs", headers={"Authorization": "Bearer test-token"})

            assert response.status_code == 200
            data = response.json()
            assert data["items"] == []
            assert data["nextCursor"] is None
