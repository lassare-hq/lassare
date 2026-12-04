"""
FastAPI Main Application

Implements the Customer Portal API with:
- Authentication endpoints
- API Key management
- Request management (future)
- User management (future)
- Company settings (future)

Integration:
- AWS Cognito for authentication
- DynamoDB for data storage
- CloudWatch for logging and metrics
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from mangum import Mangum
from portal.backend.src.api import (
    activity,
    admin,
    admin_auth,
    api_keys,
    approvers,
    audit,
    auth,
    channel_config,
    companies,
    dashboard,
    developer_setup,
    email_settings,
    environments,
    integrations,
    internal,
    notifications,
    policies,
    projects,
    public,
    requests,
    team,
    test_channels,
    usage,
    users,
    webhooks,
)
from portal.backend.src.api.middleware.error_handlers import register_error_handlers
from portal.backend.src.api.middleware.logging import LoggingMiddleware
from portal.backend.src.config import get_portal_settings
from portal.backend.src.utils.logging_config import setup_lambda_logging

# Initialize settings
settings = get_portal_settings()

# Setup logging
logger = setup_lambda_logging()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator:
    """
    Application lifespan manager.

    Runs on startup and shutdown.
    """
    # Startup
    logger.info(
        "Starting Customer Portal API",
        extra={
            "environment": settings.environment,
            "log_level": settings.log_level,
        },
    )

    yield

    # Shutdown
    logger.info("Shutting down Customer Portal API")


# Create FastAPI app
app = FastAPI(
    title="Lassare Customer Portal API",
    description="API for managing Lassare integrations",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Logging middleware
app.add_middleware(LoggingMiddleware)

# Register structured error handlers
# All exceptions are now converted to standardized ErrorResponse format
# with error codes, messages, details, and documentation URLs
register_error_handlers(app)


# Health check endpoint
@app.get("/health", tags=["Health"])
async def health_check():
    """
    Health check endpoint for load balancers and monitoring.

    Returns:
        Status and version information
    """
    return {
        "status": "healthy",
        "version": "1.0.0",
        "environment": settings.environment,
    }


@app.get("/health/ready", tags=["Health"])
async def readiness_check():
    """
    Readiness check — verifies DynamoDB connectivity.

    Returns 200 if service is ready, 503 if dependencies unavailable.
    """
    import boto3

    checks = {}
    try:
        dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        table = dynamodb.Table(settings.portal_table_name)
        table.table_status  # noqa: B018 - triggers DescribeTable call
        checks["dynamodb"] = "ok"
    except Exception:
        checks["dynamodb"] = "error"

    all_ok = all(v == "ok" for v in checks.values())
    from fastapi.responses import JSONResponse

    return JSONResponse(
        status_code=200 if all_ok else 503,
        content={"status": "ready" if all_ok else "degraded", "checks": checks},
    )


# Include routers
app.include_router(audit.router, prefix="/v1")
app.include_router(auth.router, prefix="/v1")
app.include_router(api_keys.router, prefix="/v1")
app.include_router(companies.router, prefix="/v1")
app.include_router(environments.router, prefix="/v1")
app.include_router(notifications.router, prefix="/v1")
app.include_router(notifications.notifications_router, prefix="/v1")  # In-app notifications
app.include_router(projects.router, prefix="/v1")
app.include_router(requests.router, prefix="/v1")
app.include_router(webhooks.router, prefix="/v1")
app.include_router(team.router, prefix="/v1")
app.include_router(usage.router, prefix="/v1")
app.include_router(users.router, prefix="/v1")
app.include_router(dashboard.router, prefix="/v1")  # Dashboard stats endpoint
app.include_router(integrations.router, prefix="/v1")
app.include_router(channel_config.router, prefix="/v1")  # Channel configuration
app.include_router(activity.router, prefix="/v1")  # Activity logs
app.include_router(test_channels.router, prefix="/v1")  # Channel test proxies
app.include_router(approvers.router, prefix="/v1")  # Approver Directory management
app.include_router(policies.router, prefix="/v1")  # Policy management
app.include_router(developer_setup.router, prefix="/v1")  # MCP Developer Quick Setup
app.include_router(email_settings.router, prefix="/v1")  # Email Connector

# Admin routers
app.include_router(admin_auth.router, prefix="/v1")
app.include_router(admin.router, prefix="/v1")

# Internal service-to-service endpoints (MCP Lambda validation)
app.include_router(internal.router)

# Public endpoints (no authentication required)
app.include_router(public.router)  # Marketing site demo requests


# AWS Lambda handler (via Mangum)
# Configure Mangum to strip the stage prefix from paths (e.g., /dev, /prod)
lambda_handler = Mangum(app, lifespan="off", api_gateway_base_path=f"/{settings.environment}")


# For local development
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "portal.backend.src.main:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
        log_level=settings.log_level.lower(),
    )
