"""
Authentication Middleware

- Authentication middleware with JWT validation
- Structured CloudWatch logging for auth events (ops debugging)
- Multi-tenancy: Validates company_id on every request for tenant isolation

Security:
- Validates JWT tokens from Cognito
- Extracts and validates company_id claim
- Enforces RBAC via roles claim
- Skips auth for public endpoints (health checks, docs)

Observability:
- Structured logs with log_type=auth_event for CloudWatch filtering
- Auth success/failure tracking with masked credentials
- Failed auth attempts logged for security audit trail
"""

import json
import logging
import time

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.status import HTTP_401_UNAUTHORIZED, HTTP_403_FORBIDDEN, HTTP_500_INTERNAL_SERVER_ERROR

from src.utils.auth import decode_jwt, validate_company_id
from src.utils.exceptions import AuthenticationError, ForbiddenError

logger = logging.getLogger(__name__)


def _mask_token(token: str) -> str:
    """Mask JWT token for logging - show first 10 chars only."""
    if not token or len(token) < 15:
        return "***"
    return f"{token[:10]}...({len(token)} chars)"


def _log_auth_event(
    event_type: str,
    success: bool,
    path: str,
    method: str,
    company_id: str | None = None,
    user_id: str | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
    latency_ms: float | None = None,
    extra: dict | None = None,
) -> None:
    """
    Log structured auth event for CloudWatch filtering and ops debugging.

    All auth events logged with consistent structure for:
    - Security audit trail (failed attempts)
    - Ops debugging (auth issues)
    - Metrics aggregation (success rates)

    Args:
        event_type: Type of auth event (token_validation, company_validation, etc.)
        success: Whether auth succeeded
        path: Request path
        method: HTTP method
        company_id: Company ID (if resolved)
        user_id: User ID (if resolved)
        error_code: Error code (if failed)
        error_message: Error message (if failed)
        latency_ms: Auth processing time
        extra: Additional context
    """
    log_data = {
        "log_type": "auth_event",
        "event_type": event_type,
        "success": success,
        "path": path,
        "method": method,
    }

    if company_id:
        log_data["company_id"] = company_id
    if user_id:
        # Mask user_id partially for privacy in logs
        log_data["user_id"] = user_id[:8] + "..." if len(user_id) > 8 else user_id
    if error_code:
        log_data["error_code"] = error_code
    if error_message:
        log_data["error_message"] = error_message
    if latency_ms is not None:
        log_data["latency_ms"] = round(latency_ms, 2)
    if extra:
        log_data.update(extra)

    # Use appropriate log level based on outcome
    if success:
        logger.info(json.dumps(log_data))
    elif error_code in ("MISSING_AUTH_HEADER", "INVALID_TOKEN_FORMAT"):
        # Client errors - warn level
        logger.warning(json.dumps(log_data))
    else:
        # Security-relevant failures - error level
        logger.error(json.dumps(log_data))


# Public endpoints that don't require authentication
PUBLIC_ENDPOINTS = {"/health", "/health/ready", "/docs", "/redoc", "/openapi.json"}


class AuthenticationMiddleware(BaseHTTPMiddleware):
    """
    Middleware for JWT authentication and company_id validation.

    Validates every request (except public endpoints) has:
    1. Valid JWT token in Authorization header
    2. Required claims: sub, email, company_id, roles
    3. Valid company_id for multi-tenancy isolation

    Adds to request.state:
    - user_id: User ID from JWT sub claim
    - email: User email from JWT email claim
    - company_id: Company ID for multi-tenancy
    - roles: User roles for RBAC
    """

    async def dispatch(self, request: Request, call_next):
        """Process request and validate authentication."""
        start_time = time.time()
        path = request.url.path
        method = request.method

        # Skip authentication for OPTIONS requests (CORS preflight)
        if method == "OPTIONS":
            return await call_next(request)

        # Skip authentication for public endpoints
        if path in PUBLIC_ENDPOINTS:
            return await call_next(request)

        # Extract Authorization header
        auth_header = request.headers.get("Authorization")

        if not auth_header or not auth_header.startswith("Bearer "):
            latency_ms = (time.time() - start_time) * 1000
            _log_auth_event(
                event_type="token_validation",
                success=False,
                path=path,
                method=method,
                error_code="MISSING_AUTH_HEADER",
                error_message="Missing or invalid Authorization header",
                latency_ms=latency_ms,
            )
            return JSONResponse(
                status_code=HTTP_401_UNAUTHORIZED,
                content={"error": "UNAUTHORIZED", "message": "Missing or invalid Authorization header"},
            )

        # Extract token
        token = auth_header.replace("Bearer ", "")

        try:
            # Decode and validate JWT
            payload = decode_jwt(token)

            # Extract required claims
            user_id = payload.get("sub")
            email = payload.get("email")
            company_id = payload.get("company_id")
            roles = payload.get("roles", [])

            # Validate required claims
            if not all([user_id, email, company_id]):
                latency_ms = (time.time() - start_time) * 1000
                _log_auth_event(
                    event_type="token_validation",
                    success=False,
                    path=path,
                    method=method,
                    error_code="MISSING_CLAIMS",
                    error_message="JWT missing required claims",
                    latency_ms=latency_ms,
                    extra={
                        "token_prefix": _mask_token(token),
                        "has_sub": bool(user_id),
                        "has_email": bool(email),
                        "has_company_id": bool(company_id),
                    },
                )
                return JSONResponse(
                    status_code=HTTP_401_UNAUTHORIZED,
                    content={"error": "INVALID_TOKEN", "message": "JWT missing required claims"},
                )

            # Validate company_id format (multi-tenancy)
            if not validate_company_id(company_id):
                latency_ms = (time.time() - start_time) * 1000
                _log_auth_event(
                    event_type="company_validation",
                    success=False,
                    path=path,
                    method=method,
                    company_id=company_id,
                    user_id=user_id,
                    error_code="INVALID_COMPANY_ID",
                    error_message="Invalid company_id format",
                    latency_ms=latency_ms,
                )
                return JSONResponse(
                    status_code=HTTP_403_FORBIDDEN, content={"error": "FORBIDDEN", "message": "Invalid company_id"}
                )

            # Store auth context in request state
            request.state.user_id = user_id
            request.state.email = email
            request.state.company_id = company_id
            request.state.roles = roles
            request.state.is_admin = "admin" in roles

            # Log successful authentication
            latency_ms = (time.time() - start_time) * 1000
            _log_auth_event(
                event_type="token_validation",
                success=True,
                path=path,
                method=method,
                company_id=company_id,
                user_id=user_id,
                latency_ms=latency_ms,
                extra={"is_admin": request.state.is_admin},
            )

            # Continue to next middleware/route
            response = await call_next(request)
            return response

        except AuthenticationError as e:
            latency_ms = (time.time() - start_time) * 1000
            _log_auth_event(
                event_type="token_validation",
                success=False,
                path=path,
                method=method,
                error_code="AUTHENTICATION_FAILED",
                error_message=str(e),
                latency_ms=latency_ms,
                extra={"token_prefix": _mask_token(token)},
            )
            return JSONResponse(
                status_code=HTTP_401_UNAUTHORIZED, content={"error": "AUTHENTICATION_FAILED", "message": "Authentication failed"}
            )

        except ForbiddenError as e:
            latency_ms = (time.time() - start_time) * 1000
            _log_auth_event(
                event_type="authorization",
                success=False,
                path=path,
                method=method,
                error_code="FORBIDDEN",
                error_message=str(e),
                latency_ms=latency_ms,
            )
            return JSONResponse(status_code=HTTP_403_FORBIDDEN, content={"error": "FORBIDDEN", "message": "Access denied"})

        except Exception as e:
            latency_ms = (time.time() - start_time) * 1000
            _log_auth_event(
                event_type="token_validation",
                success=False,
                path=path,
                method=method,
                error_code="INTERNAL_ERROR",
                error_message=str(e),
                latency_ms=latency_ms,
            )
            logger.exception(f"Unexpected error in authentication middleware: {e}")
            return JSONResponse(
                status_code=HTTP_500_INTERNAL_SERVER_ERROR,
                content={"error": "INTERNAL_ERROR", "message": "Authentication service unavailable"},
            )


def require_admin(request: Request) -> None:
    """
    Dependency to require admin role.

    Usage in routes:
        @router.get("/admin-only", dependencies=[Depends(require_admin)])
        def admin_endpoint():
            ...

    Raises:
        ForbiddenError: If user doesn't have admin role
    """
    if not getattr(request.state, "is_admin", False):
        raise ForbiddenError("Admin role required")


def get_current_user_id(request: Request) -> str:
    """Get current user ID from request state."""
    return request.state.user_id


def get_current_company_id(request: Request) -> str:
    """Get current company ID from request state."""
    return request.state.company_id


def get_current_user_email(request: Request) -> str:
    """Get current user email from request state."""
    return request.state.email
