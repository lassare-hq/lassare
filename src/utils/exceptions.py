"""
Custom exceptions for Lassare Gateway.

All exceptions inherit from base LassareError and map to HTTP status codes.
"""

from typing import Any


class LassareError(Exception):
    """Base exception for all Lassare errors."""

    def __init__(self, message: str, status_code: int = 500, details: dict[str, Any] | None = None):
        """
        Initialize Lassare error.

        Args:
            message: Error message for the user
            status_code: HTTP status code
            details: Additional error details (optional)
        """
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.details = details or {}


# ========================================================================
# 4xx Client Errors
# ========================================================================


class BadRequestError(LassareError):
    """400 Bad Request - Invalid input or malformed request."""

    def __init__(self, message: str = "Bad request", details: dict[str, Any] | None = None):
        super().__init__(message, status_code=400, details=details)


class UnauthorizedError(LassareError):
    """401 Unauthorized - Missing or invalid authentication."""

    def __init__(self, message: str = "Unauthorized", details: dict[str, Any] | None = None):
        super().__init__(message, status_code=401, details=details)


class ForbiddenError(LassareError):
    """403 Forbidden - Valid authentication but insufficient permissions."""

    def __init__(self, message: str = "Forbidden", details: dict[str, Any] | None = None):
        super().__init__(message, status_code=403, details=details)


class NotFoundError(LassareError):
    """404 Not Found - Resource doesn't exist."""

    def __init__(self, message: str = "Resource not found", details: dict[str, Any] | None = None):
        super().__init__(message, status_code=404, details=details)


class ConflictError(LassareError):
    """409 Conflict - Resource conflict (e.g., already exists, race condition)."""

    def __init__(self, message: str = "Resource conflict", details: dict[str, Any] | None = None):
        super().__init__(message, status_code=409, details=details)


class UnprocessableEntityError(LassareError):
    """422 Unprocessable Entity - Valid syntax but semantic errors."""

    def __init__(self, message: str = "Unprocessable entity", details: dict[str, Any] | None = None):
        super().__init__(message, status_code=422, details=details)


class TooManyRequestsError(LassareError):
    """429 Too Many Requests - Rate limit exceeded."""

    def __init__(
        self,
        message: str = "Rate limit exceeded",
        details: dict[str, Any] | None = None,
        retry_after: int | None = None,
    ):
        super().__init__(message, status_code=429, details=details)
        self.retry_after = retry_after  # Seconds until rate limit resets


# ========================================================================
# 5xx Server Errors
# ========================================================================


class InternalServerError(LassareError):
    """500 Internal Server Error - Unexpected server error."""

    def __init__(self, message: str = "Internal server error", details: dict[str, Any] | None = None):
        super().__init__(message, status_code=500, details=details)


class ServiceUnavailableError(LassareError):
    """503 Service Unavailable - Temporary service outage."""

    def __init__(self, message: str = "Service temporarily unavailable", details: dict[str, Any] | None = None):
        super().__init__(message, status_code=503, details=details)


class GatewayTimeoutError(LassareError):
    """504 Gateway Timeout - Upstream service timeout."""

    def __init__(self, message: str = "Gateway timeout", details: dict[str, Any] | None = None):
        super().__init__(message, status_code=504, details=details)


# ========================================================================
# Domain-Specific Errors
# ========================================================================


class ValidationError(BadRequestError):
    """Validation error - invalid input data."""

    def __init__(self, message: str, field: str | None = None, details: dict[str, Any] | None = None):
        """
        Initialize validation error.

        Args:
            message: Validation error message
            field: Field name that failed validation (optional)
            details: Additional validation details (optional)
        """
        details = details or {}
        if field:
            details["field"] = field
        super().__init__(message, details=details)


class AuthenticationError(UnauthorizedError):
    """Authentication error - JWT validation failed."""

    def __init__(self, message: str = "Authentication failed", details: dict[str, Any] | None = None):
        super().__init__(message, details=details)


class MultiTenancyError(ForbiddenError):
    """Multi-tenancy violation - cross-tenant access attempt."""

    def __init__(self, message: str = "Cross-tenant access denied", details: dict[str, Any] | None = None):
        super().__init__(message, details=details)


class DecisionAlreadyMadeError(ConflictError):
    """Decision already made - cannot modify (First Response Wins)."""

    def __init__(
        self,
        message: str = "Decision has already been made",
        decided_by: str | None = None,
        decided_at: str | None = None,
    ):
        details = {}
        if decided_by:
            details["decided_by"] = decided_by
        if decided_at:
            details["decided_at"] = decided_at
        super().__init__(message, details=details)


class RequestExpiredError(ConflictError):
    """Decision request has expired."""

    def __init__(self, message: str = "Decision request has expired", details: dict[str, Any] | None = None):
        super().__init__(message, details=details)


class CircuitBreakerOpenError(ServiceUnavailableError):
    """Circuit breaker is open - service temporarily unavailable."""

    def __init__(
        self,
        message: str = "Circuit breaker open - service temporarily unavailable",
        service_name: str | None = None,
    ):
        details = {"service": service_name} if service_name else {}
        super().__init__(message, details=details)


class EmailSuppressedError(UnprocessableEntityError):
    """Email address is suppressed (bounced/complaint)."""

    def __init__(
        self,
        email: str,
        suppression_type: str,
        message: str | None = None,
    ):
        message = message or f"Email address {email} is suppressed ({suppression_type})"
        details = {"email": email, "suppression_type": suppression_type}
        super().__init__(message, details=details)


class WebhookDeliveryError(InternalServerError):
    """Failed to deliver webhook."""

    def __init__(
        self,
        message: str = "Webhook delivery failed",
        webhook_id: str | None = None,
        status_code: int | None = None,
    ):
        details = {}
        if webhook_id:
            details["webhook_id"] = webhook_id
        if status_code:
            details["status_code"] = status_code
        super().__init__(message, details=details)


class SlackAPIError(InternalServerError):
    """Slack API error."""

    def __init__(
        self,
        message: str = "Slack API error",
        error_code: str | None = None,
        details: dict[str, Any] | None = None,
    ):
        details = details or {}
        if error_code:
            details["error_code"] = error_code
        super().__init__(message, details=details)


class SendGridAPIError(InternalServerError):
    """SendGrid API error."""

    def __init__(
        self,
        message: str = "SendGrid API error",
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ):
        details = details or {}
        if status_code:
            details["status_code"] = status_code
        super().__init__(message, details=details)


class RepositoryError(InternalServerError):
    """Database repository error."""

    def __init__(
        self,
        message: str = "Repository operation failed",
        details: dict[str, Any] | None = None,
    ):
        super().__init__(message, details=details)


class ServiceError(InternalServerError):
    """Generic service layer error."""

    def __init__(
        self,
        message: str = "Service operation failed",
        details: dict[str, Any] | None = None,
    ):
        super().__init__(message, details=details)


# ========================================================================
# Aliases for backward compatibility
# ========================================================================

# LassareError is an alias for the base LassareError
LassareError = LassareError


# ========================================================================
# Error Serialization
# ========================================================================


def error_to_dict(error: LassareError) -> dict[str, Any]:
    """
    Convert LassareError to dictionary for API responses.

    Args:
        error: LassareError instance

    Returns:
        Dictionary with error details for JSON response
    """
    return {
        "error": {
            "message": error.message,
            "status_code": error.status_code,
            "type": error.__class__.__name__,
            "details": error.details,
        }
    }
