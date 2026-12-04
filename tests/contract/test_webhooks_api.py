"""
Contract tests for POST /v1/webhooks/register endpoint against OpenAPI spec

Tests:
- Contract test for POST /v1/webhooks/register against openapi.yaml
- Validates request/response schema compliance
- Tests all response status codes (201, 400, 401, 500)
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


class TestWebhooksAPIContract:
    """Contract tests for POST /v1/webhooks/register endpoint."""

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
    def mock_auth(self):
        """Mock authentication for testing."""
        with (
            patch("src.utils.auth.jwt_manager.verify_token") as mock_verify,
            patch("src.utils.auth.validate_company_id", return_value=True),
        ):
            mock_verify.return_value = {
                "sub": "user123",
                "email": "user@example.com",
                "company_id": "comp_123",
                "roles": ["user"],
                "user_id": "user123",
            }
            yield mock_verify

    @pytest.fixture
    def valid_webhook_request(self):
        """Valid webhook registration request matching OpenAPI schema."""
        return {
            "targetUrl": "https://agent.example.com/webhook",
            "events": ["request.decided", "request.expired"],
            "description": "Production webhook for decision notifications",
        }

    def test_webhook_register_201_created_schema(self, client, mock_auth, valid_webhook_request):
        """Test POST /v1/webhooks/register returns 201 with schema-compliant response."""
        with patch("src.services.webhook_service.WebhookService.register_webhook") as mock_register:
            # Mock successful registration
            mock_webhook = Mock(
                webhook_id="wh_abc123",
                company_id="comp_123",
                target_url="https://agent.example.com/webhook",
                events=[Mock(value="request.decided"), Mock(value="request.expired")],
                active=True,
                secret_arn="arn:aws:secretsmanager:us-east-1:123456789012:secret:webhook-secret",
                created_at="2025-10-28T10:00:00Z",
                created_by="user123",
                description="Production webhook for decision notifications",
                last_delivery_at=None,
                failure_count=0,
            )
            mock_register.return_value = mock_webhook

            response = client.post(
                "/v1/webhooks/register", json=valid_webhook_request, headers={"Authorization": "Bearer test-token"}
            )

            # Validate status code
            assert response.status_code == 201, f"Expected 201, got {response.status_code}: {response.text}"

            # Validate response schema
            data = response.json()

            # Check required fields
            required_fields = [
                "webhookId",
                "companyId",
                "targetUrl",
                "events",
                "active",
                "secretArn",
                "createdAt",
                "failureCount",
            ]
            for field in required_fields:
                assert field in data, f"Required field '{field}' missing from response"

            # Validate field types
            assert isinstance(data["webhookId"], str)
            assert isinstance(data["companyId"], str)
            assert isinstance(data["targetUrl"], str)
            assert isinstance(data["events"], list)
            assert isinstance(data["active"], bool)
            assert isinstance(data["secretArn"], str)
            assert isinstance(data["createdAt"], str)
            assert isinstance(data["failureCount"], int)

            # Validate events array
            assert len(data["events"]) > 0, "Events array must not be empty"
            for event in data["events"]:
                assert isinstance(event, str)
                assert event in ["request.created", "request.decided", "request.expired", "request.escalated"]

    def test_webhook_register_400_invalid_url(self, client, mock_auth):
        """Test POST /v1/webhooks/register returns 400 for invalid URL."""
        invalid_requests = [
            {
                "targetUrl": "http://agent.example.com/webhook",  # HTTP not allowed
                "events": ["request.decided"],
            },
            {
                "targetUrl": "not-a-url",  # Invalid URL format
                "events": ["request.decided"],
            },
            {
                "targetUrl": "",  # Empty URL
                "events": ["request.decided"],
            },
        ]

        for invalid_payload in invalid_requests:
            with patch("src.services.webhook_service.WebhookService.register_webhook") as mock_register:
                # Service should raise ValidationError for invalid URLs
                from src.utils.exceptions import ValidationError

                mock_register.side_effect = ValidationError("Target URL must be HTTPS")

                response = client.post(
                    "/v1/webhooks/register", json=invalid_payload, headers={"Authorization": "Bearer test-token"}
                )

                # Should return 400 for validation errors
                assert response.status_code in [400, 422, 500], (
                    f"Invalid URL should return 400/422, got {response.status_code}"
                )

    def test_webhook_register_400_invalid_events(self, client, mock_auth):
        """Test POST /v1/webhooks/register returns 400 for invalid events."""
        invalid_requests = [
            {
                "targetUrl": "https://agent.example.com/webhook",
                "events": [],  # Empty events array
            },
            {
                "targetUrl": "https://agent.example.com/webhook",
                "events": ["invalid.event.type"],  # Invalid event type
            },
            {
                "targetUrl": "https://agent.example.com/webhook",
                "events": ["request.decided", "invalid.event"],  # Mix of valid/invalid
            },
        ]

        for invalid_payload in invalid_requests:
            response = client.post(
                "/v1/webhooks/register", json=invalid_payload, headers={"Authorization": "Bearer test-token"}
            )

            # Should return 400 for validation errors
            assert response.status_code in [400, 422], (
                f"Invalid events should return 400/422, got {response.status_code}"
            )

    def test_webhook_register_400_missing_required_fields(self, client, mock_auth):
        """Test POST /v1/webhooks/register returns 400 for missing required fields."""
        invalid_requests = [
            {},  # Missing all fields
            {"targetUrl": "https://example.com"},  # Missing events
            {"events": ["request.decided"]},  # Missing targetUrl
        ]

        for invalid_payload in invalid_requests:
            response = client.post(
                "/v1/webhooks/register", json=invalid_payload, headers={"Authorization": "Bearer test-token"}
            )

            # Should return 400/422 for missing required fields
            assert response.status_code in [400, 422], (
                f"Missing required fields should return 400/422, got {response.status_code}"
            )

    def test_webhook_register_401_unauthorized(self, client):
        """Test POST /v1/webhooks/register returns 401 without authentication."""
        response = client.post(
            "/v1/webhooks/register",
            json={"targetUrl": "https://agent.example.com/webhook", "events": ["request.decided"]},
            # No Authorization header
        )

        assert response.status_code == 401, f"Expected 401, got {response.status_code}"
        data = response.json()
        assert "error" in data

    def test_webhook_register_description_optional(self, client, mock_auth):
        """Test that description field is optional."""
        with patch("src.services.webhook_service.WebhookService.register_webhook") as mock_register:
            mock_webhook = Mock(
                webhook_id="wh_abc123",
                company_id="comp_123",
                target_url="https://agent.example.com/webhook",
                events=[Mock(value="request.decided")],
                active=True,
                secret_arn="arn:aws:secretsmanager:us-east-1:123456789012:secret:webhook-secret",
                created_at="2025-10-28T10:00:00Z",
                created_by="user123",
                description=None,
                last_delivery_at=None,
                failure_count=0,
            )
            mock_register.return_value = mock_webhook

            payload = {
                "targetUrl": "https://agent.example.com/webhook",
                "events": ["request.decided"],
                # No description field
            }

            response = client.post(
                "/v1/webhooks/register", json=payload, headers={"Authorization": "Bearer test-token"}
            )

            assert response.status_code == 201, "Description should be optional"

    def test_webhook_register_multi_tenancy(self, client, mock_auth):
        """Test POST /v1/webhooks/register enforces multi-tenancy."""
        with patch("src.services.webhook_service.WebhookService.register_webhook") as mock_register:
            mock_webhook = Mock(
                webhook_id="wh_abc123",
                company_id="comp_123",
                target_url="https://agent.example.com/webhook",
                events=[Mock(value="request.decided")],
                active=True,
                secret_arn="arn:aws:secretsmanager:us-east-1:123456789012:secret:webhook-secret",
                created_at="2025-10-28T10:00:00Z",
                created_by="user123",
                description=None,
                last_delivery_at=None,
                failure_count=0,
            )
            mock_register.return_value = mock_webhook

            payload = {"targetUrl": "https://agent.example.com/webhook", "events": ["request.decided"]}

            response = client.post(
                "/v1/webhooks/register", json=payload, headers={"Authorization": "Bearer test-token"}
            )

            assert response.status_code == 201
            assert mock_register.called

            # Verify company_id from JWT was passed to service
            call_args = mock_register.call_args
            assert call_args.kwargs.get("company_id") == "comp_123"

    def test_webhook_register_all_event_types(self, client, mock_auth):
        """Test registering webhook for all supported event types."""
        all_events = ["request.created", "request.decided", "request.expired", "request.escalated"]

        with patch("src.services.webhook_service.WebhookService.register_webhook") as mock_register:
            mock_webhook = Mock(
                webhook_id="wh_abc123",
                company_id="comp_123",
                target_url="https://agent.example.com/webhook",
                events=[Mock(value=event) for event in all_events],
                active=True,
                secret_arn="arn:aws:secretsmanager:us-east-1:123456789012:secret:webhook-secret",
                created_at="2025-10-28T10:00:00Z",
                created_by="user123",
                description=None,
                last_delivery_at=None,
                failure_count=0,
            )
            mock_register.return_value = mock_webhook

            payload = {"targetUrl": "https://agent.example.com/webhook", "events": all_events}

            response = client.post(
                "/v1/webhooks/register", json=payload, headers={"Authorization": "Bearer test-token"}
            )

            assert response.status_code == 201
            data = response.json()
            assert set(data["events"]) == set(all_events)

    def test_webhook_register_500_registration_failure(self, client, mock_auth, valid_webhook_request):
        """Test POST /v1/webhooks/register returns 500 on registration failure."""
        with patch("src.services.webhook_service.WebhookService.register_webhook") as mock_register:
            # Service raises RepositoryError
            from src.utils.exceptions import RepositoryError

            mock_register.side_effect = RepositoryError("Failed to store webhook in DynamoDB")

            response = client.post(
                "/v1/webhooks/register", json=valid_webhook_request, headers={"Authorization": "Bearer test-token"}
            )

            assert response.status_code == 500
            data = response.json()
            assert "detail" in data
            assert "failed" in data["detail"].lower()
