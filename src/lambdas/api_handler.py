"""
API Gateway Lambda Handler

- API Gateway Lambda handler (integrate FastAPI app with Lambda)
- X-Ray tracing integration for Lambda functions
- Cold start optimization

Responsibilities:
- Wrap FastAPI application for AWS Lambda execution
- Handle API Gateway proxy integration events
- Convert between API Gateway format and FastAPI format
- Manage cold start optimization (lazy initialization)
- X-Ray distributed tracing

Cold Start Optimizations:
- Lazy import of FastAPI app (deferred until first invocation)
- Lazy X-Ray initialization (only if enabled)
- Global handler caching for warm starts
- Minimal module-level imports
"""

import logging
import os

# Configure logging FIRST (minimal overhead)
logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Global variables for warm start reuse
_handler = None
_xray_initialized = False


def _initialize_handler():
    """
    Lazy initialization of FastAPI handler.

    Only runs on first invocation (cold start).
    Subsequent invocations reuse the cached handler (warm start).

    Cold start optimization: Imports are deferred until needed.
    """
    global _handler, _xray_initialized

    if _handler is not None:
        return _handler

    logger.info("Cold start: Initializing Lambda handler")

    # Initialize X-Ray tracing if enabled
    # Only initialize once, skip on warm starts
    if not _xray_initialized and os.environ.get("AWS_XRAY_DAEMON_ADDRESS"):
        from src.utils.observability import initialize_xray_tracing

        initialize_xray_tracing(service_name="Lassare-API")
        _xray_initialized = True
        logger.info("X-Ray tracing initialized")

    # Import FastAPI app (deferred to reduce cold start time)
    # This import triggers loading of all routes, middleware, dependencies
    from mangum import Mangum

    from src.api.main import app

    # Create handler with lifespan disabled for Lambda
    # Mangum handles ASGI <-> Lambda event conversion
    _handler = Mangum(app, lifespan="off")

    logger.info("Lambda handler initialized successfully")
    return _handler


def _get_observability_utils():
    """Lazy import of observability utilities."""
    from src.utils.observability import (
        add_xray_annotation,
        add_xray_metadata,
        record_xray_exception,
    )

    return add_xray_annotation, add_xray_metadata, record_xray_exception


def lambda_handler(event: dict, context: dict) -> dict:
    """
    AWS Lambda handler for API Gateway proxy integration.

    Optimized for cold starts:
    - Lazy initialization on first invocation
    - Reuses handler across warm invocations
    - Conditional X-Ray tracing

    Args:
        event: API Gateway proxy event
        context: Lambda context object

    Returns:
        API Gateway proxy response

    Event Structure:
        {
            "httpMethod": "POST",
            "path": "/v1/pause",
            "headers": {...},
            "body": "{...}",
            "requestContext": {...}
        }

    Response Structure:
        {
            "statusCode": 200,
            "headers": {...},
            "body": "{...}"
        }
    """
    # Lazy initialization: Only loads FastAPI app on first invocation
    handler = _initialize_handler()

    # Extract request context for logging and tracing
    method = event.get("httpMethod", "UNKNOWN")
    path = event.get("path", "/unknown")
    request_id = event.get("requestContext", {}).get("requestId", "unknown")

    logger.info(
        f"API Gateway request: {method} {path}", extra={"method": method, "path": path, "request_id": request_id}
    )

    # Add X-Ray annotations/metadata if X-Ray is enabled
    if _xray_initialized:
        add_xray_annotation, add_xray_metadata, record_xray_exception = _get_observability_utils()

        add_xray_annotation("endpoint", path)
        add_xray_annotation("method", method)
        add_xray_metadata("request_id", request_id, namespace="lassare")
        add_xray_metadata("http_method", method, namespace="lassare")
        add_xray_metadata("path", path, namespace="lassare")

    try:
        # Delegate to Mangum handler
        response = handler(event, context)

        status_code = response.get("statusCode", 500)

        # Add response status to X-Ray
        if _xray_initialized:
            add_xray_annotation, add_xray_metadata, record_xray_exception = _get_observability_utils()
            add_xray_annotation("status_code", status_code)
            if status_code >= 400:
                add_xray_annotation("error", True)

        logger.info(
            f"API Gateway response: {status_code}", extra={"status_code": status_code, "request_id": request_id}
        )

        return response

    except Exception as e:
        # Record exception in X-Ray trace
        if _xray_initialized:
            add_xray_annotation, add_xray_metadata, record_xray_exception = _get_observability_utils()
            record_xray_exception(e)
            add_xray_annotation("error", True)

        logger.error(f"Unhandled error in API Gateway Lambda: {e}", extra={"request_id": request_id}, exc_info=True)

        # Return 500 Internal Server Error
        return {
            "statusCode": 500,
            "headers": {"Content-Type": "application/json"},
            "body": '{"detail": "Internal server error"}',
        }


# Export handler for Lambda
__all__ = ["lambda_handler"]
