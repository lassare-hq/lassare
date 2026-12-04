"""
Settings API Routes

Settings API endpoints with validation middleware.

Provides:
- POST /v1/settings/company - Create company settings
- PUT /v1/settings/company/{company_id} - Update company settings
- POST /v1/settings/project - Create project settings
- GET /v1/settings/project/{project_id} - Get project settings
- PUT /v1/settings/project/{project_id} - Update project settings

Validation:
- CompanySettings validation (timezone, channels, escalation)
- ProjectSettings validation (with company_id reference integrity)
- Returns HTTP 400/404 with structured error response
"""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from src.api.dependencies import get_current_user
from src.models.company_settings import CompanySettings
from src.models.project_settings import ProjectSettings
from src.validators.settings_validator import (
    CompanySettingsValidator,
    ProjectSettingsValidator,
    ValidationErrorDetail,
)

router = APIRouter()


class ValidationErrorResponse(BaseModel):
    """Structured validation error response."""

    model_config = ConfigDict(populate_by_name=True)

    error: str = Field(default="ValidationError")
    message: str
    details: list[ValidationErrorDetail]


class CompanySettingsCreateRequest(BaseModel):
    """Request body for creating company settings."""

    model_config = ConfigDict(populate_by_name=True)

    company_id: str = Field(..., alias="companyId")
    default_channels: list[str] = Field(..., alias="defaultChannels")
    default_timezone: str = Field(..., alias="defaultTimezone")
    default_escalation_policy: dict | None = Field(default=None, alias="defaultEscalationPolicy")
    default_language: str | None = Field(default=None, alias="defaultLanguage")


class CompanySettingsUpdateRequest(BaseModel):
    """Request body for updating company settings (partial updates supported)."""

    model_config = ConfigDict(populate_by_name=True)

    default_channels: list[str] | None = Field(default=None, alias="defaultChannels")
    default_timezone: str | None = Field(default=None, alias="defaultTimezone")
    default_escalation_policy: dict | None = Field(default=None, alias="defaultEscalationPolicy")
    default_language: str | None = Field(default=None, alias="defaultLanguage")


class ProjectSettingsCreateRequest(BaseModel):
    """Request body for creating project settings."""

    model_config = ConfigDict(populate_by_name=True)

    project_id: str = Field(..., alias="projectId")
    company_id: str = Field(..., alias="companyId")
    notification_channels: list[str] | None = Field(default=None, alias="notificationChannels")
    escalation_policy: dict | None = Field(default=None, alias="escalationPolicy")
    timezone: str | None = None


class ProjectSettingsUpdateRequest(BaseModel):
    """Request body for updating project settings (partial updates supported)."""

    model_config = ConfigDict(populate_by_name=True)

    notification_channels: list[str] | None = Field(default=None, alias="notificationChannels")
    escalation_policy: dict | None = Field(default=None, alias="escalationPolicy")
    timezone: str | None = None


@router.post(
    "/settings/company",
    status_code=status.HTTP_201_CREATED,
    response_model=CompanySettings,
    responses={
        400: {"model": ValidationErrorResponse},
        409: {"description": "Company settings already exist"},
        500: {"description": "Internal server error"},
    },
)
async def create_company_settings(
    request: CompanySettingsCreateRequest, current_user: dict[str, Any] = Depends(get_current_user)
) -> CompanySettings:
    """
    Create company settings with validation.

        - company_id format (^[a-z0-9-]{3,50}$)
    - default_timezone (IANA timezone database)
    - default_channels (channel identifier format)
    - default_escalation_policy structure

    Args:
        request: Company settings create request
        current_user: Current authenticated user from JWT

    Returns:
        Created CompanySettings

    Raises:
        HTTPException 400: Validation error with structured details
        HTTPException 409: Company settings already exist
        HTTPException 500: Internal server error
    """
    # TODO: Get company settings repository from dependencies
    # TODO: Check if settings already exist for this company_id

    # Build CompanySettings model (Pydantic will parse escalation_policy)
    from datetime import UTC, datetime

    from src.models.escalation_policy import EscalationPolicy

    escalation_policy = None
    if request.default_escalation_policy:
        escalation_policy = EscalationPolicy(**request.default_escalation_policy)

    settings = CompanySettings(
        company_id=request.company_id,
        default_channels=request.default_channels,
        default_timezone=request.default_timezone,
        default_escalation_policy=escalation_policy,
        default_language=request.default_language,
        created_at=datetime.now(UTC).isoformat(),
        updated_at=datetime.now(UTC).isoformat(),
    )

    # Validate using CompanySettingsValidator
    validation_result = CompanySettingsValidator.validate_create(settings)

    if validation_result.has_errors():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "VALIDATION_ERROR",
                "message": "CompanySettings validation failed",
                "details": [err.model_dump() for err in validation_result.errors],
            },
        )

    # TODO: Save to DynamoDB via repository
    # repository = get_company_settings_repository()
    # created_settings = await repository.create(settings)

    return settings


@router.put(
    "/settings/company/{company_id}",
    status_code=status.HTTP_200_OK,
    response_model=CompanySettings,
    responses={
        400: {"model": ValidationErrorResponse},
        404: {"description": "Company settings not found"},
        500: {"description": "Internal server error"},
    },
)
async def update_company_settings(
    company_id: str, request: CompanySettingsUpdateRequest, current_user: dict[str, Any] = Depends(get_current_user)
) -> CompanySettings:
    """
    Update company settings with validation.

    Validation for partial updates:
    - Immutability: company_id cannot change
    - Only changed fields validated

    Args:
        company_id: Company ID (immutable)
        request: Company settings update request
        current_user: Current authenticated user from JWT

    Returns:
        Updated CompanySettings

    Raises:
        HTTPException 400: Validation error with structured details
        HTTPException 404: Company settings not found
        HTTPException 500: Internal server error
    """
    # TODO: Get existing settings from repository
    # repository = get_company_settings_repository()
    # existing_settings = await repository.get(company_id)
    # if not existing_settings:
    #     raise HTTPException(status_code=404, detail=f"Company settings not found: {company_id}")

    # For now, create a dummy existing settings for validation
    from datetime import UTC, datetime

    from src.models.escalation_policy import EscalationPolicy

    # Build updated settings (merge with existing)
    escalation_policy = None
    if request.default_escalation_policy:
        escalation_policy = EscalationPolicy(**request.default_escalation_policy)

    # Mock existing settings for validation
    existing_settings = CompanySettings(
        company_id=company_id,
        default_channels=["email:admin@example.com"],
        default_timezone="UTC",
        created_at=datetime.now(UTC).isoformat(),
        updated_at=datetime.now(UTC).isoformat(),
    )

    # Build updated settings
    updated_settings = CompanySettings(
        company_id=company_id,
        default_channels=request.default_channels or existing_settings.default_channels,
        default_timezone=request.default_timezone or existing_settings.default_timezone,
        default_escalation_policy=escalation_policy or existing_settings.default_escalation_policy,
        default_language=request.default_language or existing_settings.default_language,
        created_at=existing_settings.created_at,
        updated_at=datetime.now(UTC).isoformat(),
    )

    # Validate using CompanySettingsValidator
    validation_result = CompanySettingsValidator.validate_update(updated_settings, existing_settings)

    if validation_result.has_errors():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "VALIDATION_ERROR",
                "message": "CompanySettings validation failed",
                "details": [err.model_dump() for err in validation_result.errors],
            },
        )

    # TODO: Save to DynamoDB via repository
    # saved_settings = await repository.update(updated_settings)

    return updated_settings


@router.post(
    "/settings/project",
    status_code=status.HTTP_201_CREATED,
    response_model=ProjectSettings,
    responses={
        400: {"model": ValidationErrorResponse},
        404: {"description": "Company not found"},
        409: {"description": "Project settings already exist"},
        500: {"description": "Internal server error"},
    },
)
async def create_project_settings(
    request: ProjectSettingsCreateRequest, current_user: dict[str, Any] = Depends(get_current_user)
) -> ProjectSettings:
    """
    Create project settings with validation.

        - project_id format
    - company_id reference integrity (must exist)
    - notification_channels format (same rules as CompanySettings)
    - escalation_policy structure (same rules as CompanySettings)
    - Allows null/empty overrides (inherits company defaults)

    Args:
        request: Project settings create request
        current_user: Current authenticated user from JWT

    Returns:
        Created ProjectSettings

    Raises:
        HTTPException 400: Validation error with structured details
        HTTPException 404: Company not found
        HTTPException 409: Project settings already exist
        HTTPException 500: Internal server error
    """
    # TODO: Get project settings repository from dependencies
    # TODO: Check if settings already exist for this project_id

    # Build ProjectSettings model
    from datetime import UTC, datetime

    from src.models.escalation_policy import EscalationPolicy

    escalation_policy = None
    if request.escalation_policy:
        escalation_policy = EscalationPolicy(**request.escalation_policy)

    settings = ProjectSettings(
        project_id=request.project_id,
        company_id=request.company_id,
        notification_channels=request.notification_channels,
        escalation_policy=escalation_policy,
        timezone=request.timezone,
        created_at=datetime.now(UTC).isoformat(),
        updated_at=datetime.now(UTC).isoformat(),
    )

    # Company existence check (returns True if company exists)
    def company_exists_check(company_id: str) -> bool:
        # TODO: Query company settings repository
        # repository = get_company_settings_repository()
        # return repository.exists(company_id)
        return True  # Mock for now

    # Validate using ProjectSettingsValidator
    validation_result = ProjectSettingsValidator.validate_create(settings, company_exists_check)

    if validation_result.has_errors():
        # Check if error is company_id not found
        is_company_not_found = any(
            err.field == "company_id" and "not found" in err.error.lower() for err in validation_result.errors
        )

        status_code = status.HTTP_404_NOT_FOUND if is_company_not_found else status.HTTP_400_BAD_REQUEST

        raise HTTPException(
            status_code=status_code,
            detail={
                "error": "VALIDATION_ERROR" if not is_company_not_found else "NOT_FOUND",
                "message": "ProjectSettings validation failed" if not is_company_not_found else "Company not found",
                "details": [err.model_dump() for err in validation_result.errors],
            },
        )

    # TODO: Save to DynamoDB via repository
    # repository = get_project_settings_repository()
    # created_settings = await repository.create(settings)

    return settings


@router.get(
    "/settings/project/{project_id}",
    status_code=status.HTTP_200_OK,
    response_model=ProjectSettings,
    responses={404: {"description": "Project settings not found"}, 500: {"description": "Internal server error"}},
)
async def get_project_settings(
    project_id: str, current_user: dict[str, Any] = Depends(get_current_user)
) -> ProjectSettings:
    """
    Get project settings.

    Args:
        project_id: Project ID
        current_user: Current authenticated user from JWT

    Returns:
        ProjectSettings

    Raises:
        HTTPException 404: Project settings not found
        HTTPException 500: Internal server error
    """
    # TODO: Get from repository
    # repository = get_project_settings_repository()
    # settings = await repository.get(project_id)
    # if not settings:
    #     raise HTTPException(status_code=404, detail=f"Project settings not found: {project_id}")
    # return settings

    # Mock response for now
    from datetime import UTC, datetime

    return ProjectSettings(
        project_id=project_id,
        company_id="comp_example",
        created_at=datetime.now(UTC).isoformat(),
        updated_at=datetime.now(UTC).isoformat(),
    )


@router.put(
    "/settings/project/{project_id}",
    status_code=status.HTTP_200_OK,
    response_model=ProjectSettings,
    responses={
        400: {"model": ValidationErrorResponse},
        404: {"description": "Project settings not found"},
        500: {"description": "Internal server error"},
    },
)
async def update_project_settings(
    project_id: str, request: ProjectSettingsUpdateRequest, current_user: dict[str, Any] = Depends(get_current_user)
) -> ProjectSettings:
    """
    Update project settings with validation.

    Validation for partial updates:
    - Immutability: project_id and company_id cannot change
    - Only changed fields validated

    Args:
        project_id: Project ID (immutable)
        request: Project settings update request
        current_user: Current authenticated user from JWT

    Returns:
        Updated ProjectSettings

    Raises:
        HTTPException 400: Validation error with structured details
        HTTPException 404: Project settings not found
        HTTPException 500: Internal server error
    """
    # TODO: Get existing settings from repository
    # repository = get_project_settings_repository()
    # existing_settings = await repository.get(project_id)
    # if not existing_settings:
    #     raise HTTPException(status_code=404, detail=f"Project settings not found: {project_id}")

    # Mock existing settings for validation
    from datetime import UTC, datetime

    from src.models.escalation_policy import EscalationPolicy

    existing_settings = ProjectSettings(
        project_id=project_id,
        company_id="comp_example",
        created_at=datetime.now(UTC).isoformat(),
        updated_at=datetime.now(UTC).isoformat(),
    )

    # Build updated settings
    escalation_policy = None
    if request.escalation_policy:
        escalation_policy = EscalationPolicy(**request.escalation_policy)

    updated_settings = ProjectSettings(
        project_id=project_id,
        company_id=existing_settings.company_id,
        notification_channels=request.notification_channels
        if request.notification_channels is not None
        else existing_settings.notification_channels,
        escalation_policy=escalation_policy
        if request.escalation_policy is not None
        else existing_settings.escalation_policy,
        timezone=request.timezone if request.timezone is not None else existing_settings.timezone,
        created_at=existing_settings.created_at,
        updated_at=datetime.now(UTC).isoformat(),
    )

    # Validate using ProjectSettingsValidator
    validation_result = ProjectSettingsValidator.validate_update(updated_settings, existing_settings)

    if validation_result.has_errors():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "VALIDATION_ERROR",
                "message": "ProjectSettings validation failed",
                "details": [err.model_dump() for err in validation_result.errors],
            },
        )

    # TODO: Save to DynamoDB via repository
    # saved_settings = await repository.update(updated_settings)

    return updated_settings
