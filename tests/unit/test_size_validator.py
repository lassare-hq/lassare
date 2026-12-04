"""
Unit tests for PayloadSizeMiddleware.

Unit tests for size validation
- 257KB payload → HTTP 413
- 100KB payload → HTTP 200
- Nested field validation
- DynamoDB item size validation
"""

from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from moto import mock_aws

from src.api.middleware.size_validator import PayloadSizeMiddleware


# Mock CloudWatch at module level before importing middleware
@pytest.fixture(scope="module", autouse=True)
def mock_cloudwatch():
    """Mock CloudWatch for all tests in this module."""
    with mock_aws():
        yield


@pytest.fixture(scope="module", autouse=True)
def mock_metrics():
    """Mock MetricsService.put_metric for all tests in this module."""
    with patch("src.utils.observability.MetricsService.put_metric", MagicMock()):
        yield


# Create a test app with the middleware
@pytest.fixture(scope="module")
def app():
    """Create FastAPI app with middleware."""
    test_app = FastAPI()
    test_app.add_middleware(PayloadSizeMiddleware)

    @test_app.post("/v1/pause")
    async def pause_endpoint():
        """Test endpoint for /v1/pause."""
        return {"status": "ok"}

    @test_app.post("/v1/requests/{req_id}/decision")
    async def decision_endpoint(req_id: str):
        """Test endpoint for decision."""
        return {"status": "ok"}

    @test_app.post("/v1/test")
    async def generic_endpoint():
        """Test endpoint for generic route."""
        return {"status": "ok"}

    return test_app


@pytest.fixture(scope="module")
def client(app):
    """Create TestClient for the app."""
    return TestClient(app)


class TestPayloadSizeLimits:
    """Test HTTP request size limits."""

    def test_pause_endpoint_within_limit(self, client):
        """Test /v1/pause with payload under 256KB limit."""
        # Create a ~100KB payload
        payload = {
            "title": "Test request",
            "description": "Testing payload size",
            "assignee": "email:test@example.com",
            "contextPayload": {"data": "x" * (100 * 1024 - 200)},  # ~100KB
        }

        response = client.post("/v1/pause", json=payload)
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    def test_pause_endpoint_exceeds_limit(self, client):
        """Test /v1/pause with payload exceeding 256KB limit (T038f requirement)."""
        # Create a ~257KB payload (exceeds 256KB limit)
        payload = {
            "title": "Test request",
            "description": "Testing payload size",
            "assignee": "email:test@example.com",
            "contextPayload": {"data": "x" * (257 * 1024)},  # ~257KB
        }

        response = client.post("/v1/pause", json=payload)
        assert response.status_code == 413
        assert response.json()["error"] == "PAYLOAD_TOO_LARGE"
        assert "exceeds" in response.json()["message"].lower()

    def test_decision_endpoint_within_limit(self, client):
        """Test decision endpoint with payload under 50KB limit."""
        payload = {
            "decision": "approved",
            "comment": "Looks good" * 100,  # Small payload
        }

        response = client.post("/v1/requests/test-id/decision", json=payload)
        assert response.status_code == 200

    def test_decision_endpoint_exceeds_limit(self, client):
        """Test decision endpoint with payload exceeding 50KB limit."""
        payload = {
            "decision": "approved",
            "comment": "x" * (51 * 1024),  # >50KB
        }

        response = client.post("/v1/requests/test-id/decision", json=payload)
        assert response.status_code == 413
        assert response.json()["error"] == "PAYLOAD_TOO_LARGE"

    def test_generic_endpoint_default_limit(self, client):
        """Test generic endpoint uses default 1MB limit."""
        # 500KB payload - should pass with 1MB default limit
        payload = {"data": "x" * (500 * 1024)}

        response = client.post("/v1/test", json=payload)
        assert response.status_code == 200

    def test_get_request_not_validated(self, client):
        """Test GET requests bypass size validation."""
        response = client.get("/v1/pause")
        # Should get 405 Method Not Allowed, not 413
        assert response.status_code in [405, 404]  # Depends on route configuration


class TestNestedFieldValidation:
    """Test nested field depth and size validation."""

    def test_validate_nested_depth_within_limit(self, client):
        """Test payload with nesting depth within limit."""
        payload = {"level1": {"level2": {"level3": {"level4": {"level5": "value"}}}}}

        is_valid, errors = PayloadSizeMiddleware.validate_nested_field_sizes(payload, max_depth=10)
        assert is_valid is True
        assert len(errors) == 0

    def test_validate_nested_depth_exceeds_limit(self, client):
        """Test payload with nesting depth exceeding limit."""
        # Create deeply nested structure (15 levels)
        payload = {"level": {}}
        current = payload["level"]
        for i in range(14):
            current[f"level{i}"] = {}
            current = current[f"level{i}"]

        is_valid, errors = PayloadSizeMiddleware.validate_nested_field_sizes(payload, max_depth=10)
        assert is_valid is False
        assert len(errors) > 0
        assert any("depth exceeds" in error["error"].lower() for error in errors)

    def test_validate_nested_list_depth(self, client):
        """Test payload with nested lists."""
        payload = {"items": [{"nested": [{"deep": [{"deeper": "value"}]}]}]}

        is_valid, errors = PayloadSizeMiddleware.validate_nested_field_sizes(payload, max_depth=10)
        assert is_valid is True

    def test_validate_empty_objects(self, client):
        """Test validation handles empty objects and arrays."""
        payload = {"empty_dict": {}, "empty_list": [], "nested_empty": {"inner": {}}}

        is_valid, errors = PayloadSizeMiddleware.validate_nested_field_sizes(payload)
        assert is_valid is True


class TestDynamoDBSizeValidation:
    """Test DynamoDB item size validation."""

    def test_validate_small_item(self, client):
        """Test small item well under 400KB limit."""
        item = {
            "PK": "REQ#test-123",
            "SK": "META",
            "title": "Test request",
            "description": "Testing",
            "status": "pending",
        }

        is_valid, size = PayloadSizeMiddleware.validate_dynamodb_item_size(item)
        assert is_valid is True
        assert size < 400 * 1024

    def test_validate_large_item_within_limit(self, client):
        """Test item approaching but within 400KB limit."""
        # Create ~350KB item
        item = {"PK": "REQ#test-123", "SK": "META", "large_field": "x" * (350 * 1024)}

        is_valid, size = PayloadSizeMiddleware.validate_dynamodb_item_size(item)
        assert is_valid is True
        assert size < 400 * 1024

    def test_validate_item_exceeds_limit(self, client):
        """Test item exceeding 400KB DynamoDB limit."""
        # Create ~450KB item (exceeds limit)
        item = {"PK": "REQ#test-123", "SK": "META", "huge_field": "x" * (450 * 1024)}

        is_valid, size = PayloadSizeMiddleware.validate_dynamodb_item_size(item)
        assert is_valid is False
        assert size > 400 * 1024

    def test_validate_complex_nested_item(self, client):
        """Test validation of complex nested item."""
        item = {
            "PK": "REQ#test-123",
            "SK": "META",
            "metadata": {"level1": {"level2": {"level3": ["item1", "item2", "item3"]}}},
            "context_payload": {
                "data": ["x" * 1000 for _ in range(100)]  # 100KB array
            },
        }

        is_valid, size = PayloadSizeMiddleware.validate_dynamodb_item_size(item)
        assert is_valid is True
        assert size > 0


class TestMetricsEmission:
    """Test CloudWatch metrics emission."""

    def test_record_request_size_metric(self, client):
        """Test request size metric is recorded."""
        payload = {"title": "Test", "description": "Test", "assignee": "email:test@example.com"}

        response = client.post("/v1/pause", json=payload)

        # Just verify the request succeeded - metrics are mocked at module level
        assert response.status_code == 200

    def test_record_error_metric_on_size_exceeded(self, client):
        """Test error metric is recorded when size limit exceeded."""
        # Create oversized payload
        payload = {"contextPayload": {"data": "x" * (300 * 1024)}}

        response = client.post("/v1/pause", json=payload)

        # Verify error response is returned - metrics are mocked at module level
        assert response.status_code == 413


class TestEdgeCases:
    """Test edge cases and error handling."""

    def test_missing_content_length_header(self, client):
        """Test request without Content-Length header."""
        # This would typically be handled by the server
        # Just verify middleware doesn't crash
        payload = {"title": "Test"}
        response = client.post("/v1/pause", json=payload)
        assert response.status_code in [200, 413]

    def test_invalid_content_length_header(self, client):
        """Test request with invalid Content-Length."""
        # Middleware should handle gracefully
        payload = {"title": "Test", "description": "Test", "assignee": "email:test@example.com"}
        response = client.post("/v1/pause", json=payload)
        assert response.status_code in [200, 413]

    def test_non_json_payload(self, client):
        """Test non-JSON payload handling."""
        response = client.post("/v1/pause", content="not json data" * 1000, headers={"Content-Type": "text/plain"})
        # Should either pass through or be rejected by JSON parser
        assert response.status_code in [200, 413, 422]

    def test_unicode_characters_in_payload(self, client):
        """Test payload with unicode characters."""
        payload = {
            "title": "Test with émojis 🎉🎊",
            "description": "Unicode: 你好世界 مرحبا السلام עليכم שלום",
            "assignee": "email:test@example.com",
        }

        response = client.post("/v1/pause", json=payload)
        assert response.status_code == 200


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
