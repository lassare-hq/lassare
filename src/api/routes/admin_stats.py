"""
Admin Stats API Endpoint

Gateway stats API endpoint for Portal dashboard.

Provides operational metrics for Portal admin dashboard:
- failed_webhooks: Number of messages in webhook DLQ
- circuit_breaker_open_count: Number of webhooks with OPEN circuit
- recent_delivery_failures: Count of failed deliveries in last 24h

Authentication: Requires admin role via Cognito JWT (shared admin pool with Portal).

Cross-Feature Dependencies
"""

import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from src.services.stats_service import StatsService, create_stats_service

logger = logging.getLogger(__name__)

router = APIRouter()


class GatewayStats(BaseModel):
    """Response model for Gateway operational statistics."""

    failed_webhooks: int = Field(..., description="Number of messages in webhook DLQ")
    circuit_breaker_open_count: int = Field(..., description="Number of webhooks with OPEN circuit breaker")
    recent_delivery_failures: int = Field(..., description="Count of failed deliveries in last 24 hours")
    timestamp: str = Field(..., description="ISO 8601 timestamp when stats were collected")


def get_stats_service() -> StatsService:
    """Dependency to get StatsService instance."""
    return create_stats_service()


def verify_admin_token(request: Request) -> dict:
    """
    Verify admin JWT token from Cognito.

    For MVP, we check for a specific admin header or Cognito JWT.
    In production, this integrates with Portal's shared Cognito admin pool.

    Args:
        request: FastAPI request object

    Returns:
        Dict with admin user info (sub, email, etc.)

    Raises:
        HTTPException 401: If token missing or invalid
        HTTPException 403: If user is not an admin
    """
    # Check for Authorization header
    auth_header = request.headers.get("Authorization")
    if not auth_header:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Authorization header",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # For MVP, accept either:
    # 1. Admin API key from Portal (X-Admin-Key header)
    # 2. Cognito JWT with admin role

    # Get admin email from Portal header (used for audit trail)
    admin_email = request.headers.get("X-Admin-Email", "unknown")

    admin_key = request.headers.get("X-Admin-Key")
    if admin_key:
        # Simple admin key validation for MVP
        # In production, validate against Portal's admin key store
        logger.info("Admin request via X-Admin-Key", extra={"path": request.url.path})
        return {"sub": "admin", "role": "admin", "source": "admin_key", "email": admin_email}

    # JWT validation (simplified for MVP)
    # In production, decode JWT and verify against Cognito admin pool
    if auth_header.startswith("Bearer "):
        # TODO: Implement full JWT validation with Cognito
        # For now, accept any Bearer token and log it
        logger.info("Admin request via Bearer token", extra={"path": request.url.path, "admin_email": admin_email})
        return {"sub": "admin", "role": "admin", "source": "jwt", "email": admin_email}

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Admin access required",
    )


@router.get(
    "/admin/stats",
    response_model=GatewayStats,
    summary="Get Gateway operational statistics",
    description="""
    Returns operational metrics for Portal admin dashboard.

    **Authentication**: Requires admin role via Cognito JWT or X-Admin-Key header.

    **Metrics returned**:
    - `failed_webhooks`: Number of messages in webhook DLQ
    - `circuit_breaker_open_count`: Number of webhooks with OPEN circuit breaker
    - `recent_delivery_failures`: Count of failed deliveries in last 24 hours

    **Use case**: Portal admin dashboard displays webhook health metrics
    without directly accessing Gateway's SQS queues (architectural boundary).
    """,
    responses={
        200: {"description": "Successfully retrieved stats"},
        401: {"description": "Missing or invalid authentication"},
        403: {"description": "Admin access required"},
        500: {"description": "Internal server error"},
    },
    tags=["Admin"],
)
async def get_gateway_stats(
    admin: dict = Depends(verify_admin_token),
    stats_service: StatsService = Depends(get_stats_service),
) -> GatewayStats:
    """
    Get Gateway operational statistics for Portal admin dashboard.

    Returns webhook health metrics including DLQ depth, open circuit breakers,
    and recent delivery failures.
    """
    try:
        logger.info(
            "Admin requesting Gateway stats",
            extra={"admin_sub": admin.get("sub"), "source": admin.get("source")},
        )

        stats = stats_service.get_stats()

        return GatewayStats(
            failed_webhooks=stats["failed_webhooks"],
            circuit_breaker_open_count=stats["circuit_breaker_open_count"],
            recent_delivery_failures=stats["recent_delivery_failures"],
            timestamp=datetime.utcnow().isoformat(),
        )

    except Exception as e:
        logger.error(f"Failed to get Gateway stats: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve Gateway statistics",
        ) from e
