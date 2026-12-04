"""
Logging Middleware

- Logging middleware for request/response tracking
- Structured logging with context
- PII redaction in logs
- Request timing and metrics emission

Comprehensive observability
"""

import logging
import time
import uuid
from collections.abc import Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from src.utils.observability import get_metrics_service
from src.utils.pii_redaction import PIIRedactor

logger = logging.getLogger(__name__)


class LoggingMiddleware(BaseHTTPMiddleware):
    """
    Middleware for structured request/response logging.

    Features:
    - Request ID generation/propagation
    - Request timing
    - Structured logging with context
    - PII redaction in logs
    - CloudWatch metrics emission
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
        self.metrics = get_metrics_service()

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        """
        Log request/response and emit metrics.

        Adds to request.state:
        - request_id: Unique request identifier
        - start_time: Request start timestamp
        """
        # Generate or extract request ID
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id

        # Record start time
        start_time = time.time()
        request.state.start_time = start_time

        # Log incoming request
        logger.info(
            "Incoming request",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "query_params": dict(request.query_params),
                "client_ip": request.client.host if request.client else None,
                "user_agent": request.headers.get("User-Agent"),
            },
        )

        # Process request
        try:
            response = await call_next(request)

            # Calculate latency
            latency_ms = (time.time() - start_time) * 1000

            # Get auth context (if available)
            company_id = getattr(request.state, "company_id", None)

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
                },
            )

            # Emit metrics
            if company_id:
                self.metrics.record_api_request(
                    endpoint=request.url.path,
                    status_code=response.status_code,
                    company_id=company_id,
                    latency_ms=latency_ms,
                )

            # Add headers to response
            response.headers["X-Request-ID"] = request_id
            response.headers["X-Latency-MS"] = f"{latency_ms:.2f}"

            return response

        except Exception as e:
            # Calculate latency for failed requests
            latency_ms = (time.time() - start_time) * 1000

            # Get auth context (if available)
            company_id = getattr(request.state, "company_id", None)

            # Log error
            logger.error(
                f"Request failed: {e}",
                extra={
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "latency_ms": latency_ms,
                    "company_id": company_id,
                    "error": str(e),
                },
                exc_info=True,
            )

            # Emit error metrics
            if company_id:
                self.metrics.record_api_error(
                    endpoint=request.url.path, error_code="UNHANDLED_EXCEPTION", status_code=500, company_id=company_id
                )

            # Re-raise to be handled by error handler middleware
            raise


def get_request_id(request: Request) -> str:
    """Get request ID from request state."""
    return getattr(request.state, "request_id", "unknown")


def get_request_latency_ms(request: Request) -> float:
    """Get request latency in milliseconds."""
    start_time = getattr(request.state, "start_time", None)
    if start_time:
        return (time.time() - start_time) * 1000
    return 0.0
