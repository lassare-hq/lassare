from portal.backend.src.api.dependencies import get_current_user

"""
Environment Management Endpoints

REST API for Environment operations.

Endpoints:
- GET /environments: List all environments for company

Authorization: Requires JWT auth (enforced by middleware)
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from portal.backend.src.repositories.environment_repository import EnvironmentRepository
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/environments", tags=["Environments"])

# Initialize repository
environment_repo = EnvironmentRepository()


# ============================================================================
# Helper: Get Current User (TODO: Replace with actual JWT middleware)
# ============================================================================





# ============================================================================
# Response Models
# ============================================================================


class EnvironmentResponse(BaseModel):
    """Environment response model"""

    model_config = {"populate_by_name": True}

    environment_id: str = Field(..., alias="environmentId", description="Environment ID")
    company_id: str = Field(..., alias="companyId", description="Company ID")
    environment_name: str = Field(..., alias="environmentName", description="Display name")
    created_at: str = Field(..., alias="createdAt", description="Creation timestamp")
    updated_at: str = Field(..., alias="updatedAt", description="Last update timestamp")
    config: dict = Field(default_factory=dict, description="Environment-specific configuration")


class EnvironmentListResponse(BaseModel):
    """Response with list of environments"""

    model_config = {"populate_by_name": True}

    environments: list[EnvironmentResponse] = Field(..., description="List of environments")
    total: int = Field(..., description="Total count")


# ============================================================================
# GET /environments (List)
# ============================================================================


@router.get("", response_model=EnvironmentListResponse)
async def list_environments(current_user: dict = Depends(get_current_user)) -> EnvironmentListResponse:
    """
    List all environments for company.

    Returns all environments (typically "staging" and "production") for the
    authenticated user's company.

    Args:
        current_user: Current user from JWT

    Returns:
        List of environments with configuration

    Raises:
        500 Internal Server Error: Database error
    """
    try:
        # Get environments for company
        environments = environment_repo.list_by_company(current_user["company_id"])

        # Convert to response models
        items = [
            EnvironmentResponse(
                environment_id=env.environment_id,
                company_id=env.company_id,
                environment_name=env.environment_name,
                created_at=env.created_at,
                updated_at=env.updated_at,
                config=env.config,
            )
            for env in environments
        ]

        logger.info(
            f"Listed {len(items)} environments",
            extra={"company_id": current_user["company_id"], "count": len(items)}
        )

        return EnvironmentListResponse(environments=items, total=len(items))

    except Exception as e:
        logger.error(f"Failed to list environments: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to list environments: {e}"
        )
