"""
Settings API Routes

Company and Project settings endpoints.

Endpoints:
- GET    /v1/settings/company/{id}      - Get company settings
- POST   /v1/settings/company           - Create company settings (admin only)
- PUT    /v1/settings/company/{id}      - Update company settings (admin only)
- GET    /v1/settings/project/{id}      - Get project settings
- POST   /v1/settings/project           - Create project settings (project owner only)
- PUT    /v1/settings/project/{id}      - Update project settings (project owner only)

Configuration Management
"""

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from src.api.dependencies import get_current_user, require_admin
from src.models.company_settings import CompanySettings
from src.models.project_settings import ProjectSettings
from src.repositories.settings_repo import CompanySettingsRepository, ProjectSettingsRepository
from src.services.config_service import ConfigService
from src.utils.exceptions import ConflictError, ForbiddenError, NotFoundError

router = APIRouter(prefix="/v1/settings", tags=["settings"])


# Dependencies
def get_company_settings_repo() -> CompanySettingsRepository:
    """Get CompanySettingsRepository instance."""
    return CompanySettingsRepository()


def get_project_settings_repo() -> ProjectSettingsRepository:
    """Get ProjectSettingsRepository instance."""
    return ProjectSettingsRepository()


def get_config_service(
    company_repo: CompanySettingsRepository = Depends(get_company_settings_repo),
    project_repo: ProjectSettingsRepository = Depends(get_project_settings_repo),
) -> ConfigService:
    """Get ConfigService instance."""
    return ConfigService(company_repo, project_repo)


# Company Settings Endpoints


@router.get("/company/{company_id}", response_model=dict[str, Any])
async def get_company_settings(
    company_id: str,
    current_user: dict = Depends(get_current_user),
    repo: CompanySettingsRepository = Depends(get_company_settings_repo),
):
    """
    Get company settings by ID.

    Args:
        company_id: Company ID
        current_user: Authenticated user (from JWT)
        repo: CompanySettingsRepository

    Returns:
        CompanySettings as dict

    Raises:
        404: Company settings not found
        403: User not authorized for this company
    """
    # Multi-tenancy: Verify user belongs to company
    if current_user["company_id"] != company_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to company settings")

    try:
        settings = repo.get(company_id)
        return settings.model_dump(by_alias=True)
    except NotFoundError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Company settings for {company_id} not found"
        ) from e


@router.post("/company", response_model=dict[str, Any], status_code=status.HTTP_201_CREATED)
async def create_company_settings(
    settings_data: dict[str, Any],
    current_user: dict = Depends(require_admin),
    repo: CompanySettingsRepository = Depends(get_company_settings_repo),
):
    """
    Create company settings.

    Requires admin role.

    Args:
        settings_data: CompanySettings data
        current_user: Authenticated admin user
        repo: CompanySettingsRepository

    Returns:
        Created CompanySettings

    Raises:
        409: Company settings already exist
        403: User not admin
    """
    # Add timestamps
    now = datetime.now(UTC).isoformat()
    settings_data["createdAt"] = now
    settings_data["updatedAt"] = now

    # Ensure company_id matches user's company
    settings_data["companyId"] = current_user["company_id"]

    try:
        settings = CompanySettings(**settings_data)
        created = repo.create(settings)
        return created.model_dump(by_alias=True)
    except ConflictError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Company settings already exist") from e


@router.put("/company/{company_id}", response_model=dict[str, Any])
async def update_company_settings(
    company_id: str,
    updates: dict[str, Any],
    current_user: dict = Depends(require_admin),
    repo: CompanySettingsRepository = Depends(get_company_settings_repo),
):
    """
    Update company settings.

    Requires admin role.

    Args:
        company_id: Company ID
        updates: Fields to update
        current_user: Authenticated admin user
        repo: CompanySettingsRepository

    Returns:
        Updated CompanySettings

    Raises:
        404: Company settings not found
        403: User not admin or not from this company
    """
    # Multi-tenancy: Verify user belongs to company
    if current_user["company_id"] != company_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to company settings")

    try:
        # Parse escalation_policy if present
        if "defaultEscalationPolicy" in updates:
            from src.models.escalation_policy import EscalationPolicy

            updates["default_escalation_policy"] = EscalationPolicy(**updates["defaultEscalationPolicy"])
            del updates["defaultEscalationPolicy"]

        updated = repo.update(company_id, updates)
        return updated.model_dump(by_alias=True)
    except NotFoundError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Company settings for {company_id} not found"
        ) from e


# Project Settings Endpoints


@router.get("/project/{project_id}", response_model=dict[str, Any])
async def get_project_settings(
    project_id: str,
    current_user: dict = Depends(get_current_user),
    repo: ProjectSettingsRepository = Depends(get_project_settings_repo),
):
    """
    Get project settings by ID.

    Args:
        project_id: Project ID
        current_user: Authenticated user
        repo: ProjectSettingsRepository

    Returns:
        ProjectSettings as dict or 404

    Raises:
        404: Project settings not found
        403: User not authorized for this project
    """
    company_id = current_user["company_id"]

    try:
        settings = repo.get(project_id, company_id)
        if not settings:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=f"Project settings for {project_id} not found"
            )
        return settings.model_dump(by_alias=True)
    except ForbiddenError as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to project settings") from e


@router.post("/project", response_model=dict[str, Any], status_code=status.HTTP_201_CREATED)
async def create_project_settings(
    settings_data: dict[str, Any],
    current_user: dict = Depends(get_current_user),
    repo: ProjectSettingsRepository = Depends(get_project_settings_repo),
):
    """
    Create project settings.

    Requires project owner role.

    Args:
        settings_data: ProjectSettings data
        current_user: Authenticated user
        repo: ProjectSettingsRepository

    Returns:
        Created ProjectSettings

    Raises:
        409: Project settings already exist
    """
    # Add timestamps and company_id
    now = datetime.now(UTC).isoformat()
    settings_data["createdAt"] = now
    settings_data["updatedAt"] = now
    settings_data["companyId"] = current_user["company_id"]
    settings_data["createdBy"] = current_user["sub"]

    # TODO: Verify user is project owner (check project ownership in database)

    try:
        settings = ProjectSettings(**settings_data)
        created = repo.create(settings)
        return created.model_dump(by_alias=True)
    except ConflictError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Project settings already exist") from e


@router.put("/project/{project_id}", response_model=dict[str, Any])
async def update_project_settings(
    project_id: str,
    updates: dict[str, Any],
    current_user: dict = Depends(get_current_user),
    repo: ProjectSettingsRepository = Depends(get_project_settings_repo),
):
    """
    Update project settings.

    Requires project owner role.

    Args:
        project_id: Project ID
        updates: Fields to update
        current_user: Authenticated user
        repo: ProjectSettingsRepository

    Returns:
        Updated ProjectSettings

    Raises:
        404: Project settings not found
        403: User not project owner
    """
    company_id = current_user["company_id"]

    # TODO: Verify user is project owner

    # Add updated_by
    updates["updated_by"] = current_user["sub"]

    try:
        # Parse escalation_policy if present
        if "escalationPolicy" in updates:
            from src.models.escalation_policy import EscalationPolicy

            updates["escalation_policy"] = EscalationPolicy(**updates["escalationPolicy"])
            del updates["escalationPolicy"]

        updated = repo.update(project_id, company_id, updates)
        return updated.model_dump(by_alias=True)
    except NotFoundError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project settings for {project_id} not found or access denied",
        ) from e
