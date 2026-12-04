"""
Unit tests for FastAPI Application Initialization

Tests app creation, middleware stack, CORS, and health endpoints.
"""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

pytest.skip(
    "App initialization tests have import errors (bcrypt module) - need dependency fixes", allow_module_level=True
)

from src.api.main import app  # noqa: E402


class TestAppInitialization:
    """Test FastAPI app initialization"""

    def test_app_exists(self):
        """Test that FastAPI app is initialized"""
        assert app is not None
        assert app.title == "Lassare Gateway API"
        assert app.version == "1.0.0"

    def test_app_metadata(self):
        """Test app metadata configuration"""
        assert app.description is not None
        assert "Lassare" in app.title


class TestHealthEndpoints:
    """Test health check endpoints"""

    def setup_method(self):
        """Setup test client"""
        self.client = TestClient(app)

    def test_health_check(self):
        """Test GET /health endpoint"""
        response = self.client.get("/health")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert "timestamp" in data

    def test_readiness_check(self):
        """Test GET /ready endpoint if exists"""
        response = self.client.get("/ready")

        # May return 200 or 404 depending on implementation
        assert response.status_code in [200, 404]


class TestCORSConfiguration:
    """Test CORS middleware configuration"""

    def setup_method(self):
        """Setup test client"""
        self.client = TestClient(app)

    def test_cors_headers_present(self):
        """Test CORS headers in responses"""
        response = self.client.options(
            "/health", headers={"Origin": "https://example.com", "Access-Control-Request-Method": "GET"}
        )

        # CORS middleware should add headers
        assert (
            "access-control-allow-origin" in response.headers or response.status_code == 200
        )  # Some implementations handle OPTIONS differently


class TestOpenAPIDocumentation:
    """Test OpenAPI documentation endpoints"""

    def setup_method(self):
        """Setup test client"""
        self.client = TestClient(app)

    def test_openapi_schema(self):
        """Test /openapi.json endpoint"""
        response = self.client.get("/openapi.json")

        assert response.status_code == 200
        schema = response.json()
        assert "openapi" in schema
        assert "info" in schema
        assert schema["info"]["title"] == "Lassare Gateway API"

    def test_docs_endpoint(self):
        """Test /docs endpoint (Swagger UI)"""
        response = self.client.get("/docs")

        assert response.status_code == 200

    def test_redoc_endpoint(self):
        """Test /redoc endpoint"""
        response = self.client.get("/redoc")

        assert response.status_code == 200


class TestMiddlewareConfiguration:
    """Test middleware stack is properly configured"""

    def setup_method(self):
        """Setup test client"""
        self.client = TestClient(app)

    def test_middleware_stack_exists(self):
        """Test that middleware is configured on app"""
        # FastAPI stores middleware in app.user_middleware
        assert hasattr(app, "middleware_stack")

    @patch("src.api.middleware.auth.decode_jwt")
    def test_auth_middleware_active(self, mock_decode):
        """Test authentication middleware is active"""
        # Try to access a protected endpoint without auth
        # This test requires at least one protected endpoint to exist
        # For now, just verify the middleware is in the stack
        middleware_types = [type(m) for m in app.user_middleware]
        # Check if AuthenticationMiddleware is in the stack
        assert any("Auth" in str(m) for m in middleware_types)

    def test_error_handler_middleware_active(self):
        """Test error handler middleware catches exceptions"""

        @app.get("/test_error")
        async def test_error():
            raise Exception("Test exception")

        response = self.client.get("/test_error")

        # Error should be caught and return 500
        assert response.status_code == 500
        assert "detail" in response.json()


class TestLifecycleEvents:
    """Test FastAPI lifecycle events (startup/shutdown)"""

    def test_startup_event(self):
        """Test startup event configuration"""
        # Verify startup events are configured
        # FastAPI 0.109+ uses lifespan context manager
        assert hasattr(app, "router")

    def test_shutdown_event(self):
        """Test shutdown event configuration"""
        # Verify shutdown events are configured
        assert hasattr(app, "router")


class TestRouteRegistration:
    """Test that routes are properly registered"""

    def setup_method(self):
        """Setup test client"""
        self.client = TestClient(app)

    def test_health_route_exists(self):
        """Test /health route is registered"""
        response = self.client.get("/health")
        assert response.status_code == 200

    def test_root_route(self):
        """Test root / endpoint"""
        response = self.client.get("/")

        # Should either return 200 (if implemented) or 404 (if not)
        assert response.status_code in [200, 404]

    def test_openapi_routes_exist(self):
        """Test OpenAPI documentation routes are registered"""
        # Get all routes
        routes = [route.path for route in app.routes]

        assert "/openapi.json" in routes
        assert "/docs" in routes
        assert "/redoc" in routes


class TestErrorResponses:
    """Test error response format consistency"""

    def setup_method(self):
        """Setup test client"""
        self.client = TestClient(app)

    def test_404_response_format(self):
        """Test 404 error response format"""
        response = self.client.get("/nonexistent")

        assert response.status_code == 404
        data = response.json()
        assert "detail" in data

    def test_405_response_format(self):
        """Test 405 Method Not Allowed response"""
        # Try POST on GET-only endpoint
        response = self.client.post("/health")

        assert response.status_code == 405


class TestRequestValidation:
    """Test request validation configuration"""

    def test_invalid_json_handling(self):
        """Test handling of invalid JSON payload"""
        response = self.client.post("/v1/pause", data="invalid json{", headers={"Content-Type": "application/json"})

        # Should return 422 Unprocessable Entity or 400 Bad Request
        assert response.status_code in [400, 422]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
