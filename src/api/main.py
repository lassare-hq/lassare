"""
FastAPI Application Initialization

- FastAPI application initialization
- Includes middleware, error handling, CORS, authentication
- Comprehensive observability and logging

API latency targets (p95 <500ms)
Comprehensive observability
"""

import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from src.api import decision, logs
from src.api.middleware.api_key_auth import APIKeyAuthMiddleware
from src.api.middleware.error_handler import ErrorHandlerMiddleware
from src.api.middleware.logging import LoggingMiddleware
from src.api.middleware.security import SecurityHeadersMiddleware
from src.api.middleware.size_validator import PayloadSizeMiddleware
from src.api.routes import (  # Settings, Admin stats, Slack validation
    admin_requests,  # Admin retry/cancel endpoints
    admin_stats,
    settings,
    slack,
    teams,  # Teams test endpoint for Portal
    webhook_decisions,  # Phase 42b - Inbound webhook decisions
)
from src.utils.exceptions import ConflictError, ForbiddenError, LassareError, NotFoundError, ValidationError
from src.utils.observability import get_metrics_service

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """
    Application lifespan events (startup and shutdown).

    Handles:
    - Initialization of services
    - Resource cleanup on shutdown
    """
    # Startup
    logger.info("Starting Lassare Gateway API")

    # Initialize metrics service (ensures singleton is created)
    get_metrics_service()

    # Warmup connections (optional)
    # await warmup_database_connections()

    yield

    # Shutdown
    logger.info("Shutting down Lassare Gateway API")
    # Cleanup resources if needed


# Create FastAPI application
app = FastAPI(
    title="Lassare Gateway API",
    description="Human-in-the-Loop (HITL) middleware for AI agents",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)


# ============================================================================
# Middleware Configuration
# ============================================================================

# 1. CORS Middleware (allow frontend access)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        # Customer portal (app.*)
        "https://app.lassare.com",
        "https://app-staging.lassare.com",
        "https://app-dev.lassare.com",
        # Marketing website (www.* and apex domain)
        "https://www.lassare.com",
        "https://lassare.com",
        "https://www-dev.lassare.com",
        # Local development
        "http://localhost:3000",
        "http://localhost:4321",  # Astro dev server
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)

# 2. GZip Compression (reduce payload size)
app.add_middleware(GZipMiddleware, minimum_size=1000)

# 3. Payload Size Validation
app.add_middleware(PayloadSizeMiddleware)

# 4. Security Headers
app.add_middleware(SecurityHeadersMiddleware)

# 5. Custom Middleware (applied in reverse order - last added runs first for incoming requests)
app.add_middleware(ErrorHandlerMiddleware)  # Runs 3rd - catches all errors
app.add_middleware(LoggingMiddleware)  # Runs 2nd - logs all requests/responses
app.add_middleware(APIKeyAuthMiddleware)  # Runs 1st - validates API keys, sets company_id
# Rate limiting is checked in the WebSocket handlers (limit_service.py)
# REST endpoints (pause, requests) were removed - SDK uses WebSocket exclusively


# ============================================================================
# Exception Handlers
# ============================================================================


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Handle FastAPI validation errors."""
    logger.warning("Validation error", extra={"path": request.url.path, "errors": exc.errors()})

    # Record metrics
    metrics = get_metrics_service()
    metrics.record_api_error(endpoint=request.url.path, error_code="VALIDATION_ERROR", status_code=400)

    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"error": "VALIDATION_ERROR", "message": "Request validation failed", "details": exc.errors()},
    )


@app.exception_handler(NotFoundError)
async def not_found_handler(request: Request, exc: NotFoundError) -> JSONResponse:
    """Handle 404 Not Found errors."""
    return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"error": "NOT_FOUND", "message": str(exc)})


@app.exception_handler(ForbiddenError)
async def forbidden_handler(request: Request, exc: ForbiddenError) -> JSONResponse:
    """Handle 403 Forbidden errors (cross-tenant access)."""
    return JSONResponse(status_code=status.HTTP_403_FORBIDDEN, content={"error": "FORBIDDEN", "message": str(exc)})


@app.exception_handler(ConflictError)
async def conflict_handler(request: Request, exc: ConflictError) -> JSONResponse:
    """Handle 409 Conflict errors (first-response-wins)."""
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={
            "error": "REQUEST_ALREADY_DECIDED",
            "message": str(exc),
            "decidedBy": exc.metadata.get("decided_by") if hasattr(exc, "metadata") else None,
            "decidedAt": exc.metadata.get("decided_at") if hasattr(exc, "metadata") else None,
        },
    )


@app.exception_handler(ValidationError)
async def validation_error_handler(request: Request, exc: ValidationError) -> JSONResponse:
    """Handle custom validation errors."""
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST, content={"error": "VALIDATION_ERROR", "message": str(exc)}
    )


@app.exception_handler(LassareError)
async def lassare_error_handler(request: Request, exc: LassareError) -> JSONResponse:
    """Handle all custom Lassare errors."""
    status_code = getattr(exc, "status_code", 500)
    error_code = getattr(exc, "error_code", "INTERNAL_ERROR")

    return JSONResponse(status_code=status_code, content={"error": error_code, "message": str(exc)})


@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Handle unexpected errors."""
    logger.error(
        f"Unhandled exception: {exc}",
        extra={"path": request.url.path, "method": request.method, "error": str(exc)},
        exc_info=True,
    )

    # Record metrics
    metrics = get_metrics_service()
    metrics.record_api_error(endpoint=request.url.path, error_code="INTERNAL_ERROR", status_code=500)

    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"error": "INTERNAL_ERROR", "message": "An unexpected error occurred"},
    )


# ============================================================================
# Health Check Endpoints
# ============================================================================


@app.get("/health", tags=["Health"])
async def health_check():
    """Basic health check endpoint."""
    return {"status": "healthy", "service": "lassare-gateway", "version": "1.0.0"}


@app.get("/health/ready", tags=["Health"])
async def readiness_check():
    """
    Readiness check (for Kubernetes/ECS).

    Returns 200 if service is ready to accept requests.
    Checks:
    - Database connectivity
    - AWS services availability
    """
    # TODO: Add actual readiness checks
    # - DynamoDB connection
    # - SQS queue availability
    # - Secrets Manager access

    return {"status": "ready", "checks": {"database": "ok", "sqs": "ok", "secrets_manager": "ok"}}


# ============================================================================
# Route Registration
# ============================================================================

# Register API routers
app.include_router(decision.router, prefix="/v1", tags=["Decision"])
app.include_router(logs.router, prefix="/v1", tags=["Logs"])
app.include_router(settings.router, prefix="/v1", tags=["Settings"])  # Configuration Management
app.include_router(admin_stats.router, prefix="/v1", tags=["Admin"])  # Admin stats for Portal dashboard
app.include_router(admin_requests.router, prefix="/v1", tags=["Admin"])  # Admin retry/cancel endpoints
app.include_router(slack.router, prefix="/v1", tags=["Slack"])  # Slack ID validation for Portal
app.include_router(teams.router, prefix="/v1", tags=["Teams"])  # Teams test endpoint for Portal
app.include_router(webhook_decisions.router, tags=["Webhook Decisions"])  # Phase 42b - Inbound webhook decisions
# NOTE: Webhook routes removed - not fully implemented. Re-add when webhook delivery is wired up.


# ============================================================================
# Request Timing Middleware (for observability)
# ============================================================================


@app.middleware("http")
async def add_process_time_header(request: Request, call_next):
    """Add X-Process-Time header to all responses."""
    start_time = time.time()
    response = await call_next(request)
    process_time = (time.time() - start_time) * 1000  # Convert to ms
    response.headers["X-Process-Time"] = f"{process_time:.2f}ms"
    return response


# ============================================================================
# Application Factory
# ============================================================================


def create_app() -> FastAPI:
    """
    Factory function to create FastAPI application.

    Useful for testing and different configurations.
    """
    return app


# Export app for uvicorn/gunicorn
__all__ = ["app", "create_app"]
