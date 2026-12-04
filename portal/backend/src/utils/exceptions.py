"""
Custom exceptions for Lassare Portal.

Reuses exception hierarchy pattern from Feature 001 Gateway (src/utils/exceptions.py).
All exceptions inherit from base PortalError and map to HTTP status codes.

Portal-specific differences:
- Removed Gateway-specific errors (DecisionAlreadyMadeError, SlackAPIError, etc.)
- Added Portal-specific errors (InvitationExpired, etc.)
"""

from typing import Any


class PortalError(Exception):
    """Base exception for all Portal errors."""

    def __init__(self, message: str, status_code: int = 500, details: dict[str, Any] | None = None):
        """
        Initialize Portal error.

        Args:
            message: Error message for the user
            status_code: HTTP status code
            details: Additional error details (optional)
        """
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.details = details or {}
        self.error_code = self.__class__.__name__.replace("Error", "").upper()


# ========================================================================
# 4xx Client Errors
# ========================================================================


class BadRequestError(PortalError):
    """400 Bad Request - Invalid input or malformed request."""

    def __init__(self, message: str = "Bad request", details: dict[str, Any] | None = None):
        super().__init__(message, status_code=400, details=details)


class UnauthorizedError(PortalError):
    """401 Unauthorized - Missing or invalid authentication."""

    def __init__(self, message: str = "Unauthorized", details: dict[str, Any] | None = None):
        super().__init__(message, status_code=401, details=details)


class ForbiddenError(PortalError):
    """403 Forbidden - Valid authentication but insufficient permissions."""

    def __init__(self, message: str = "Forbidden", details: dict[str, Any] | None = None):
        super().__init__(message, status_code=403, details=details)


class NotFoundError(PortalError):
    """404 Not Found - Resource doesn't exist."""

    def __init__(self, message: str = "Resource not found", details: dict[str, Any] | None = None):
        super().__init__(message, status_code=404, details=details)


class ConflictError(PortalError):
    """409 Conflict - Resource conflict (e.g., already exists, duplicate)."""

    def __init__(self, message: str = "Resource conflict", details: dict[str, Any] | None = None):
        super().__init__(message, status_code=409, details=details)


class UserExistsError(ConflictError):
    """409 Conflict - User with email already exists (specific error for frontend handling)."""

    def __init__(self, email: str, details: dict[str, Any] | None = None):
        message = f"User with email {email} already exists in your company"
        super().__init__(message, details=details or {"email": email})
        # Override error_code to match frontend expectation (snake_case not SCREAMING_SNAKE_CASE)
        self.error_code = "user_exists"


class InvitationPendingError(ConflictError):
    """409 Conflict - Pending invitation already exists (specific error for frontend handling)."""

    def __init__(self, email: str, expires_at: str, details: dict[str, Any] | None = None):
        message = f"Pending invitation already exists for {email}"
        super().__init__(message, details=details or {"email": email, "expires_at": expires_at})
        # Override error_code to match frontend expectation (snake_case not SCREAMING_SNAKE_CASE)
        self.error_code = "invitation_pending"


class UnprocessableEntityError(PortalError):
    """422 Unprocessable Entity - Valid syntax but semantic errors."""

    def __init__(self, message: str = "Unprocessable entity", details: dict[str, Any] | None = None):
        super().__init__(message, status_code=422, details=details)


class TooManyRequestsError(PortalError):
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


class InternalServerError(PortalError):
    """500 Internal Server Error - Unexpected server error."""

    def __init__(self, message: str = "Internal server error", details: dict[str, Any] | None = None):
        super().__init__(message, status_code=500, details=details)


class ServiceUnavailableError(PortalError):
    """503 Service Unavailable - Temporary service outage."""

    def __init__(self, message: str = "Service temporarily unavailable", details: dict[str, Any] | None = None):
        super().__init__(message, status_code=503, details=details)


class GatewayTimeoutError(PortalError):
    """504 Gateway Timeout - Upstream service timeout."""

    def __init__(self, message: str = "Gateway timeout", details: dict[str, Any] | None = None):
        super().__init__(message, status_code=504, details=details)


# ========================================================================
# Domain-Specific Errors (Portal)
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


class JWTValidationError(AuthenticationError):
    """JWT token validation error (Cognito RS256)."""

    def __init__(self, message: str = "Invalid JWT token", details: dict[str, Any] | None = None):
        super().__init__(message, details=details)


class MultiTenancyError(ForbiddenError):
    """Multi-tenancy violation - cross-tenant access attempt."""

    def __init__(self, message: str = "Cross-tenant access denied", details: dict[str, Any] | None = None):
        super().__init__(message, details=details)


class AuthorizationError(ForbiddenError):
    """Authorization error - user lacks permission for the requested action."""

    def __init__(self, message: str = "Authorization denied", details: dict[str, Any] | None = None):
        super().__init__(message, details=details)


class InsufficientPermissionsError(ForbiddenError):
    """User lacks required role or environment access."""

    def __init__(
        self,
        message: str = "Insufficient permissions",
        required_role: str | None = None,
        required_environment: str | None = None,
    ):
        details = {}
        if required_role:
            details["required_role"] = required_role
        if required_environment:
            details["required_environment"] = required_environment
        super().__init__(message, details=details)


class InvitationExpiredError(UnprocessableEntityError):
    """Team invitation has expired (TTL reached)."""

    def __init__(
        self,
        invitation_token: str,
        expired_at: str | None = None,
    ):
        message = "Invitation has expired"
        details = {
            "invitation_token": invitation_token[:8] + "...",  # Truncate for security
        }
        if expired_at:
            details["expired_at"] = expired_at
        super().__init__(message, details=details)


class DuplicateInvitationError(ConflictError):
    """User already invited or exists in company."""

    def __init__(
        self,
        email: str,
        message: str | None = None,
    ):
        message = message or f"User {email} already invited or exists in company"
        details = {"email": email}
        super().__init__(message, details=details)


class WebhookConfigurationError(BadRequestError):
    """Invalid webhook configuration."""

    def __init__(
        self,
        message: str = "Invalid webhook configuration",
        webhook_id: str | None = None,
        details: dict[str, Any] | None = None,
    ):
        details = details or {}
        if webhook_id:
            details["webhook_id"] = webhook_id
        super().__init__(message, details=details)


class APIKeyInvalidError(UnauthorizedError):
    """API key is invalid, expired, or revoked."""

    def __init__(
        self,
        message: str = "Invalid API key",
        key_prefix: str | None = None,
    ):
        details = {}
        if key_prefix:
            details["key_prefix"] = key_prefix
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


class CognitoError(InternalServerError):
    """AWS Cognito operation error."""

    def __init__(
        self,
        message: str = "Cognito operation failed",
        operation: str | None = None,
        details: dict[str, Any] | None = None,
    ):
        details = details or {}
        if operation:
            details["operation"] = operation
        super().__init__(message, details=details)


# ========================================================================
# Error Serialization
# ========================================================================


def error_to_dict(error: PortalError) -> dict[str, Any]:
    """
    Convert PortalError to dictionary for API responses.

    Args:
        error: PortalError instance

    Returns:
        Dictionary with error details for JSON response
    """
    result = {
        "error": error.error_code,
        "message": error.message,
        "status_code": error.status_code,
    }

    # Add details if present
    if error.details:
        result["details"] = error.details

    # Add retry_after for rate limit errors
    if isinstance(error, TooManyRequestsError) and error.retry_after:
        result["retry_after"] = error.retry_after

    return result
