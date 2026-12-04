"""
Error Handlers Middleware

Structured error format handlers.

Converts all exceptions to standardized ErrorResponse format:
- FastAPI HTTPException → ErrorResponse
- Pydantic ValidationError → ErrorResponse with field details
- DynamoDB ClientError → ErrorResponse with appropriate code
- Generic Exception → ErrorResponse with 500 status

All errors include:
- Consistent structure (error/message/details/documentationUrl)
- Appropriate HTTP status codes
- Detailed context for debugging
- Links to documentation
"""

import logging
from typing import TYPE_CHECKING, Any

from botocore.exceptions import ClientError
from fastapi import HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from portal.backend.src.models.error_response import (
    ErrorCode,
    ErrorResponse,
    create_error_response,
    server_error,
)

if TYPE_CHECKING:
    from portal.backend.src.utils.exceptions import PortalError

logger = logging.getLogger(__name__)


# ============================================================================
# Exception to ErrorCode Mapping
# ============================================================================


def map_http_exception_to_error_code(status_code: int, detail: str | dict | None = None) -> ErrorCode:
    """
    Map HTTP status code to ErrorCode enum.

    Args:
        status_code: HTTP status code
        detail: Exception detail message for context (can be string or dict)

    Returns:
        Appropriate ErrorCode enum value
    """
    # Check detail message for specific error patterns
    if detail:
        # Convert detail to string if it's a dict or other type
        detail_str = str(detail) if not isinstance(detail, str) else detail
        detail_lower = detail_str.lower()

        # Authentication errors
        if "authentication" in detail_lower or "token" in detail_lower:
            if "expired" in detail_lower:
                return ErrorCode.AUTH_EXPIRED_TOKEN
            elif "invalid" in detail_lower or "malformed" in detail_lower:
                return ErrorCode.AUTH_INVALID_TOKEN
            elif "missing" in detail_lower or "required" in detail_lower:
                return ErrorCode.AUTH_MISSING_TOKEN
            return ErrorCode.AUTH_INVALID_TOKEN

        # Authorization errors
        if "permission" in detail_lower or "forbidden" in detail_lower or "access" in detail_lower:
            if "admin" in detail_lower:
                return ErrorCode.ADMIN_INSUFFICIENT_PERMISSIONS
            elif "environment" in detail_lower:
                return ErrorCode.FORBIDDEN_ENVIRONMENT_ACCESS
            elif "suspended" in detail_lower:
                return ErrorCode.FORBIDDEN_COMPANY_SUSPENDED
            return ErrorCode.FORBIDDEN

        # Not found errors
        if "not found" in detail_lower:
            if "company" in detail_lower:
                return ErrorCode.COMPANY_NOT_FOUND
            elif "user" in detail_lower:
                return ErrorCode.USER_NOT_FOUND
            elif "project" in detail_lower:
                return ErrorCode.PROJECT_NOT_FOUND
            elif "webhook" in detail_lower:
                return ErrorCode.WEBHOOK_NOT_FOUND
            elif "invitation" in detail_lower:
                return ErrorCode.INVITATION_NOT_FOUND
            return ErrorCode.RESOURCE_NOT_FOUND

        # Already exists errors
        if "already exists" in detail_lower or "duplicate" in detail_lower:
            if "email" in detail_lower:
                return ErrorCode.EMAIL_ALREADY_EXISTS
            elif "project" in detail_lower:
                return ErrorCode.PROJECT_NAME_EXISTS
            elif "webhook" in detail_lower:
                return ErrorCode.WEBHOOK_URL_EXISTS
            return ErrorCode.ALREADY_EXISTS

        # Rate limiting errors
        if "limit" in detail_lower:
            return ErrorCode.RATE_LIMIT_EXCEEDED

        # Validation errors
        if "invalid" in detail_lower or "validation" in detail_lower:
            if "email" in detail_lower:
                return ErrorCode.INVALID_EMAIL
            elif "url" in detail_lower or "webhook" in detail_lower:
                return ErrorCode.INVALID_WEBHOOK_URL
            elif "project" in detail_lower:
                return ErrorCode.INVALID_PROJECT_ID
            elif "environment" in detail_lower:
                return ErrorCode.INVALID_ENVIRONMENT
            return ErrorCode.INVALID_INPUT

    # Fallback to status code mapping
    if status_code == 401:
        return ErrorCode.AUTH_INVALID_TOKEN
    elif status_code == 403:
        return ErrorCode.FORBIDDEN
    elif status_code == 404:
        return ErrorCode.RESOURCE_NOT_FOUND
    elif status_code == 409:
        return ErrorCode.CONCURRENT_MODIFICATION
    elif status_code == 429:
        return ErrorCode.RATE_LIMIT_EXCEEDED
    elif status_code >= 500:
        return ErrorCode.OPERATION_FAILED
    else:
        return ErrorCode.INVALID_INPUT


# ============================================================================
# FastAPI Exception Handlers
# ============================================================================


async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    """
    Handle FastAPI HTTPException with structured error format.

    Args:
        request: FastAPI request
        exc: HTTPException instance

    Returns:
        JSONResponse with ErrorResponse body
    """
    error_code = map_http_exception_to_error_code(exc.status_code, exc.detail)

    # Extract message from detail - handle dict or string
    if isinstance(exc.detail, dict):
        message_str = exc.detail.get("message", str(exc.detail))
        error_details = {"status_code": exc.status_code, **exc.detail}
    else:
        message_str = str(exc.detail) if exc.detail else "An error occurred"
        error_details = {"status_code": exc.status_code}

    error_response, _ = create_error_response(
        error_code=error_code,
        message=message_str,
        details=error_details,
        status_code=exc.status_code,
    )

    logger.warning(
        f"HTTP {exc.status_code}: {exc.detail}",
        extra={
            "error_code": error_response.error,
            "status_code": exc.status_code,
            "path": request.url.path,
            "method": request.method,
        },
    )

    return JSONResponse(
        status_code=exc.status_code,
        content=error_response.model_dump(),
    )


async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """
    Handle Pydantic validation errors with structured format.

    Args:
        request: FastAPI request
        exc: RequestValidationError instance

    Returns:
        JSONResponse with ErrorResponse body including field details
    """
    # Extract field errors
    field_errors = []
    for error in exc.errors():
        field_path = ".".join(str(loc) for loc in error["loc"])
        field_errors.append(
            {
                "field": field_path,
                "message": error["msg"],
                "type": error["type"],
            }
        )

    error_response, _ = create_error_response(
        error_code=ErrorCode.INVALID_INPUT,
        message="Validation error: please check your input",
        details={
            "validation_errors": field_errors,
            "error_count": len(field_errors),
        },
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
    )

    logger.warning(
        f"Validation error: {len(field_errors)} fields invalid",
        extra={
            "error_code": error_response.error,
            "field_count": len(field_errors),
            "field_errors": field_errors,  # Include actual field errors for debugging
            "path": request.url.path,
            "method": request.method,
        },
    )

    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content=error_response.model_dump(),
    )


async def dynamodb_exception_handler(request: Request, exc: ClientError) -> JSONResponse:
    """
    Handle DynamoDB ClientError with structured format.

    Args:
        request: FastAPI request
        exc: ClientError instance from boto3

    Returns:
        JSONResponse with ErrorResponse body
    """
    error_code_str = exc.response.get("Error", {}).get("Code", "")
    error_message = exc.response.get("Error", {}).get("Message", "Database error")

    # Map DynamoDB error codes to our ErrorCode enum
    if error_code_str == "ResourceNotFoundException":
        error_code = ErrorCode.RESOURCE_NOT_FOUND
        status_code = 404
    elif error_code_str == "ConditionalCheckFailedException":
        error_code = ErrorCode.CONCURRENT_MODIFICATION
        status_code = 409
    elif error_code_str in ["ProvisionedThroughputExceededException", "ThrottlingException"]:
        error_code = ErrorCode.RATE_LIMIT_EXCEEDED
        status_code = 429
    else:
        error_code = ErrorCode.DATABASE_ERROR
        status_code = 500

    error_response, _ = create_error_response(
        error_code=error_code,
        message=f"Database error: {error_message}",
        details={
            "dynamodb_error_code": error_code_str,
            "operation": request.url.path,
        },
        status_code=status_code,
    )

    logger.error(
        f"DynamoDB error: {error_code_str}",
        extra={
            "error_code": error_response.error,
            "dynamodb_error_code": error_code_str,
            "path": request.url.path,
            "method": request.method,
        },
        exc_info=True,
    )

    return JSONResponse(
        status_code=status_code,
        content=error_response.model_dump(),
    )


async def portal_error_handler(request: Request, exc: "PortalError") -> JSONResponse:
    """
    Handle PortalError with structured format.

    Args:
        request: FastAPI request
        exc: PortalError instance (includes ConflictError, ValidationError, etc.)

    Returns:
        JSONResponse with ErrorResponse body using exc.status_code
    """
    from portal.backend.src.utils.exceptions import error_to_dict

    error_dict = error_to_dict(exc)

    error_response = ErrorResponse(
        error=error_dict["error"],
        message=error_dict["message"],
        details=error_dict.get("details") or {},  # Convert None to empty dict
        documentationUrl=f"https://docs.lassare.com/errors/{error_dict['error'].lower().replace('_', '-')}",
    )

    # Log based on status code
    if exc.status_code >= 500:
        logger.error(
            f"Portal error: {exc.message}",
            extra={
                "error_code": error_response.error,
                "status_code": exc.status_code,
                "path": request.url.path,
                "method": request.method,
            },
            exc_info=True,
        )
    else:
        logger.warning(
            f"Portal client error: {exc.message}",
            extra={
                "error_code": error_response.error,
                "status_code": exc.status_code,
                "path": request.url.path,
                "method": request.method,
            },
        )

    return JSONResponse(
        status_code=exc.status_code,
        content=error_response.model_dump(),
    )


async def generic_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """
    Handle unexpected exceptions with structured format.

    Args:
        request: FastAPI request
        exc: Exception instance

    Returns:
        JSONResponse with ErrorResponse body (500 status)
    """
    error_response, _ = server_error(
        message="An unexpected error occurred",
        operation=request.url.path,
    )

    logger.error(
        f"Unhandled exception: {type(exc).__name__}: {str(exc)}",
        extra={
            "error_code": error_response.error,
            "exception_type": type(exc).__name__,
            "path": request.url.path,
            "method": request.method,
        },
        exc_info=True,
    )

    return JSONResponse(
        status_code=500,
        content=error_response.model_dump(),
    )


# ============================================================================
# Register Error Handlers
# ============================================================================


def register_error_handlers(app: Any) -> None:
    """
    Register all error handlers with FastAPI app.

    Args:
        app: FastAPI application instance

    Usage:
        from fastapi import FastAPI
        from portal.backend.src.api.middleware.error_handlers import register_error_handlers

        app = FastAPI()
        register_error_handlers(app)
    """
    from portal.backend.src.utils.exceptions import PortalError

    # FastAPI exceptions
    app.add_exception_handler(HTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)

    # Portal custom exceptions (must be before generic Exception handler)
    app.add_exception_handler(PortalError, portal_error_handler)

    # AWS exceptions
    app.add_exception_handler(ClientError, dynamodb_exception_handler)

    # Generic exceptions (catch-all)
    app.add_exception_handler(Exception, generic_exception_handler)

    logger.info("Registered structured error handlers")


# ============================================================================
# Helper Functions for Raising Errors
# ============================================================================


def raise_authentication_error(message: str = "Authentication required") -> None:
    """
    Raise authentication error with structured format.

    Args:
        message: Error message

    Raises:
        HTTPException with 401 status
    """
    raise HTTPException(
        status_code=401,
        detail=message,
    )


def raise_authorization_error(
    message: str = "You do not have permission to perform this action",
) -> None:
    """
    Raise authorization error with structured format.

    Args:
        message: Error message

    Raises:
        HTTPException with 403 status
    """
    raise HTTPException(
        status_code=403,
        detail=message,
    )


def raise_not_found_error(resource_type: str, resource_id: str | None = None) -> None:
    """
    Raise not found error with structured format.

    Args:
        resource_type: Type of resource (e.g., "Company", "Project")
        resource_id: Optional resource identifier

    Raises:
        HTTPException with 404 status
    """
    message = f"{resource_type} not found"
    if resource_id:
        message = f"{resource_type} '{resource_id}' not found"

    raise HTTPException(
        status_code=404,
        detail=message,
    )


def raise_validation_error(message: str, field: str | None = None) -> None:
    """
    Raise validation error with structured format.

    Args:
        message: Error message
        field: Optional field name

    Raises:
        HTTPException with 400 status
    """
    if field:
        message = f"{field}: {message}"

    raise HTTPException(
        status_code=400,
        detail=message,
    )


def raise_conflict_error(message: str) -> None:
    """
    Raise conflict error with structured format.

    Args:
        message: Error message

    Raises:
        HTTPException with 409 status
    """
    raise HTTPException(
        status_code=409,
        detail=message,
    )
