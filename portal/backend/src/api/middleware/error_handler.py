"""
Error Handler Middleware for Portal

Reuses pattern from Feature 001 Gateway (src/api/middleware/error_handler.py).

- Consistent error formatting
- Error logging with context
- Metrics emission (CloudWatch) via aws-lambda-powertools

Portal-specific:
- JWT validation errors (Cognito RS256)
- Multi-tenancy violations
- Team invitation errors
"""

import logging
from collections.abc import Callable

from fastapi import Request, Response, status
from fastapi.responses import JSONResponse
from portal.backend.src.utils.exceptions import (
    AuthenticationError,
    ConflictError,
    ForbiddenError,
    InsufficientPermissionsError,
    MultiTenancyError,
    NotFoundError,
    PortalError,
    ValidationError,
)
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger(__name__)


class ErrorHandlerMiddleware(BaseHTTPMiddleware):
    """
    Middleware for consistent error handling and formatting.

    Catches all exceptions and formats them as JSON responses.
    Logs errors with appropriate severity levels.
    """

    def __init__(self, app):
        """Initialize error handler middleware."""
        super().__init__(app)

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

        except PortalError as e:
            return self._handle_portal_error(request, e)

        except Exception as e:
            return self._handle_unexpected_error(request, e)

    def _handle_not_found_error(self, request: Request, error: NotFoundError) -> JSONResponse:
        """Handle 404 Not Found errors."""
        logger.warning(
            "Not found error",
            extra={
                "path": request.url.path,
                "method": request.method,
                "error": str(error),
                "company_id": getattr(request.state, "company_id", None),
                "user_id": getattr(request.state, "user_id", None),
            },
        )

        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"error": "NOT_FOUND", "message": str(error), "details": error.details if error.details else None},
        )

    def _handle_forbidden_error(self, request: Request, error: ForbiddenError) -> JSONResponse:
        """Handle 403 Forbidden errors (including multi-tenancy violations)."""
        error_code = "FORBIDDEN"
        if isinstance(error, MultiTenancyError):
            error_code = "MULTI_TENANCY_VIOLATION"
        elif isinstance(error, InsufficientPermissionsError):
            error_code = "INSUFFICIENT_PERMISSIONS"

        logger.warning(
            f"Forbidden error: {error_code}",
            extra={
                "path": request.url.path,
                "method": request.method,
                "company_id": getattr(request.state, "company_id", None),
                "user_id": getattr(request.state, "user_id", None),
                "error": str(error),
                "details": error.details,
            },
        )

        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={"error": error_code, "message": str(error), "details": error.details if error.details else None},
        )

    def _handle_conflict_error(self, request: Request, error: ConflictError) -> JSONResponse:
        """Handle 409 Conflict errors (duplicate resources)."""
        logger.info(
            "Conflict error",
            extra={"path": request.url.path, "method": request.method, "error": str(error), "details": error.details},
        )

        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={"error": "CONFLICT", "message": str(error), "details": error.details if error.details else None},
        )

    def _handle_validation_error(self, request: Request, error: ValidationError) -> JSONResponse:
        """Handle validation errors."""
        logger.warning(
            "Validation error",
            extra={
                "path": request.url.path,
                "method": request.method,
                "error": str(error),
                "field": error.details.get("field"),
            },
        )

        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "error": "VALIDATION_ERROR",
                "message": str(error),
                "details": error.details if error.details else None,
            },
        )

    def _handle_authentication_error(self, request: Request, error: AuthenticationError) -> JSONResponse:
        """Handle authentication errors (JWT validation, etc.)."""
        logger.warning(
            "Authentication error",
            extra={
                "path": request.url.path,
                "method": request.method,
                "error": str(error),
                "user_agent": request.headers.get("user-agent"),
            },
        )

        return JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={
                "error": "UNAUTHORIZED",
                "message": str(error),
                "details": error.details if error.details else None,
            },
            headers={"WWW-Authenticate": "Bearer"},
        )

    def _handle_portal_error(self, request: Request, error: PortalError) -> JSONResponse:
        """Handle all custom Portal errors."""
        status_code = getattr(error, "status_code", 500)
        error_code = getattr(error, "error_code", "INTERNAL_ERROR")

        log_level = logging.ERROR if status_code >= 500 else logging.WARNING

        logger.log(
            log_level,
            f"Portal error: {error_code}",
            extra={
                "path": request.url.path,
                "method": request.method,
                "error_code": error_code,
                "status_code": status_code,
                "error": str(error),
                "details": error.details,
            },
        )

        return JSONResponse(
            status_code=status_code,
            content={"error": error_code, "message": str(error), "details": error.details if error.details else None},
        )

    def _handle_unexpected_error(self, request: Request, error: Exception) -> JSONResponse:
        """Handle unexpected/unhandled errors."""
        logger.error(
            f"Unexpected error: {error}",
            extra={
                "path": request.url.path,
                "method": request.method,
                "error_type": type(error).__name__,
                "company_id": getattr(request.state, "company_id", None),
                "user_id": getattr(request.state, "user_id", None),
            },
            exc_info=True,
        )

        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"error": "INTERNAL_ERROR", "message": "An unexpected error occurred"},
        )
