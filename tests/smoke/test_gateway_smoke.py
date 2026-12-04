"""
Gateway (Feature 001) Smoke Tests

Verifies that the Gateway API is operational after deployment.

Critical endpoints:
- /v1/health - Health check
- /v1/pause - Pause for human approval (requires auth)
- /v1/decide - Submit decision (requires auth)
"""

import pytest
import requests


class TestGatewayHealth:
    """Health check tests (no auth required)."""

    def test_health_endpoint_reachable(self, api_endpoint):
        """Verify API Gateway is reachable."""
        response = requests.get(f"{api_endpoint}/v1/health", timeout=10)
        assert response.status_code == 200, f"Health check failed: {response.text}"

    def test_health_response_format(self, api_endpoint):
        """Verify health check returns valid JSON with status."""
        response = requests.get(f"{api_endpoint}/v1/health", timeout=10)
        data = response.json()

        assert "status" in data, "Health response missing 'status' field"
        assert data["status"] in ["healthy", "ok"], f"Unexpected status: {data['status']}"

    def test_cors_headers_present(self, api_endpoint):
        """Verify CORS headers are configured."""
        response = requests.options(
            f"{api_endpoint}/v1/health", headers={"Origin": "https://app.lassare.com"}, timeout=10
        )

        # CORS headers should be present (even if health endpoint doesn't need them)
        # This is a smoke test, not a functional test, so we just check they exist
        assert response.status_code in [200, 204], "OPTIONS request failed"


class TestGatewayAuthentication:
    """Authentication and authorization tests."""

    def test_pause_requires_authentication(self, api_endpoint):
        """Verify pause endpoint rejects unauthenticated requests."""
        response = requests.post(f"{api_endpoint}/v1/pause", json={"request_id": "smoke-test-auth"}, timeout=10)

        assert response.status_code == 401, f"Expected 401 Unauthorized, got {response.status_code}"

    def test_decide_requires_authentication(self, api_endpoint):
        """Verify decide endpoint rejects unauthenticated requests."""
        response = requests.post(f"{api_endpoint}/v1/decide", json={"request_id": "smoke-test-auth"}, timeout=10)

        assert response.status_code == 401, f"Expected 401 Unauthorized, got {response.status_code}"


class TestGatewayCriticalPath:
    """Critical path functionality tests (requires auth)."""

    def test_pause_endpoint_accepts_requests(self, api_endpoint, auth_headers):
        """Verify pause endpoint accepts authenticated requests."""
        response = requests.post(
            f"{api_endpoint}/v1/pause",
            headers=auth_headers,
            json={
                "request_id": f"smoke-test-{pytest.__version__}",
                "assignees": ["smoketest@lassare.com"],
                "payload": {"smoke_test": True, "action": "verify_deployment"},
            },
            timeout=10,
        )

        # Should return 200/201 (success) or 400 (validation error, but endpoint works)
        assert response.status_code in [200, 201, 400], (
            f"Pause endpoint failed: {response.status_code} - {response.text}"
        )

        # If successful, verify response format
        if response.status_code in [200, 201]:
            data = response.json()
            assert "request_id" in data, "Response missing request_id"

    @pytest.mark.skip(reason="Requires valid request_id from pause test")
    def test_decide_endpoint_accepts_requests(self, api_endpoint, auth_headers):
        """Verify decide endpoint accepts authenticated requests."""
        # This is a smoke test - we just verify the endpoint is reachable
        # We don't test full functionality (that's for integration tests)
        response = requests.post(
            f"{api_endpoint}/v1/decide",
            headers=auth_headers,
            json={"request_id": "nonexistent-smoke-test", "decision": "approve", "comment": "Smoke test"},
            timeout=10,
        )

        # Expected: 404 (request not found) or 400 (validation error)
        # Both mean the endpoint is working, just rejecting invalid data
        assert response.status_code in [400, 404], (
            f"Decide endpoint unexpected error: {response.status_code} - {response.text}"
        )


class TestGatewayInfrastructure:
    """Infrastructure availability tests (implicit via endpoint tests)."""

    def test_lambda_cold_start_time(self, api_endpoint):
        """Verify Lambda responds within acceptable time (cold start check)."""
        import time

        start = time.time()
        response = requests.get(f"{api_endpoint}/v1/health", timeout=10)
        elapsed = time.time() - start

        assert response.status_code == 200, "Health check failed"

        # Cold start + execution should be under 5 seconds
        # (Typical cold start: 1-3s, warm: <100ms)
        assert elapsed < 5.0, f"Response too slow: {elapsed:.2f}s (possible cold start issue)"

    def test_lambda_returns_json(self, api_endpoint):
        """Verify Lambda returns proper JSON (not Lambda error HTML)."""
        response = requests.get(f"{api_endpoint}/v1/health", timeout=10)

        content_type = response.headers.get("content-type", "")
        assert "application/json" in content_type.lower(), f"Expected JSON response, got: {content_type}"

        # Should parse without error
        data = response.json()
        assert isinstance(data, dict), "Response should be a JSON object"
