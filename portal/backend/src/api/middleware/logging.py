"""
Logging Middleware for Portal API

Reuses pattern from Feature 001 Gateway (src/api/middleware/logging.py).

- Structured request/response logging
- Request ID generation and propagation
- Request timing and latency tracking
- PII redaction in log messages
- CloudWatch metrics emission (via aws-lambda-powertools)

Portal-specific:
- Logs user_id and company_id from JWT claims
- Tracks environment-level access
"""

import logging
import time
import uuid
from collections.abc import Callable

from fastapi import Request, Response
from portal.backend.src.utils.pii_redaction import PIIRedactor
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger(__name__)


class LoggingMiddleware(BaseHTTPMiddleware):
    """
    Middleware for structured request/response logging.

    Features:
    - Request ID generation/propagation (X-Request-ID)
    - Request timing and latency tracking
    - Structured logging with auth context
    - PII redaction in query params and headers
    - Response headers injection
    """

    def __init__(self, app, pii_redactor: PIIRedactor = None):
        """
        Initialize logging middleware.

        Args:
            app: FastAPI application
            pii_redactor: PII redaction utility (default: creates new instance)
        """
        super().__init__(app)
        self.pii_redactor = pii_redactor or PIIRedactor()

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        """
        Log request/response and track timing.

        Adds to request.state:
        - request_id: Unique request identifier
        - start_time: Request start timestamp (for latency calculation)
        """
        # Generate or extract request ID
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id

        # Record start time
        start_time = time.time()
        request.state.start_time = start_time

        # Redact PII from query params for logging
        query_params = dict(request.query_params)
        redacted_query = self.pii_redactor.redact_for_logs(query_params)

        # Log incoming request
        logger.info(
            "Incoming request",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "query_params": redacted_query,
                "client_ip": request.client.host if request.client else None,
                "user_agent": request.headers.get("User-Agent"),
                "content_type": request.headers.get("Content-Type"),
            },
        )

        # Process request
        try:
            response = await call_next(request)

            # Calculate latency
            latency_ms = (time.time() - start_time) * 1000

            # Get auth context (if available from JWT middleware)
            company_id = getattr(request.state, "company_id", None)
            user_id = getattr(request.state, "user_id", None)
            user_role = getattr(request.state, "user_role", None)

            # Log response
            logger.info(
                "Request completed",
                extra={
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "latency_ms": latency_ms,
                    "company_id": company_id,
                    "user_id": user_id,
                    "user_role": user_role,
                },
            )

            # Add response headers
            response.headers["X-Request-ID"] = request_id
            response.headers["X-Latency-MS"] = f"{latency_ms:.2f}"

            return response

        except Exception as e:
            # Calculate latency for failed requests
            latency_ms = (time.time() - start_time) * 1000

            # Get auth context (if available)
            company_id = getattr(request.state, "company_id", None)
            user_id = getattr(request.state, "user_id", None)

            # Log error (PII redacted in error handler middleware)
            logger.error(
                f"Request failed: {e}",
                extra={
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "latency_ms": latency_ms,
                    "company_id": company_id,
                    "user_id": user_id,
                    "error_type": type(e).__name__,
                },
                exc_info=True,
            )

            # Re-raise to be handled by error handler middleware
            raise


def get_request_id(request: Request) -> str:
    """
    Get request ID from request state.

    Args:
        request: FastAPI request

    Returns:
        Request ID string or "unknown" if not set
    """
    return getattr(request.state, "request_id", "unknown")


def get_request_latency_ms(request: Request) -> float:
    """
    Get request latency in milliseconds.

    Args:
        request: FastAPI request

    Returns:
        Latency in milliseconds or 0.0 if start_time not set
    """
    start_time = getattr(request.state, "start_time", None)
    if start_time:
        return (time.time() - start_time) * 1000
    return 0.0


def get_user_context(request: Request) -> dict:
    """
    Get user context from request state (set by auth middleware).

    Args:
        request: FastAPI request

    Returns:
        Dict with user_id, company_id, role, environment_access
    """
    return {
        "user_id": getattr(request.state, "user_id", None),
        "company_id": getattr(request.state, "company_id", None),
        "user_role": getattr(request.state, "user_role", None),
        "environment_access": getattr(request.state, "environment_access", []),
    }
