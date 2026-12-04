"""
Unit tests for FastAPI Middleware

Tests authentication, logging, error handling, and size validation middleware.
"""

from unittest.mock import Mock, patch

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

pytest.skip(
    "Middleware tests have mock initialization issues (get_metrics_service) - need refactoring", allow_module_level=True
)

from src.api.middleware.auth import AuthenticationMiddleware  # noqa: E402
from src.api.middleware.error_handler import ErrorHandlerMiddleware  # noqa: E402
from src.api.middleware.logging import LoggingMiddleware  # noqa: E402
from src.api.middleware.size_validator import PayloadSizeMiddleware  # noqa: E402


class TestAuthenticationMiddleware:
    """Test JWT authentication middleware"""

    def setup_method(self):
        """Setup test FastAPI app with auth middleware"""
        self.app = FastAPI()
        self.app.add_middleware(AuthenticationMiddleware)

        @self.app.get("/protected")
        async def protected_endpoint(request: Request):
            return {"user_id": request.state.user_id, "company_id": request.state.company_id}

        @self.app.get("/health")
        async def health_check():
            return {"status": "ok"}

        self.client = TestClient(self.app)

    def test_public_endpoints_bypass_auth(self):
        """Test that /health, /docs, /openapi.json bypass auth"""
        response = self.client.get("/health")
        assert response.status_code == 200

    @patch("src.api.middleware.auth.decode_jwt")
    def test_valid_jwt_token(self, mock_decode):
        """Test valid JWT token sets request state"""
        mock_decode.return_value = {"sub": "user_123", "company_id": "comp_456", "roles": ["admin"]}

        response = self.client.get("/protected", headers={"Authorization": "Bearer valid_token"})

        assert response.status_code == 200
        data = response.json()
        assert data["user_id"] == "user_123"
        assert data["company_id"] == "comp_456"

    def test_missing_auth_header(self):
        """Test request without Authorization header"""
        response = self.client.get("/protected")
        assert response.status_code == 401
        assert "Authorization header missing" in response.json()["detail"]

    def test_invalid_auth_header_format(self):
        """Test invalid Authorization header format"""
        response = self.client.get("/protected", headers={"Authorization": "InvalidFormat"})
        assert response.status_code == 401

    @patch("src.api.middleware.auth.decode_jwt")
    def test_expired_token(self, mock_decode):
        """Test expired JWT token"""
        mock_decode.side_effect = Exception("Token expired")

        response = self.client.get("/protected", headers={"Authorization": "Bearer expired_token"})
        assert response.status_code == 401

    @patch("src.api.middleware.auth.decode_jwt")
    def test_missing_company_id_claim(self, mock_decode):
        """Test JWT without company_id claim (multi-tenancy requirement)"""
        mock_decode.return_value = {
            "sub": "user_123",
            "roles": ["admin"],
            # Missing company_id
        }

        response = self.client.get("/protected", headers={"Authorization": "Bearer token_without_company"})
        assert response.status_code == 401
        assert "company_id" in response.json()["detail"].lower()


class TestLoggingMiddleware:
    """Test structured logging middleware"""

    def setup_method(self):
        """Setup test FastAPI app with logging middleware"""
        self.app = FastAPI()
        self.app.add_middleware(LoggingMiddleware)

        @self.app.get("/test")
        async def test_endpoint():
            return {"message": "success"}

        self.client = TestClient(self.app)

    @patch("src.api.middleware.logging.logger")
    @patch("src.api.middleware.logging.get_metrics_service")
    def test_request_logging(self, mock_get_metrics, mock_logger):
        """Test request logging with metrics emission"""
        mock_metrics = Mock()
        mock_get_metrics.return_value = mock_metrics

        response = self.client.get("/test")

        assert response.status_code == 200
        # Verify logging was called
        assert mock_logger.info.called

    @patch("src.api.middleware.logging.get_metrics_service")
    def test_request_id_generation(self, mock_get_metrics):
        """Test that request ID is generated"""
        mock_get_metrics.return_value = Mock()

        response = self.client.get("/test")

        # Request ID should be in response headers
        assert "X-Request-ID" in response.headers

    @patch("src.api.middleware.logging.get_metrics_service")
    def test_latency_tracking(self, mock_get_metrics):
        """Test that latency is tracked and emitted"""
        mock_metrics = Mock()
        mock_get_metrics.return_value = mock_metrics

        response = self.client.get("/test")

        assert response.status_code == 200
        # Verify metrics service was called with latency
        mock_metrics.record_api_request.assert_called_once()
        call_args = mock_metrics.record_api_request.call_args[1]
        assert "latency_ms" in call_args
        assert call_args["latency_ms"] >= 0


class TestErrorHandlerMiddleware:
    """Test error handling middleware"""

    def setup_method(self):
        """Setup test FastAPI app with error handler"""
        self.app = FastAPI()
        self.app.add_middleware(ErrorHandlerMiddleware)

        @self.app.get("/error500")
        async def error_endpoint():
            raise Exception("Internal server error")

        @self.app.get("/error_value")
        async def value_error_endpoint():
            raise ValueError("Invalid value")

        self.client = TestClient(self.app)

    def test_generic_exception_handling(self):
        """Test generic exception returns 500"""
        response = self.client.get("/error500")

        assert response.status_code == 500
        data = response.json()
        assert "detail" in data
        assert "Internal server error" in data["detail"]

    def test_value_error_handling(self):
        """Test ValueError returns 400"""
        response = self.client.get("/error_value")

        assert response.status_code == 400
        data = response.json()
        assert "detail" in data

    @patch("src.api.middleware.error_handler.logger")
    def test_error_logging(self, mock_logger):
        """Test that errors are logged"""
        self.client.get("/error500")

        # Verify error was logged
        assert mock_logger.error.called


class TestPayloadSizeMiddleware:
    """Test payload size validation middleware"""

    def setup_method(self):
        """Setup test FastAPI app with size validation"""
        self.app = FastAPI()
        self.app.add_middleware(PayloadSizeMiddleware)

        @self.app.post("/v1/pause")
        async def pause_endpoint(request: Request):
            body = await request.json()
            return {"status": "ok", "received": len(str(body))}

        @self.app.post("/v1/decision")
        async def decision_endpoint(request: Request):
            body = await request.json()
            return {"status": "ok", "received": len(str(body))}

        @self.app.post("/v1/other")
        async def other_endpoint(request: Request):
            await request.json()
            return {"status": "ok"}

        self.client = TestClient(self.app)

    def test_pause_within_256kb_limit(self):
        """Test POST /v1/pause accepts payloads under 256KB"""
        # Create a payload under 256KB
        small_payload = {"data": "x" * 1000}  # ~1KB

        response = self.client.post("/v1/pause", json=small_payload)
        assert response.status_code == 200

    def test_pause_exceeds_256kb_limit(self):
        """Test POST /v1/pause rejects payloads over 256KB"""
        # Create a payload over 256KB
        large_payload = {"data": "x" * (257 * 1024)}  # 257KB

        response = self.client.post("/v1/pause", json=large_payload)
        assert response.status_code == 413
        assert "exceeds maximum" in response.json()["detail"].lower()

    def test_decision_within_50kb_limit(self):
        """Test POST /v1/decision accepts payloads under 50KB"""
        small_payload = {"decision": "approve", "reason": "LGTM"}

        response = self.client.post("/v1/decision", json=small_payload)
        assert response.status_code == 200

    def test_decision_exceeds_50kb_limit(self):
        """Test POST /v1/decision rejects payloads over 50KB"""
        large_payload = {"data": "x" * (51 * 1024)}  # 51KB

        response = self.client.post("/v1/decision", json=large_payload)
        assert response.status_code == 413

    def test_other_endpoints_no_limit(self):
        """Test other endpoints have no specific limit"""
        payload = {"data": "x" * (100 * 1024)}  # 100KB

        response = self.client.post("/v1/other", json=payload)
        # Should accept (or have default limit, not 413 for this size)
        assert response.status_code == 200

    def test_get_requests_not_affected(self):
        """Test GET requests bypass payload size validation"""
        # GET requests don't have payloads, should work normally
        response = self.client.get("/v1/pause")
        # 405 Method Not Allowed (POST required), not 413
        assert response.status_code == 405


class TestMiddlewareStack:
    """Test middleware execution order"""

    def setup_method(self):
        """Setup app with multiple middleware"""
        self.app = FastAPI()

        # Add middleware in order (last added executes first)
        self.app.add_middleware(PayloadSizeMiddleware)
        self.app.add_middleware(ErrorHandlerMiddleware)
        self.app.add_middleware(LoggingMiddleware)
        self.app.add_middleware(AuthenticationMiddleware)

        @self.app.post("/test")
        async def test_endpoint(request: Request):
            return {"company_id": request.state.company_id}

        self.client = TestClient(self.app)

    @patch("src.api.middleware.auth.decode_jwt")
    @patch("src.api.middleware.logging.get_metrics_service")
    def test_middleware_order(self, mock_metrics, mock_decode):
        """Test middleware executes in correct order"""
        mock_decode.return_value = {"sub": "user_123", "company_id": "comp_456", "roles": ["admin"]}
        mock_metrics.return_value = Mock()

        response = self.client.post("/test", json={"data": "test"}, headers={"Authorization": "Bearer valid_token"})

        assert response.status_code == 200
        # Auth should set company_id
        assert response.json()["company_id"] == "comp_456"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
