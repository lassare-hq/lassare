"""
Error Handler Middleware

- Error handling middleware with standardized error responses
- Catches and formats exceptions consistently
- Emits error metrics

Comprehensive error tracking
"""

import logging
from collections.abc import Callable

from fastapi import HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from src.utils.exceptions import (
    AuthenticationError,
    ConflictError,
    ForbiddenError,
    LassareError,
    NotFoundError,
    ValidationError,
)
from src.utils.observability import get_metrics_service

logger = logging.getLogger(__name__)


class ErrorHandlerMiddleware(BaseHTTPMiddleware):
    """
    Middleware for consistent error handling and formatting.

    Catches all exceptions and formats them as JSON responses.
    Emits error metrics to CloudWatch.
    """

    def __init__(self, app):
        """Initialize error handler middleware."""
        super().__init__(app)
        self.metrics = get_metrics_service()

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        """
        Handle request and catch/format exceptions.

        Returns:
            Response with standardized error format if exception occurs
        """
        try:
            response = await call_next(request)
            return response

        except NotFoundError as e:
            return self._handle_not_found_error(request, e)

        except ForbiddenError as e:
            return self._handle_forbidden_error(request, e)

        except ConflictError as e:
            return self._handle_conflict_error(request, e)

        except ValidationError as e:
            return self._handle_validation_error(request, e)

        except AuthenticationError as e:
            return self._handle_authentication_error(request, e)

        except LassareError as e:
            return self._handle_lassare_error(request, e)

        except HTTPException as e:
            return self._handle_http_exception(request, e)

        except Exception as e:
            return self._handle_unexpected_error(request, e)

    def _handle_not_found_error(self, request: Request, error: NotFoundError) -> JSONResponse:
        """Handle 404 Not Found errors."""
        logger.warning("Not found error", extra={"path": request.url.path, "error": str(error)})

        self._emit_error_metric(request, "NOT_FOUND", 404)

        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND, content={"error": "NOT_FOUND", "message": str(error)}
        )

    def _handle_forbidden_error(self, request: Request, error: ForbiddenError) -> JSONResponse:
        """Handle 403 Forbidden errors (cross-tenant access)."""
        logger.warning(
            "Forbidden error",
            extra={
                "path": request.url.path,
                "company_id": getattr(request.state, "company_id", None),
                "error": str(error),
            },
        )

        self._emit_error_metric(request, "FORBIDDEN", 403)

        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN, content={"error": "FORBIDDEN", "message": str(error)}
        )

    def _handle_conflict_error(self, request: Request, error: ConflictError) -> JSONResponse:
        """Handle 409 Conflict errors (first-response-wins)."""
        logger.info("Conflict error (first-response-wins)", extra={"path": request.url.path, "error": str(error)})

        self._emit_error_metric(request, "CONFLICT", 409)

        content = {"error": "REQUEST_ALREADY_DECIDED", "message": str(error)}

        # Add metadata if available
        if hasattr(error, "metadata") and error.metadata:
            if "decided_by" in error.metadata:
                content["decidedBy"] = error.metadata["decided_by"]
            if "decided_at" in error.metadata:
                content["decidedAt"] = error.metadata["decided_at"]

        return JSONResponse(status_code=status.HTTP_409_CONFLICT, content=content)

    def _handle_validation_error(self, request: Request, error: ValidationError) -> JSONResponse:
        """Handle validation errors."""
        logger.warning("Validation error", extra={"path": request.url.path, "error": str(error)})

        self._emit_error_metric(request, "VALIDATION_ERROR", 400)

        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST, content={"error": "VALIDATION_ERROR", "message": str(error)}
        )

    def _handle_authentication_error(self, request: Request, error: AuthenticationError) -> JSONResponse:
        """Handle authentication errors."""
        logger.warning("Authentication error", extra={"path": request.url.path, "error": str(error)})

        self._emit_error_metric(request, "AUTHENTICATION_ERROR", 401)

        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED, content={"error": "UNAUTHORIZED", "message": str(error)}
        )

    def _handle_lassare_error(self, request: Request, error: LassareError) -> JSONResponse:
        """Handle all custom Lassare errors."""
        status_code = getattr(error, "status_code", 500)
        error_code = getattr(error, "error_code", "INTERNAL_ERROR")

        logger.error(
            f"Lassare error: {error}",
            extra={"path": request.url.path, "error_code": error_code, "status_code": status_code},
        )

        self._emit_error_metric(request, error_code, status_code)

        return JSONResponse(status_code=status_code, content={"error": error_code, "message": str(error)})

    def _handle_http_exception(self, request: Request, error: HTTPException) -> JSONResponse:
        """Handle FastAPI HTTPException (raised by middleware like APIKeyAuthMiddleware)."""
        # Map status codes to error codes
        error_code_map = {
            401: "UNAUTHORIZED",
            403: "FORBIDDEN",
            404: "NOT_FOUND",
            400: "BAD_REQUEST",
            409: "CONFLICT",
            429: "RATE_LIMITED",
        }
        error_code = error_code_map.get(error.status_code, "HTTP_ERROR")

        logger.warning(
            f"HTTP exception: {error.status_code} - {error.detail}",
            extra={"path": request.url.path, "status_code": error.status_code},
        )

        self._emit_error_metric(request, error_code, error.status_code)

        return JSONResponse(
            status_code=error.status_code,
            content={"error": error_code, "message": error.detail},
            headers=error.headers,
        )

    def _handle_unexpected_error(self, request: Request, error: Exception) -> JSONResponse:
        """Handle unexpected/unhandled errors."""
        logger.error(
            f"Unexpected error: {error}",
            extra={"path": request.url.path, "error_type": type(error).__name__},
            exc_info=True,
        )

        self._emit_error_metric(request, "INTERNAL_ERROR", 500)

        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"error": "INTERNAL_ERROR", "message": "An unexpected error occurred"},
        )

    def _emit_error_metric(self, request: Request, error_code: str, status_code: int) -> None:
        """Emit error metric to CloudWatch."""
        company_id = getattr(request.state, "company_id", "unknown")
        self.metrics.record_api_error(
            endpoint=request.url.path, error_code=error_code, status_code=status_code, company_id=company_id
        )
