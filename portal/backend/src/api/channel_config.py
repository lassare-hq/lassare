"""
Project Channel Configuration API Endpoints

REST API for managing project notification channel configurations.

Endpoints:
- GET /projects/{project_id}/channels - Get project channel configuration
- PUT /projects/{project_id}/channels - Update project channel configuration

These endpoints write directly to Gateway's DynamoDB table (lassare-main-{env}).
The configuration is read by Gateway when processing decision requests.

Unified Notification Channel Architecture
"""

import logging
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from portal.backend.src.api.dependencies import get_current_user
from portal.backend.src.models.project_channel_config import (
    ChannelConfigResponse,
    ChannelConfigUpdateRequest,
    ChannelsConfig,
    EscalationConfig,
    ProjectChannelConfig,
    UrgencyLevel,
)
from portal.backend.src.repositories.channel_config_repo import ProjectChannelConfigRepository
from portal.backend.src.repositories.project_repository import ProjectRepository
from portal.backend.src.services.activity_service import activity_service

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Channel Configuration"])


# Module-level singletons (reuse boto3 resources across requests)
_channel_config_repo = ProjectChannelConfigRepository()
_project_repo = ProjectRepository()


def get_channel_config_repo() -> ProjectChannelConfigRepository:
    """Dependency injection for channel config repository."""
    return _channel_config_repo


def get_project_repo() -> ProjectRepository:
    """Dependency injection for project repository."""
    return _project_repo


@router.get(
    "/projects/{project_id}/channels",
    response_model=ChannelConfigResponse,
    summary="Get project channel configuration",
    description="Retrieve the notification channel configuration for a project.",
)
async def get_channel_config(
    project_id: str,
    current_user: Annotated[dict, Depends(get_current_user)],
    channel_repo: Annotated[ProjectChannelConfigRepository, Depends(get_channel_config_repo)],
    project_repo: Annotated[ProjectRepository, Depends(get_project_repo)],
) -> ChannelConfigResponse:
    """
    Get channel configuration for a project.

    Returns the notification channel settings including approvers, email/Slack/webhook
    configuration, and escalation settings.

    If no configuration exists, creates a default configuration.
    """
    company_id = current_user.get("company_id")
    user_id = current_user.get("user_id")

    if not company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User must belong to a company",
        )

    # Verify project exists and belongs to company
    project = project_repo.find_by_project_id(company_id, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found",
        )

    # Get or create channel config
    config = channel_repo.get_by_project_id(project_id, company_id)

    if not config:
        # Create default configuration for this project
        logger.info(f"Creating default channel config for project {project_id}")
        config = ProjectChannelConfig.create_default(
            project_id=project_id,
            company_id=company_id,
            created_by=user_id,
        )
        try:
            config = channel_repo.create(config)
        except ValueError:
            # Config was created by another request, fetch it
            config = channel_repo.get_by_project_id(project_id, company_id)
            if not config:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Failed to create or retrieve channel configuration",
                )

    return ChannelConfigResponse.from_model(config)


@router.put(
    "/projects/{project_id}/channels",
    response_model=ChannelConfigResponse,
    summary="Update project channel configuration",
    description="Update the notification channel configuration for a project.",
)
async def update_channel_config(
    project_id: str,
    request: ChannelConfigUpdateRequest,
    current_user: Annotated[dict, Depends(get_current_user)],
    channel_repo: Annotated[ProjectChannelConfigRepository, Depends(get_channel_config_repo)],
    project_repo: Annotated[ProjectRepository, Depends(get_project_repo)],
) -> ChannelConfigResponse:
    """
    Update channel configuration for a project.

    Allows partial updates - only specified fields will be updated.
    Unspecified fields will retain their current values.
    """
    company_id = current_user.get("company_id")
    user_id = current_user.get("user_id")

    if not company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User must belong to a company",
        )

    # Verify project exists and belongs to company
    project = project_repo.find_by_project_id(company_id, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found",
        )

    # Get existing config or create default
    existing_config = channel_repo.get_by_project_id(project_id, company_id)

    if not existing_config:
        # Create with provided values
        now = datetime.now(UTC).isoformat()
        config = ProjectChannelConfig(
            projectId=project_id,
            companyId=company_id,
            approvers=request.approvers or [],
            channels=request.channels or ChannelsConfig(),
            escalation=request.escalation or EscalationConfig(),
            urgencyDefault=request.urgency_default or UrgencyLevel.STANDARD,
            createdAt=now,
            updatedAt=now,
            createdBy=user_id,
            updatedBy=user_id,
        )
        config = channel_repo.upsert(config)
    else:
        # Merge with existing values
        updated_config = ProjectChannelConfig(
            projectId=project_id,
            companyId=company_id,
            approvers=request.approvers if request.approvers is not None else existing_config.approvers,
            channels=request.channels if request.channels is not None else existing_config.channels,
            escalation=request.escalation if request.escalation is not None else existing_config.escalation,
            urgencyDefault=request.urgency_default if request.urgency_default is not None else existing_config.urgency_default,
            createdAt=existing_config.created_at,
            updatedAt=datetime.now(UTC).isoformat(),
            createdBy=existing_config.created_by,
            updatedBy=user_id,
        )
        config = channel_repo.upsert(updated_config)

    logger.info(f"Updated channel config for project {project_id} by user {user_id}")

    # Log channel_config_updated event
    try:
        activity_service.log_project_channel_config_updated(
            company_id=company_id,
            user_id=user_id,
            user_email=current_user.get("email", ""),
            project_id=project_id,
            action="updated",
        )
    except Exception as e:
        logger.warning(f"Failed to log channel config update: {e}")

    return ChannelConfigResponse.from_model(config)


@router.delete(
    "/projects/{project_id}/channels",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete project channel configuration",
    description="Delete the notification channel configuration for a project (resets to defaults).",
)
async def delete_channel_config(
    project_id: str,
    current_user: Annotated[dict, Depends(get_current_user)],
    channel_repo: Annotated[ProjectChannelConfigRepository, Depends(get_channel_config_repo)],
    project_repo: Annotated[ProjectRepository, Depends(get_project_repo)],
) -> None:
    """
    Delete channel configuration for a project.

    This removes the custom configuration. The next GET request will
    create a new default configuration.
    """
    company_id = current_user.get("company_id")
    user_id = current_user.get("user_id")

    if not company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User must belong to a company",
        )

    # Verify project exists and belongs to company
    project = project_repo.find_by_project_id(company_id, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Project {project_id} not found",
        )

    try:
        channel_repo.delete(project_id, company_id)
        logger.info(f"Deleted channel config for project {project_id} by user {user_id}")

        # Log channel_config_updated event for deletion
        try:
            activity_service.log_project_channel_config_updated(
                company_id=company_id,
                user_id=user_id,
                user_email=current_user.get("email", ""),
                project_id=project_id,
                action="deleted",
            )
        except Exception as e:
            logger.warning(f"Failed to log channel config deletion: {e}")
    except ValueError:
        # Config didn't exist, that's fine
        pass
