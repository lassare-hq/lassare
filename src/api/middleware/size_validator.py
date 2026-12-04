"""
Payload Size Validator Middleware

- PayloadSizeValidator middleware
- Enforces payload size limits per endpoint
- Returns HTTP 413 Payload Too Large if exceeded

Request/response size limits
- POST /v1/pause: Max 256KB request body
- POST /v1/decision: Max 50KB request body
- API Gateway maximum: 10MB total request size (AWS limit)
- context_payload: Max 100KB (validated at application level)
"""

import logging

from fastapi import Request, Response, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from src.utils.observability import get_metrics_service

logger = logging.getLogger(__name__)


# Size limits per endpoint (in bytes)
# Supports exact matches and prefix patterns
ENDPOINT_SIZE_LIMITS: dict[str, int] = {
    "/v1/pause": 256 * 1024,  # 256KB
    "/v1/decision": 50 * 1024,  # 50KB
    "/v1/requests/": 50 * 1024,  # 50KB for decision endpoints (pattern match)
    "/v1/webhooks/register": 10 * 1024,  # 10KB
}

# Default limit for all other endpoints
DEFAULT_LIMIT = 1024 * 1024  # 1MB


class PayloadSizeMiddleware(BaseHTTPMiddleware):
    """
    Middleware for enforcing payload size limits.

    Checks Content-Length header before parsing body to prevent
    memory exhaustion from large payloads.
    """

    def __init__(self, app):
        """Initialize payload size middleware."""
        super().__init__(app)
        self.metrics = get_metrics_service()

    async def dispatch(self, request: Request, call_next) -> Response:
        """
        Check payload size and reject if too large.

        Returns:
            Response or HTTP 413 Payload Too Large
        """
        # Only check POST/PUT/PATCH requests
        if request.method not in ["POST", "PUT", "PATCH"]:
            return await call_next(request)

        # Get Content-Length header
        content_length = request.headers.get("Content-Length")

        if not content_length:
            # No Content-Length header - proceed but may fail at parse time
            return await call_next(request)

        try:
            payload_size = int(content_length)
        except ValueError:
            logger.warning(
                "Invalid Content-Length header", extra={"path": request.url.path, "content_length": content_length}
            )
            return await call_next(request)

        # Get size limit for this endpoint
        # Try exact match first, then prefix match
        size_limit = ENDPOINT_SIZE_LIMITS.get(request.url.path, None)
        if size_limit is None:
            # Try prefix match
            for pattern, limit in ENDPOINT_SIZE_LIMITS.items():
                if request.url.path.startswith(pattern):
                    size_limit = limit
                    break
        if size_limit is None:
            size_limit = DEFAULT_LIMIT

        # Check if payload exceeds limit
        if payload_size > size_limit:
            logger.warning(
                "Payload size exceeds limit",
                extra={
                    "path": request.url.path,
                    "payload_size": payload_size,
                    "size_limit": size_limit,
                    "company_id": getattr(request.state, "company_id", None),
                },
            )

            # Emit metrics
            company_id = getattr(request.state, "company_id", "unknown")
            self.metrics.record_api_error(
                endpoint=request.url.path, error_code="PAYLOAD_TOO_LARGE", status_code=413, company_id=company_id
            )

            self.metrics.record_request_size(endpoint=request.url.path, size_bytes=payload_size)

            return JSONResponse(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                content={
                    "error": "PAYLOAD_TOO_LARGE",
                    "message": f"Request payload exceeds {size_limit} bytes limit",
                    "payload_size": payload_size,
                    "size_limit": size_limit,
                },
            )

        # Payload size OK - record metric and proceed
        self.metrics.record_request_size(endpoint=request.url.path, size_bytes=payload_size)

        return await call_next(request)

    @staticmethod
    def validate_nested_field_sizes(payload: dict, max_depth: int = 10) -> tuple[bool, list]:
        """
        Validate nested field sizes and depth.

        Args:
            payload: Request payload to validate
            max_depth: Maximum nesting depth allowed

        Returns:
            Tuple of (is_valid, errors)
        """
        errors = []

        def check_depth(obj, current_depth=0, path=""):
            if current_depth > max_depth:
                errors.append(
                    {
                        "field": path or "root",
                        "error": f"Nesting depth exceeds maximum of {max_depth}",
                        "depth": current_depth,
                    }
                )
                return

            if isinstance(obj, dict):
                for key, value in obj.items():
                    check_depth(value, current_depth + 1, f"{path}.{key}" if path else key)
            elif isinstance(obj, list):
                for idx, item in enumerate(obj):
                    check_depth(item, current_depth + 1, f"{path}[{idx}]")

        check_depth(payload)
        return len(errors) == 0, errors

    @staticmethod
    def validate_dynamodb_item_size(item: dict) -> tuple[bool, int]:
        """
        Validate item fits within DynamoDB's 400KB limit.

        Args:
            item: DynamoDB item to validate

        Returns:
            Tuple of (is_valid, item_size_bytes)
        """
        import json
        import sys

        # Calculate item size (rough estimate)
        item_json = json.dumps(item, default=str)
        item_size = sys.getsizeof(item_json)

        # DynamoDB hard limit is 400KB
        DYNAMODB_LIMIT = 400 * 1024

        return item_size <= DYNAMODB_LIMIT, item_size
