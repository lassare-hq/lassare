"""
API Key Authentication Middleware for Gateway

Validates API keys on ALL Gateway endpoints:
- POST /v1/pause
- POST /v1/decision
- POST /v1/requests
- GET /v1/requests/:id
- GET /v1/requests (list)

Integration with Portal (Feature 002):
- Queries Portal's DynamoDB table (lassare-portal-{env})
- Extracts company_id for rate limiting
- Validates environment access

IAM Requirements:
- Gateway Lambda needs read access to lassare-portal-{env} table:
  - dynamodb:GetItem
  - dynamodb:Query on GSI1
"""

import logging
import os

from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBearer
from starlette.middleware.base import BaseHTTPMiddleware

from src.shared.api_key_validation import ValidatedAPIKey, extract_and_validate_api_key

logger = logging.getLogger(__name__)

# Get current environment
ENVIRONMENT = os.getenv("ENVIRONMENT", "dev")

# Security scheme for OpenAPI docs
api_key_scheme = HTTPBearer(scheme_name="API Key", description="API key in format: Bearer lsk_{environment}_{key}")


class APIKeyAuthMiddleware(BaseHTTPMiddleware):
    """
    Middleware to validate API keys on all Gateway requests.

    Endpoints requiring API key authentication:
    - POST /v1/pause
    - POST /v1/decision
    - POST /v1/requests
    - GET /v1/requests/:id
    - GET /v1/requests (list)

    Exempted endpoints:
    - GET /health (health check)
    - GET /docs, /redoc, /openapi.json (API documentation)
    """

    async def dispatch(self, request: Request, call_next):
        """
        Validate API key before processing request.

        Args:
            request: Incoming FastAPI request
            call_next: Next middleware or route handler

        Returns:
            Response from downstream handler

        Raises:
            HTTPException 401: If API key is missing or invalid
            HTTPException 403: If API key doesn't have access to environment
        """
        # Skip authentication for OPTIONS requests (CORS preflight)
        if request.method == "OPTIONS":
            return await call_next(request)

        # Skip authentication for health check, docs, and internal endpoints
        # /v1/slack/validate is called by Portal for Slack ID validation (no customer API key)
        # /v1/decision uses JWT tokens from email approval links, not API keys
        # /v1/webhooks/decisions/* uses HMAC signature verification, not API keys
        # /v1/admin/* uses Cognito JWT auth (admin_stats, admin_requests)
        # Note: Slack interactive events go directly to Lambda Function URL, not through this API
        exempt_paths = ["/health", "/docs", "/redoc", "/openapi.json", "/v1/slack/validate", "/v1/slack/oauth/callback", "/v1/decision"]
        exempt_prefixes = ["/v1/webhooks/decisions/", "/v1/admin/"]

        if request.url.path in exempt_paths:
            return await call_next(request)

        if any(request.url.path.startswith(prefix) for prefix in exempt_prefixes):
            return await call_next(request)

        # Extract and validate API key (env check deferred to request time against project environment)
        auth_header = request.headers.get("Authorization")
        validated_key = extract_and_validate_api_key(auth_header)

        if not validated_key:
            logger.warning(
                "Unauthorized request: Invalid or missing API key",
                extra={
                    "path": request.url.path,
                    "method": request.method,
                    "client_host": request.client.host if request.client else None,
                },
            )
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content={"error": "UNAUTHORIZED", "message": "Invalid or missing API key"},
                headers={"WWW-Authenticate": "Bearer"},
            )

        # Check if key is expired (defensive check)
        if validated_key.is_expired:
            logger.warning(
                "Unauthorized request: API key expired",
                extra={
                    "key_id": validated_key.key_id,
                    "company_id": validated_key.company_id,
                    "expires_at": validated_key.expires_at.isoformat(),
                },
            )
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content={"error": "UNAUTHORIZED", "message": "API key has expired"},
                headers={"WWW-Authenticate": "Bearer"},
            )

        # Attach validated key to request state for downstream handlers
        request.state.validated_key = validated_key
        request.state.company_id = validated_key.company_id

        logger.info(
            "API key validated for request",
            extra={
                "key_id": validated_key.key_id,
                "company_id": validated_key.company_id,
                "path": request.url.path,
                "method": request.method,
            },
        )

        # Process request
        response = await call_next(request)

        return response


# Dependency for route handlers to access validated key
async def get_validated_key(request: Request) -> ValidatedAPIKey:
    """
    FastAPI dependency to access validated API key.

    Usage in route handlers:
    ```python
    @router.post("/pause")
    async def pause_for_human(
        request: PauseRequest,
        validated_key: ValidatedAPIKey = Depends(get_validated_key)
    ):
        company_id = validated_key.company_id
        # ... rest of handler
    ```

    Args:
        request: FastAPI request (injected by framework)

    Returns:
        ValidatedAPIKey with company_id and metadata

    Raises:
        HTTPException 500: If middleware didn't set validated_key (should never happen)
    """
    validated_key = getattr(request.state, "validated_key", None)

    if not validated_key:
        # This should never happen if middleware is configured correctly
        logger.error("validated_key not found in request state - middleware misconfigured?")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Authentication middleware error")

    return validated_key


# Dependency for route handlers to access company_id directly
async def get_company_id(request: Request) -> str:
    """
    FastAPI dependency to extract company_id from validated API key.

    Usage in route handlers:
    ```python
    @router.post("/pause")
    async def pause_for_human(
        request: PauseRequest,
        company_id: str = Depends(get_company_id)
    ):
        # Use company_id for rate limiting, logging, etc.
    ```

    Args:
        request: FastAPI request (injected by framework)

    Returns:
        Company ID string

    Raises:
        HTTPException 500: If company_id not found in request state
    """
    company_id = getattr(request.state, "company_id", None)

    if not company_id:
        logger.error("company_id not found in request state - middleware misconfigured?")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Authentication middleware error")

    return company_id
