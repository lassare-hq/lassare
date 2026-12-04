"""
Structured Error Response Models

Implement structured error format.

All API endpoints return errors in a consistent format:
{
  "error": "ERROR_CODE",
  "message": "Human-readable error message",
  "details": { "field": "additional context" },
  "documentationUrl": "https://docs.lassare.com/errors/ERROR_CODE"
}

Error codes follow patterns:
- Authentication: AUTH_*
- Authorization: FORBIDDEN_*
- Validation: INVALID_*
- Resources: NOT_FOUND, ALREADY_EXISTS
- Rate limiting: RATE_LIMIT_*
- Business logic: *_FAILED, *_CONFLICT

All errors include:
- Unique error code for programmatic handling
- Human-readable message
- Optional details dict with additional context
- Documentation URL for error resolution
"""

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

# ============================================================================
# Error Code Enums
# ============================================================================


class ErrorCode(str, Enum):
    """
    Standardized error codes for all API responses.

    Categories:
    - AUTH_*: Authentication errors (missing/invalid/expired tokens)
    - FORBIDDEN_*: Authorization errors (insufficient permissions)
    - INVALID_*: Validation errors (malformed input, constraints violated)
    - NOT_FOUND: Resource not found
    - ALREADY_EXISTS: Resource already exists (uniqueness violation)
    - RATE_LIMIT_*: Rate limiting errors
    - *_FAILED: Operation failures
    - *_CONFLICT: Conflict errors (concurrent modifications)
    """

    # Authentication errors
    AUTH_MISSING_TOKEN = "AUTH_MISSING_TOKEN"
    AUTH_INVALID_TOKEN = "AUTH_INVALID_TOKEN"
    AUTH_EXPIRED_TOKEN = "AUTH_EXPIRED_TOKEN"
    AUTH_INVALID_CREDENTIALS = "AUTH_INVALID_CREDENTIALS"

    # Authorization errors
    FORBIDDEN = "FORBIDDEN"
    FORBIDDEN_ENVIRONMENT_ACCESS = "FORBIDDEN_ENVIRONMENT_ACCESS"
    FORBIDDEN_ADMIN_ONLY = "FORBIDDEN_ADMIN_ONLY"
    FORBIDDEN_COMPANY_SUSPENDED = "FORBIDDEN_COMPANY_SUSPENDED"

    # Validation errors
    INVALID_INPUT = "INVALID_INPUT"
    INVALID_EMAIL = "INVALID_EMAIL"
    INVALID_URL = "INVALID_URL"
    INVALID_WEBHOOK_URL = "INVALID_WEBHOOK_URL"
    INVALID_PROJECT_ID = "INVALID_PROJECT_ID"
    INVALID_ENVIRONMENT = "INVALID_ENVIRONMENT"

    # Resource errors
    RESOURCE_NOT_FOUND = "RESOURCE_NOT_FOUND"
    COMPANY_NOT_FOUND = "COMPANY_NOT_FOUND"
    USER_NOT_FOUND = "USER_NOT_FOUND"
    PROJECT_NOT_FOUND = "PROJECT_NOT_FOUND"
    WEBHOOK_NOT_FOUND = "WEBHOOK_NOT_FOUND"
    INVITATION_NOT_FOUND = "INVITATION_NOT_FOUND"

    # Uniqueness violations
    ALREADY_EXISTS = "ALREADY_EXISTS"
    EMAIL_ALREADY_EXISTS = "EMAIL_ALREADY_EXISTS"
    PROJECT_NAME_EXISTS = "PROJECT_NAME_EXISTS"
    WEBHOOK_URL_EXISTS = "WEBHOOK_URL_EXISTS"

    # Rate limiting
    RATE_LIMIT_EXCEEDED = "RATE_LIMIT_EXCEEDED"

    # Operation failures
    OPERATION_FAILED = "OPERATION_FAILED"
    WEBHOOK_DELIVERY_FAILED = "WEBHOOK_DELIVERY_FAILED"
    EMAIL_SEND_FAILED = "EMAIL_SEND_FAILED"
    DATABASE_ERROR = "DATABASE_ERROR"

    # Conflict errors
    CONCURRENT_MODIFICATION = "CONCURRENT_MODIFICATION"
    INVITATION_EXPIRED = "INVITATION_EXPIRED"
    INVITATION_ALREADY_ACCEPTED = "INVITATION_ALREADY_ACCEPTED"

    # Integration test errors
    TEST_ENDPOINT_UNREACHABLE = "TEST_ENDPOINT_UNREACHABLE"
    TEST_AUTHENTICATION_FAILED = "TEST_AUTHENTICATION_FAILED"
    TEST_TIMEOUT = "TEST_TIMEOUT"

    # Admin-specific errors
    ADMIN_AUTH_REQUIRED = "ADMIN_AUTH_REQUIRED"
    ADMIN_INSUFFICIENT_PERMISSIONS = "ADMIN_INSUFFICIENT_PERMISSIONS"


# ============================================================================
# Error Response Model
# ============================================================================


class ErrorResponse(BaseModel):
    """
    Standardized error response for all API endpoints.

    All errors follow this structure for consistent client handling.

    Attributes:
        error: Machine-readable error code (from ErrorCode enum)
        message: Human-readable error message
        details: Optional dict with additional context (field names, values, etc.)
        documentationUrl: URL to error documentation for resolution guidance

    Example:
        {
            "error": "RATE_LIMIT_EXCEEDED",
            "message": "Too many requests. Please retry after the rate limit resets",
            "details": {
                "current_count": 100,
                "limit": 100,
                "resets_at": "2025-11-13T00:01:00Z"
            },
            "documentationUrl": "https://docs.lassare.com/errors/rate-limit-exceeded"
        }
    """

    error: str = Field(
        ...,
        description="Machine-readable error code for programmatic handling",
        example="RATE_LIMIT_EXCEEDED",
    )

    message: str = Field(
        ...,
        description="Human-readable error message explaining what went wrong",
        example="Too many requests. Please retry after the rate limit resets",
    )

    details: dict[str, Any] = Field(
        default_factory=dict,
        description="Additional context about the error (field names, current values, etc.)",
        example={
            "current_count": 100,
            "limit": 100,
            "resets_at": "2025-11-13T00:01:00Z",
        },
    )

    documentationUrl: str = Field(
        ...,
        description="URL to documentation explaining how to resolve this error",
        example="https://docs.lassare.com/errors/rate-limit-exceeded",
    )

    class Config:
        """Pydantic config."""

        json_schema_extra = {
            "example": {
                "error": "RATE_LIMIT_EXCEEDED",
                "message": "Too many requests. Please retry after the rate limit resets",
                "details": {
                    "current_count": 100,
                    "limit": 100,
                    "resets_at": "2025-11-13T00:01:00Z",
                },
                "documentationUrl": "https://docs.lassare.com/errors/rate-limit-exceeded",
            }
        }


# ============================================================================
# Error Response Builders
# ============================================================================


def create_error_response(
    error_code: ErrorCode | str,
    message: str,
    details: dict[str, Any] | None = None,
    status_code: int = 400,
) -> tuple[ErrorResponse, int]:
    """
    Create standardized error response.

    Args:
        error_code: Error code from ErrorCode enum (or string)
        message: Human-readable error message
        details: Optional additional context
        status_code: HTTP status code (default: 400)

    Returns:
        Tuple of (ErrorResponse, status_code)

    Example:
        error, status = create_error_response(
            ErrorCode.RATE_LIMIT_EXCEEDED,
            "Rate limit exceeded",
            {"current_count": 100, "limit": 100},
            429
        )
    """
    error_code_str = error_code.value if isinstance(error_code, ErrorCode) else error_code

    # Generate documentation URL
    doc_url_slug = error_code_str.lower().replace("_", "-")
    documentation_url = f"https://docs.lassare.com/errors/{doc_url_slug}"

    error_response = ErrorResponse(
        error=error_code_str,
        message=message,
        details=details or {},
        documentationUrl=documentation_url,
    )

    return error_response, status_code


# ============================================================================
# Common Error Response Builders
# ============================================================================


def authentication_error(message: str = "Authentication required") -> tuple[ErrorResponse, int]:
    """Create authentication error response (401)."""
    return create_error_response(
        ErrorCode.AUTH_INVALID_TOKEN,
        message,
        status_code=401,
    )


def authorization_error(
    message: str = "You do not have permission to perform this action",
) -> tuple[ErrorResponse, int]:
    """Create authorization error response (403)."""
    return create_error_response(
        ErrorCode.FORBIDDEN,
        message,
        status_code=403,
    )


def not_found_error(
    resource_type: str = "Resource",
    resource_id: str | None = None,
) -> tuple[ErrorResponse, int]:
    """Create not found error response (404)."""
    message = f"{resource_type} not found"
    if resource_id:
        message = f"{resource_type} '{resource_id}' not found"

    return create_error_response(
        ErrorCode.RESOURCE_NOT_FOUND,
        message,
        details={"resource_type": resource_type, "resource_id": resource_id} if resource_id else {},
        status_code=404,
    )


def validation_error(
    message: str,
    field: str | None = None,
    value: Any = None,
) -> tuple[ErrorResponse, int]:
    """Create validation error response (400)."""
    details = {}
    if field:
        details["field"] = field
    if value is not None:
        details["invalid_value"] = str(value)

    return create_error_response(
        ErrorCode.INVALID_INPUT,
        message,
        details=details,
        status_code=400,
    )


def rate_limit_error(
    limit_type: str,
    current_count: int,
    limit: int,
    resets_at: str | None = None,
) -> tuple[ErrorResponse, int]:
    """Create rate limit error response (429)."""
    details = {
        "limit_type": limit_type,
        "current_count": current_count,
        "limit": limit,
    }
    if resets_at:
        details["resets_at"] = resets_at

    message = f"{limit_type.replace('_', ' ').title()} limit exceeded ({current_count}/{limit})"

    return create_error_response(
        ErrorCode.RATE_LIMIT_EXCEEDED,
        message,
        details=details,
        status_code=429,
    )


def conflict_error(
    message: str,
    conflict_type: str | None = None,
) -> tuple[ErrorResponse, int]:
    """Create conflict error response (409)."""
    details = {}
    if conflict_type:
        details["conflict_type"] = conflict_type

    return create_error_response(
        ErrorCode.CONCURRENT_MODIFICATION,
        message,
        details=details,
        status_code=409,
    )


def server_error(
    message: str = "An internal server error occurred",
    operation: str | None = None,
) -> tuple[ErrorResponse, int]:
    """Create server error response (500)."""
    details = {}
    if operation:
        details["operation"] = operation

    return create_error_response(
        ErrorCode.OPERATION_FAILED,
        message,
        details=details,
        status_code=500,
    )
