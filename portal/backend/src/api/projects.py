"""
Project Management Endpoints

REST API for Project CRUD operations.
Test Approval Flow endpoint.

Endpoints:
- POST /projects: Create new project
- GET /projects: List all projects (with optional environment filter)
- GET /projects/:id: Get specific project
- PUT /projects/:id: Update project
- DELETE /projects/:id: Delete project
- POST /projects/:id/test-approval: Test approval flow with Gateway

Authorization: Requires JWT auth (enforced by middleware)
"""

import hashlib
import hmac
import json
import logging
import secrets
import time
from datetime import UTC, datetime
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.project import Project
from portal.backend.src.repositories.project_repository import ProjectRepository
from portal.backend.src.services.activity_service import activity_service
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects", tags=["Projects"])

# Initialize repositories
project_repo = ProjectRepository()

# Gateway repository for request counts
from portal.backend.src.repositories.gateway_request_repo import GatewayRequestRepository

gateway_request_repo = GatewayRequestRepository()

# Webhook repository for webhook health stats
from portal.backend.src.repositories.webhook_repository import WebhookRepository

webhook_repo = WebhookRepository()

# Approver repository for resolving assignee names
from portal.backend.src.repositories.approver_repository import ApproverRepository

approver_repo = ApproverRepository()

# Verified email repository for promotion wizard validation
from portal.backend.src.repositories.verified_email_repo import VerifiedEmailRepository

verified_email_repo = VerifiedEmailRepository()


def get_approver_email_verification_status(company_id: str, approver_id: str) -> tuple[bool, list[str]]:
    """
    Check email verification status for an approver.

    Returns tuple of (all_verified: bool, unverified_emails: list[str]).

    For Person approvers with email channels, checks if each email is verified
    at the company level. System approvers always return (True, []).
    """
    try:
        approver = approver_repo.get_by_id(company_id, approver_id)
        if not approver:
            return True, []

        # System approvers don't have email channels
        if approver.approver_type.value == "system":
            return True, []

        # Check each email channel
        unverified_emails = []
        for channel in approver.channels:
            if channel.get("type") == "email":
                email = channel.get("email", "")
                if email and not verified_email_repo.is_verified(company_id, email):
                    unverified_emails.append(email)

        all_verified = len(unverified_emails) == 0
        return all_verified, unverified_emails

    except Exception as e:
        logger.warning(f"Failed to check email verification status for approver {approver_id}: {e}")
        # Return conservative default - assume verified to not block promotion
        return True, []


def get_pending_request_count(project_id: str, company_id: str) -> int:
    """
    Get pending request count from Gateway table.

    Uses efficient COUNT query - no data transfer.

    Args:
        project_id: Project ID
        company_id: Company ID for tenant isolation

    Returns:
        Number of pending requests
    """
    try:
        return gateway_request_repo.count_pending_by_project(project_id, company_id)
    except Exception as e:
        logger.warning(f"Failed to get pending count for project {project_id}: {e}")
        return 0


def extract_webhook_approvers(assignee_ids: list[str], company_id: str) -> list[dict]:
    """
    Extract webhook/system approver info from assignee IDs.

    Args:
        assignee_ids: List of assignee IDs from Gateway
        company_id: Company ID for tenant isolation

    Returns:
        List of {"webhook_id": "...", "display_name": "..."} for webhook approvers
    """
    webhook_approvers = []
    for assignee_id in assignee_ids:
        try:
            # Check if it's an approver with a linked webhook
            if assignee_id.startswith("apr_"):
                approver = approver_repo.get_by_id(company_id, assignee_id)
                if approver and approver.approver_type.value == "system" and approver.webhook_id:
                    webhook = webhook_repo.get_by_webhook_id(company_id, approver.webhook_id)
                    webhook_approvers.append({
                        "webhook_id": approver.webhook_id,
                        "display_name": webhook.display_name if webhook else approver.display_name,
                    })
            # Check if it's a direct webhook ID
            elif assignee_id.startswith("whk_"):
                webhook = webhook_repo.get_by_webhook_id(company_id, assignee_id)
                webhook_approvers.append({
                    "webhook_id": assignee_id,
                    "display_name": webhook.display_name if webhook else assignee_id,
                })
        except Exception as e:
            logger.warning(f"Failed to extract webhook info for {assignee_id}: {e}")

    return webhook_approvers


def resolve_assignee_display_names(assignee_ids: list[str], company_id: str) -> list[str]:
    """
    Resolve assignee IDs to human-readable display names.

    Args:
        assignee_ids: List of assignee IDs (can be approver IDs, user IDs, or webhook IDs)
        company_id: Company ID for tenant isolation

    Returns:
        List of display names (same order as input)
    """
    if not assignee_ids:
        return []

    display_names = []
    for assignee_id in assignee_ids:
        try:
            # Check if it's an approver ID (starts with 'apr_')
            if assignee_id.startswith("apr_"):
                approver = approver_repo.get_by_id(company_id, assignee_id)
                if approver:
                    display_names.append(approver.display_name)
                else:
                    display_names.append(assignee_id)
            # Check if it's a webhook ID (starts with 'whk_')
            elif assignee_id.startswith("whk_"):
                webhook = webhook_repo.get_by_webhook_id(company_id, assignee_id)
                if webhook:
                    display_names.append(f"Webhook: {webhook.display_name}")
                else:
                    display_names.append(f"Webhook ({assignee_id[:12]}...)")
            else:
                # Unknown format - show as-is
                display_names.append(assignee_id)
        except Exception as e:
            logger.warning(f"Failed to resolve assignee {assignee_id}: {e}")
            display_names.append(assignee_id)

    return display_names


# ============================================================================
# Dependencies
# ============================================================================

from portal.backend.src.api.dependencies import get_current_user
from portal.backend.src.api.middleware.rbac import RBACMiddleware


def validate_environment_access(user: dict, environment_id: str) -> None:
    """
    Validate user has access to specified environment.

    Admins have access to all environments automatically.
    Developers must have environment in their environment_access list.

    Args:
        user: Current user dict from JWT
        environment_id: Environment ID to validate access

    Raises:
        HTTPException: 403 Forbidden if user lacks access
    """
    # Admins have access to all environments
    if user.get("role") == "admin":
        return

    # Check if environment is in user's access list
    environment_access = user.get("environment_access", [])
    if environment_id not in environment_access:
        logger.warning(
            f"User {user['user_id']} attempted to access {environment_id} without permission",
            extra={
                "user_id": user["user_id"],
                "environment_id": environment_id,
                "environment_access": environment_access
            }
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"You do not have access to the {environment_id} environment. Contact your admin to request access."
        )


# ============================================================================
# Request/Response Models
# ============================================================================


class CreateProjectRequest(BaseModel):
    """Request to create new project"""

    model_config = {"populate_by_name": True}

    environment_id: str = Field(
        ...,
        alias="environmentId",
        pattern="^(staging|production)$",
        description="Environment ID"
    )
    project_name: str = Field(
        ...,
        alias="projectName",
        min_length=1,
        max_length=100,
        description="Project name (unique per company+environment)"
    )
    description: str | None = Field(
        None,
        max_length=500,
        description="Optional project description"
    )
    config: dict = Field(
        default_factory=dict,
        description="Project-specific configuration"
    )


class UpdateProjectRequest(BaseModel):
    """Request to update project"""

    model_config = {"populate_by_name": True}

    project_name: str | None = Field(
        None,
        alias="projectName",
        min_length=1,
        max_length=100,
        description="Project name (unique per company+environment)"
    )
    description: str | None = Field(
        None,
        max_length=500,
        description="Optional project description"
    )
    config: dict | None = Field(
        None,
        description="Project-specific configuration"
    )


class ProjectResponse(BaseModel):
    """Project response model"""

    model_config = {"populate_by_name": True}

    project_id: str = Field(..., alias="projectId", description="Project ID")
    company_id: str = Field(..., alias="companyId", description="Company ID")
    environment_id: str = Field(..., alias="environmentId", description="Environment ID")
    project_name: str = Field(..., alias="projectName", description="Project name")
    description: str | None = Field(None, description="Project description")
    created_at: str = Field(..., alias="createdAt", description="Creation timestamp")
    updated_at: str = Field(..., alias="updatedAt", description="Last update timestamp")
    created_by: str | None = Field(None, alias="createdBy", description="User who created the project")
    config: dict = Field(default_factory=dict, description="Project-specific configuration")
    total_requests: int = Field(..., alias="totalRequests", description="Lifetime request count")
    active_requests: int = Field(..., alias="activeRequests", description="Pending request count")


class ProjectListResponse(BaseModel):
    """Response with list of projects"""

    model_config = {"populate_by_name": True}

    projects: list[ProjectResponse] = Field(..., description="List of projects")
    total: int = Field(..., description="Total count")


class DeleteProjectResponse(BaseModel):
    """Response after deleting project"""

    message: str = Field(..., description="Success message")


# ============================================================================
# POST /projects (Create)
# ============================================================================


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
async def create_project(
    request: CreateProjectRequest,
    current_user: dict = Depends(get_current_user)
) -> ProjectResponse:
    """
    Create new project.

    Project names must be unique per company+environment combination.
    Automatically initializes with zero request counters.

    Args:
        request: Project creation request
        current_user: Current user from JWT

    Returns:
        Created project

    Raises:
        400 Bad Request: Invalid data or duplicate name
        403 Forbidden: No environment access or coder role
        500 Internal Server Error: Database error
    """
    # Block coders from project endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        # Validate environment access before creating project
        validate_environment_access(current_user, request.environment_id)

        company_id = current_user["company_id"]

        # Generate project ID
        project_id = f"proj_{secrets.token_urlsafe(16)}"
        now = datetime.now(UTC).isoformat()

        # Create project model
        project = Project(
            project_id=project_id,
            company_id=company_id,
            environment_id=request.environment_id,
            project_name=request.project_name,
            description=request.description,
            created_at=now,
            updated_at=now,
            created_by=current_user.get("email"),  # For audit tracking
            config=request.config,
            total_requests=0,
            active_requests=0,
        )

        # Save to database (will validate name uniqueness)
        created_project = project_repo.create(project)

        logger.info(
            f"Project created: {project_id}",
            extra={
                "company_id": current_user["company_id"],
                "environment_id": request.environment_id,
                "project_id": project_id,
                "project_name": request.project_name,
            }
        )

        # Log activity
        activity_service.log_project_created(
            company_id=current_user["company_id"],
            user_id=current_user["user_id"],
            user_email=current_user["email"],
            project_id=project_id,
            project_name=request.project_name,
            environment=request.environment_id,
        )

        return ProjectResponse(
            project_id=created_project.project_id,
            company_id=created_project.company_id,
            environment_id=created_project.environment_id,
            project_name=created_project.project_name,
            description=created_project.description,
            created_at=created_project.created_at,
            updated_at=created_project.updated_at,
            created_by=created_project.created_by,
            config=created_project.config,
            total_requests=created_project.total_requests,
            active_requests=created_project.active_requests,
        )

    except ValueError as e:
        logger.warning(f"Invalid project request: {e}")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    except Exception as e:
        logger.error(f"Failed to create project: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create project: {e}"
        )


# ============================================================================
# GET /projects (List)
# ============================================================================


@router.get("", response_model=ProjectListResponse)
async def list_projects(
    environment_id: str | None = Query(None, alias="environmentId", description="Filter by environment"),
    current_user: dict = Depends(get_current_user)
) -> ProjectListResponse:
    """
    List all projects for company.

    Optionally filter by environment.
    Only shows projects in environments the user has access to.

    Args:
        environment_id: Optional environment filter ("staging" | "production")
        current_user: Current user from JWT

    Returns:
        List of projects (filtered by environment access)

    Raises:
        403 Forbidden: No access to requested environment or coder role
        500 Internal Server Error: Database error
    """
    # Block coders from project endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        # Validate access if specific environment requested
        if environment_id:
            validate_environment_access(current_user, environment_id)
            projects = project_repo.list_by_environment(current_user["company_id"], environment_id)
        else:
            # Get all projects, then filter by environment access
            all_projects = project_repo.list_by_company(current_user["company_id"])

            # Filter projects by user's environment access
            if current_user.get("role") == "admin":
                # Admins see all projects
                projects = all_projects
            else:
                # Developers only see projects in accessible environments
                accessible_envs = set(current_user.get("environment_access", []))
                projects = [p for p in all_projects if p.environment_id in accessible_envs]

        # Convert to response models with pending request counts
        items = []
        for proj in projects:
            # Get pending count from Gateway (efficient COUNT query)
            pending_count = get_pending_request_count(
                proj.project_id, current_user["company_id"]
            )
            items.append(
                ProjectResponse(
                    project_id=proj.project_id,
                    company_id=proj.company_id,
                    environment_id=proj.environment_id,
                    project_name=proj.project_name,
                    description=proj.description,
                    created_at=proj.created_at,
                    updated_at=proj.updated_at,
                    created_by=proj.created_by,
                    config=proj.config,
                    total_requests=0,  # Deprecated - not shown in UI
                    active_requests=pending_count,
                )
            )

        logger.info(
            f"Listed {len(items)} projects",
            extra={"company_id": current_user["company_id"], "environment_id": environment_id, "count": len(items)}
        )

        return ProjectListResponse(projects=items, total=len(items))

    except Exception as e:
        logger.error(f"Failed to list projects: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to list projects: {e}"
        )


# ============================================================================
# GET /projects/:id (Get by ID)
# ============================================================================


@router.get("/{project_id}", response_model=ProjectResponse)
async def get_project(
    project_id: str,
    current_user: dict = Depends(get_current_user)
) -> ProjectResponse:
    """
    Get project details by ID.

    Note: Requires environment_id query parameter to construct DynamoDB key.

    Args:
        project_id: Project ID
        current_user: Current user from JWT

    Returns:
        Project details

    Raises:
        403 Forbidden: No access to project's environment or coder role
        404 Not Found: Project not found
        500 Internal Server Error: Database error
    """
    # Block coders from project endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        # Direct lookup by project_id (checks both environments)
        project = project_repo.find_by_project_id(current_user["company_id"], project_id)

        if not project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Project {project_id} not found"
            )

        # Validate environment access
        validate_environment_access(current_user, project.environment_id)

        # Get pending count from Gateway (efficient COUNT query)
        pending_count = get_pending_request_count(
            project.project_id, current_user["company_id"]
        )

        return ProjectResponse(
            project_id=project.project_id,
            company_id=project.company_id,
            environment_id=project.environment_id,
            project_name=project.project_name,
            description=project.description,
            created_at=project.created_at,
            updated_at=project.updated_at,
            created_by=project.created_by,
            config=project.config,
            total_requests=0,  # Deprecated - not shown in UI
            active_requests=pending_count,
        )

    except HTTPException:
        raise

    except Exception as e:
        logger.error(f"Failed to get project {project_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get project: {e}"
        )


# ============================================================================
# GET /projects/:id/stats (Project Statistics - Dashboard Style)
# ============================================================================


class ProjectStatsResponse(BaseModel):
    """Project statistics for dashboard-style display."""

    model_config = {"populate_by_name": True}

    pending_approvals: int = Field(..., alias="pendingApprovals")
    requests_today: int = Field(..., alias="requestsToday")
    approval_rate_7d: float = Field(..., alias="approvalRate7d")
    webhook_health: str = Field(..., alias="webhookHealth")  # ok, warning, error
    webhook_failures_24h: int = Field(..., alias="webhookFailures24h")


@router.get("/{project_id}/stats", response_model=ProjectStatsResponse)
async def get_project_stats(
    project_id: str,
    current_user: dict = Depends(get_current_user),
) -> ProjectStatsResponse:
    """
    Get dashboard-style statistics for a specific project.

    Returns the same stats as the main dashboard but filtered to this project only.

    Args:
        project_id: Project ID
        current_user: Current user from JWT

    Returns:
        Project statistics (pending approvals, requests today, approval rate, webhook health)
    """
    # Block coders from project endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    from datetime import timedelta

    try:
        company_id = current_user["company_id"]

        # Verify project exists and user has access
        project = project_repo.find_by_project_id(company_id, project_id)

        if not project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Project {project_id} not found",
            )

        validate_environment_access(current_user, project.environment_id)

        # Get request stats from Gateway
        now = datetime.now(UTC)
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        seven_days_ago = now - timedelta(days=7)

        project_requests, _ = gateway_request_repo.query_by_company(
            company_id=company_id,
            project_id=project_id,
            limit=1000,
        )

        # Calculate stats
        pending_count = 0
        requests_today = 0
        approved_7d = 0
        rejected_7d = 0

        for req in project_requests:
            req_created = datetime.fromisoformat(req.created_at.replace("Z", "+00:00"))

            if req.status == "pending":
                pending_count += 1

            if req_created >= today_start:
                requests_today += 1

            if req_created >= seven_days_ago:
                if req.status == "approved":
                    approved_7d += 1
                elif req.status == "rejected":
                    rejected_7d += 1

        # Calculate approval rate
        total_decided_7d = approved_7d + rejected_7d
        approval_rate_7d = (approved_7d / total_decided_7d * 100) if total_decided_7d > 0 else 0.0

        # Calculate webhook health from company-level webhooks (webhooks are no longer project-scoped)
        webhooks = webhook_repo.list_by_company(company_id)
        webhook_failures_24h = 0
        circuit_breaker_open_count = 0

        # Only count LIVE failures (exclude test failures from health metrics)
        for wh in webhooks:
            if wh.circuit_breaker_open:
                circuit_breaker_open_count += 1
            # Use live_failures only (ignore test failures)
            webhook_failures_24h += wh.live_failures

        # Determine webhook health status
        if circuit_breaker_open_count > 0:
            webhook_health = "error"
        elif webhook_failures_24h > 0:
            webhook_health = "warning"
        else:
            webhook_health = "ok"

        return ProjectStatsResponse(
            pendingApprovals=pending_count,
            requestsToday=requests_today,
            approvalRate7d=round(approval_rate_7d, 1),
            webhookHealth=webhook_health,
            webhookFailures24h=webhook_failures_24h,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get project stats for {project_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve project statistics",
        )


# ============================================================================
# PUT /projects/:id (Update)
# ============================================================================


@router.put("/{project_id}", response_model=ProjectResponse)
async def update_project(
    project_id: str,
    request: UpdateProjectRequest,
    current_user: dict = Depends(get_current_user)
) -> ProjectResponse:
    """
    Update project.

    Validates project_name uniqueness if name changed.

    Args:
        project_id: Project ID
        request: Update request with changed fields
        current_user: Current user from JWT

    Returns:
        Updated project

    Raises:
        400 Bad Request: Invalid data or duplicate name
        403 Forbidden: No access to project's environment or coder role
        404 Not Found: Project not found
        500 Internal Server Error: Database error
    """
    # Block coders from project endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        # Get existing project
        existing = project_repo.find_by_project_id(current_user["company_id"], project_id)

        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Project {project_id} not found"
            )

        # Validate environment access
        validate_environment_access(current_user, existing.environment_id)

        # Apply updates (only update provided fields)
        updated_project = Project(
            project_id=existing.project_id,
            company_id=existing.company_id,
            environment_id=existing.environment_id,
            project_name=request.project_name if request.project_name is not None else existing.project_name,
            description=request.description if request.description is not None else existing.description,
            created_at=existing.created_at,
            updated_at=datetime.now(UTC).isoformat(),
            config=request.config if request.config is not None else existing.config,
            total_requests=existing.total_requests,
            active_requests=existing.active_requests,
        )

        # Save updates (will validate name uniqueness)
        result = project_repo.update(updated_project)

        logger.info(
            f"Project updated: {project_id}",
            extra={"company_id": current_user["company_id"], "project_id": project_id}
        )

        # Log activity
        changes = {}
        if request.project_name is not None and request.project_name != existing.project_name:
            changes["project_name"] = {"old": existing.project_name, "new": request.project_name}
        if request.description is not None and request.description != existing.description:
            changes["description"] = {"old": existing.description, "new": request.description}
        if changes:
            activity_service.log_project_updated(
                company_id=current_user["company_id"],
                user_id=current_user["user_id"],
                user_email=current_user["email"],
                project_id=project_id,
                project_name=result.project_name,
                changes=changes,
                environment=result.environment_id,
            )

        # Get pending count from Gateway (efficient COUNT query)
        pending_count = get_pending_request_count(
            result.project_id, current_user["company_id"]
        )

        return ProjectResponse(
            project_id=result.project_id,
            company_id=result.company_id,
            environment_id=result.environment_id,
            project_name=result.project_name,
            description=result.description,
            created_at=result.created_at,
            updated_at=result.updated_at,
            created_by=result.created_by,
            config=result.config,
            total_requests=0,  # Deprecated - not shown in UI
            active_requests=pending_count,
        )

    except HTTPException:
        raise

    except ValueError as e:
        logger.warning(f"Invalid project update: {e}")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    except Exception as e:
        logger.error(f"Failed to update project {project_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update project: {e}"
        )


# ============================================================================
# POST /projects/:id/promote (Promote to Production)
# ============================================================================


class ValidationIssue(BaseModel):
    """Single validation issue for promotion"""

    model_config = {"populate_by_name": True}

    field: str = Field(..., description="Field with issue")
    message: str = Field(..., description="Issue description")
    severity: str = Field("error", description="Issue severity (error, warning)")


class ValidationResult(BaseModel):
    """Result of promotion validation"""

    model_config = {"populate_by_name": True}

    success: bool = Field(..., description="Whether validation passed")
    issues: list[ValidationIssue] = Field(default_factory=list, description="Validation issues")


class PromoteProjectResponse(BaseModel):
    """Response from project promotion"""

    model_config = {"populate_by_name": True}

    message: str = Field(..., description="Success/failure message")
    project_id: str = Field(..., alias="projectId", description="Promoted project ID")
    source_project_id: str = Field(..., alias="sourceProjectId", description="Source project ID")
    validation_result: ValidationResult = Field(..., alias="validationResult", description="Validation details")


# ============================================================================
# Promotion Preview Models
# ============================================================================


class ApproverMapping(BaseModel):
    """Mapping from staging to production approver"""

    model_config = {"populate_by_name": True}

    staging_approver_id: str = Field(..., alias="stagingApproverId")
    staging_approver_name: str = Field(..., alias="stagingApproverName")
    staging_approver_type: str = Field(..., alias="stagingApproverType")
    staging_environment: str | None = Field(None, alias="stagingEnvironment")
    # Mapping options
    production_approver_id: str | None = Field(None, alias="productionApproverId")
    production_approver_name: str | None = Field(None, alias="productionApproverName")
    action: str = Field("create_new", description="Action: 'use_existing', 'create_new', 'make_global'")
    # New approver creation details (when action='create_new')
    new_approver_name: str | None = Field(None, alias="newApproverName")
    new_approver_type: str | None = Field(None, alias="newApproverType", description="'person' or 'system'")
    new_approver_channels: list[dict] | None = Field(None, alias="newApproverChannels", description="Email or Slack channels")
    new_approver_webhook_id: str | None = Field(None, alias="newApproverWebhookId", description="Webhook ID if system approver")
    # Email verification status
    email_channels_verified: bool = Field(
        True,
        alias="emailChannelsVerified",
        description="Whether all email channels in this approver are verified at company level"
    )
    unverified_emails: list[str] = Field(
        default_factory=list,
        alias="unverifiedEmails",
        description="List of email addresses that are not verified at company level"
    )


class WebhookMapping(BaseModel):
    """Mapping from staging to production webhook"""

    model_config = {"populate_by_name": True}

    staging_webhook_id: str = Field(..., alias="stagingWebhookId")
    staging_webhook_name: str = Field(..., alias="stagingWebhookName")
    staging_environment: str | None = Field(None, alias="stagingEnvironment")
    # Mapping options
    production_webhook_id: str | None = Field(None, alias="productionWebhookId")
    production_webhook_name: str | None = Field(None, alias="productionWebhookName")
    action: str = Field("create_new", description="Action: 'use_existing', 'create_new', 'make_global'")


class PolicyPreview(BaseModel):
    """Preview of how a policy will be promoted"""

    model_config = {"populate_by_name": True}

    policy_id: str = Field(..., alias="policyId")
    policy_name: str = Field(..., alias="policyName")
    approvers: list[str] = Field(default_factory=list)
    approver_mappings: list[ApproverMapping] = Field(
        default_factory=list, alias="approverMappings"
    )
    requires_mapping: bool = Field(..., alias="requiresMapping")


class PromotionPreviewRequest(BaseModel):
    """Request for promotion preview"""

    model_config = {"populate_by_name": True}

    approver_mappings: dict[str, str] = Field(
        default_factory=dict,
        alias="approverMappings",
        description="Optional pre-selected approver mappings: {staging_id: production_id}"
    )
    webhook_mappings: dict[str, str] = Field(
        default_factory=dict,
        alias="webhookMappings",
        description="Optional pre-selected webhook mappings: {staging_id: production_id}"
    )


class PromotionPreviewResponse(BaseModel):
    """Response from promotion preview"""

    model_config = {"populate_by_name": True}

    source_project_id: str = Field(..., alias="sourceProjectId")
    source_project_name: str = Field(..., alias="sourceProjectName")
    target_project_id: str | None = Field(None, alias="targetProjectId")
    target_project_name: str | None = Field(None, alias="targetProjectName")
    target_exists: bool = Field(..., alias="targetExists")
    # Linked project info for re-promotion tracking
    linked_project_id: str | None = Field(None, alias="linkedProjectId")
    linked_project_name: str | None = Field(None, alias="linkedProjectName")
    # Resource analysis
    staging_approvers: list[ApproverMapping] = Field(
        default_factory=list, alias="stagingApprovers"
    )
    staging_webhooks: list[WebhookMapping] = Field(
        default_factory=list, alias="stagingWebhooks"
    )
    global_approvers: list[dict] = Field(
        default_factory=list, alias="globalApprovers"
    )
    production_approvers: list[dict] = Field(
        default_factory=list, alias="productionApprovers"
    )
    global_webhooks: list[dict] = Field(
        default_factory=list, alias="globalWebhooks"
    )
    production_webhooks: list[dict] = Field(
        default_factory=list, alias="productionWebhooks"
    )
    # Policy analysis
    policies: list[PolicyPreview] = Field(default_factory=list)
    # Orphaned policies (in prod but not in staging - will be deleted on promotion)
    orphaned_policies: list[PolicyPreview] = Field(
        default_factory=list, alias="orphanedPolicies"
    )
    requires_mapping: bool = Field(..., alias="requiresMapping")
    can_promote: bool = Field(..., alias="canPromote")
    validation_issues: list[ValidationIssue] = Field(
        default_factory=list, alias="validationIssues"
    )


# ============================================================================
# POST /projects/:id/promotion-preview (Analyze Promotion)
# ============================================================================


@router.post("/{project_id}/promotion-preview", response_model=PromotionPreviewResponse)
async def get_promotion_preview(
    project_id: str,
    request: PromotionPreviewRequest | None = None,
    current_user: dict = Depends(get_current_user)
) -> PromotionPreviewResponse:
    """
    Analyze staging project and return promotion preview with resource mappings.

    This endpoint:
    1. Identifies staging-scoped approvers used in project policies
    2. Suggests mappings to production approvers
    3. Identifies webhooks that need production equivalents
    4. Returns preview of what will be created/updated

    Args:
        project_id: Source project ID (must be staging)
        request: Optional pre-selected mappings
        current_user: Current user from JWT

    Returns:
        PromotionPreviewResponse with analysis and mapping suggestions

    Raises:
        400 Bad Request: Not a staging project
        403 Forbidden: No access to production environment or coder role
        404 Not Found: Project not found
    """
    # Block coders from project endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    from portal.backend.src.services.policy_service import get_policy_service

    try:
        # Step 1: Get source project
        source_project = project_repo.find_by_project_id(current_user["company_id"], project_id)

        if not source_project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Project {project_id} not found"
            )

        # Step 2: Validate source is staging
        if source_project.environment_id != "staging":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Promotion preview is only available for staging projects"
            )

        # Step 3: Validate user has production access
        validate_environment_access(current_user, "production")

        # Step 4: Find existing production project
        # First try linked_project_id (survives renames), then fall back to name matching
        production_project = None
        all_projects = project_repo.list_by_company(current_user["company_id"])

        if source_project.linked_project_id:
            # Find by linked_project_id (re-promotion case)
            production_project = next(
                (p for p in all_projects
                 if p.environment_id == "production" and p.project_id == source_project.linked_project_id),
                None
            )
            if production_project:
                logger.info(f"[Preview] Found linked production project: {production_project.project_id}")
            else:
                logger.warning(
                    f"[Preview] Linked project {source_project.linked_project_id} not found, falling back to name matching"
                )

        if not production_project:
            # Fall back to name matching (first promotion or orphaned link)
            production_project = next(
                (p for p in all_projects
                 if p.environment_id == "production" and p.project_name == source_project.project_name),
                None
            )
            if production_project:
                logger.info(f"[Preview] Found production project by name: {production_project.project_id}")

        # Step 5: Get all approvers in the company
        company_id = current_user["company_id"]
        all_approvers = approver_repo.list_by_company(company_id)

        # Categorize approvers by environment
        staging_approvers_list = []
        global_approvers_list = []
        production_approvers_list = []

        for approver in all_approvers:
            # Get effective environment (system approvers inherit from webhook)
            if approver.approver_type.value == "system" and approver.webhook_id:
                webhook = webhook_repo.get_by_webhook_id(company_id, approver.webhook_id)
                effective_env = webhook.environment_id if webhook else None
            else:
                effective_env = approver.environment_id

            # Debug logging
            logger.info(
                f"[Promotion Preview] Categorizing approver: {approver.display_name} "
                f"(type={approver.approver_type.value}, "
                f"approver.environment_id={approver.environment_id}, "
                f"effective_env={effective_env})"
            )

            approver_info = {
                "approverId": approver.approver_id,
                "displayName": approver.display_name,
                "approverType": approver.approver_type.value,
                "status": approver.status.value,
                "environmentId": effective_env,
                "linkedApproverId": approver.linked_approver_id,  # Track links from previous promotions
            }

            if effective_env == "staging":
                staging_approvers_list.append(approver_info)
                logger.info("  → Added to staging_approvers_list")
            elif effective_env == "production":
                production_approvers_list.append(approver_info)
                logger.info("  → Added to production_approvers_list")
            else:  # None = global
                global_approvers_list.append(approver_info)
                logger.info("  → Added to global_approvers_list")

        # Step 6: Get all webhooks and categorize
        all_webhooks = webhook_repo.list_by_company(company_id)
        staging_webhooks_list = []
        production_webhooks_list = []
        global_webhooks_list = []

        for webhook in all_webhooks:
            webhook_info = {
                "webhookId": webhook.webhook_id,
                "displayName": webhook.display_name,
                "url": webhook.url,
                "environmentId": webhook.environment_id,
            }
            if webhook.environment_id == "staging":
                staging_webhooks_list.append(webhook_info)
            elif webhook.environment_id == "production":
                production_webhooks_list.append(webhook_info)
            else:  # None = global
                global_webhooks_list.append(webhook_info)

        # Step 7: Get project policies and analyze approver usage
        policy_service = get_policy_service()
        policies = policy_service.list_policies(project_id)

        # Build set of all approvers used in policies
        used_approver_ids = set()
        for policy in policies:
            used_approver_ids.update(policy.approvers)
            if policy.escalation and policy.escalation.approvers:
                used_approver_ids.update(policy.escalation.approvers)

        # Step 8: Build approver mappings for staging AND global approvers used in policies
        pre_mappings = request.approver_mappings if request else {}
        staging_approver_mappings: list[ApproverMapping] = []
        requires_mapping = False

        # Process staging approvers
        for approver_info in staging_approvers_list:
            approver_id = approver_info["approverId"]

            # Skip if this approver is actually global (double-check)
            env_id = approver_info.get("environmentId")
            if env_id is None or (isinstance(env_id, str) and not env_id.strip()):
                logger.info(f"[Promotion Preview] Skipping global approver {approver_id} from staging list (env={env_id})")
                continue

            # Verify this is actually a staging approver
            if env_id != "staging":
                logger.warning(f"[Promotion Preview] Non-staging approver {approver_id} in staging_approvers_list (env={env_id})")
                continue

            # Only include staging approvers that are actually used in policies
            if approver_id not in used_approver_ids:
                logger.info(f"[Promotion Preview] Skipping staging approver {approver_id} - not used in any policy")
                continue

            # Check for linked production approver (from previous promotion)
            linked_prod_id = approver_info.get("linkedApproverId") or pre_mappings.get(approver_id)

            logger.info(
                f"[Preview] Approver {approver_id}: linkedApproverId={approver_info.get('linkedApproverId')}, "
                f"will default to action={'use_existing' if linked_prod_id else 'create_new'}"
            )

            # Check email verification status for Person approvers
            email_verified, unverified_emails = get_approver_email_verification_status(company_id, approver_id)

            mapping = ApproverMapping(
                staging_approver_id=approver_id,
                staging_approver_name=approver_info["displayName"],
                staging_approver_type=approver_info["approverType"],
                staging_environment="staging",
                production_approver_id=linked_prod_id,
                production_approver_name=None,
                action="create_new" if not linked_prod_id else "use_existing",
                email_channels_verified=email_verified,
                unverified_emails=unverified_emails,
            )

            # If pre-mapped, lookup the production approver name
            # Also check global approvers since they're valid for production use
            if mapping.production_approver_id:
                prod_approver = next(
                    (a for a in production_approvers_list + global_approvers_list
                     if a["approverId"] == mapping.production_approver_id),
                    None
                )
                if prod_approver and prod_approver.get("status") == "verified":
                    mapping.production_approver_name = prod_approver["displayName"]
                else:
                    # Previously-linked approver was deleted OR is not verified - clear mapping
                    reason = "no longer exists" if not prod_approver else f"has status '{prod_approver.get('status')}' (not verified)"
                    logger.warning(
                        f"[Preview] Previously-linked approver {mapping.production_approver_id} {reason}, "
                        f"clearing mapping for staging approver {approver_id}"
                    )
                    mapping.production_approver_id = None
                    mapping.action = "make_global"  # Default action since 'create_new' was removed

            staging_approver_mappings.append(mapping)

            # Check if this staging approver is used in any policy
            if approver_id in used_approver_ids and not mapping.production_approver_id:
                requires_mapping = True

        # Process global approvers that are used in policies
        # User must explicitly choose what to do with global approvers when promoting
        for approver_info in global_approvers_list:
            approver_id = approver_info["approverId"]

            # Only include global approvers that are actually used in policies
            if approver_id not in used_approver_ids:
                logger.info(f"[Promotion Preview] Skipping global approver {approver_id} - not used in any policy")
                continue

            # Check for linked production approver (from previous promotion)
            # Note: Global approvers won't have linkedApproverId since they're not promoted
            # But we check pre_mappings in case user is re-submitting the form
            linked_prod_id = approver_info.get("linkedApproverId") or pre_mappings.get(approver_id)

            # Check email verification status for Person approvers
            email_verified, unverified_emails = get_approver_email_verification_status(company_id, approver_id)

            mapping = ApproverMapping(
                staging_approver_id=approver_id,
                staging_approver_name=approver_info["displayName"],
                staging_approver_type=approver_info["approverType"],
                staging_environment=None,  # null indicates global approver
                production_approver_id=linked_prod_id,
                production_approver_name=None,
                action="" if not linked_prod_id else "use_existing",  # No default for first time
                email_channels_verified=email_verified,
                unverified_emails=unverified_emails,
            )

            # If pre-mapped, lookup the production approver name
            if mapping.production_approver_id:
                prod_approver = next(
                    (a for a in production_approvers_list + global_approvers_list
                     if a["approverId"] == mapping.production_approver_id),
                    None
                )
                if prod_approver and prod_approver.get("status") == "verified":
                    mapping.production_approver_name = prod_approver["displayName"]
                else:
                    # Previously-linked approver was deleted OR is not verified - clear mapping
                    reason = "no longer exists" if not prod_approver else f"has status '{prod_approver.get('status')}' (not verified)"
                    logger.warning(
                        f"[Preview] Previously-linked approver {mapping.production_approver_id} {reason}, "
                        f"clearing mapping for global approver {approver_id}"
                    )
                    mapping.production_approver_id = None
                    mapping.action = ""  # No default for global approvers

            staging_approver_mappings.append(mapping)

            # Global approver needs explicit choice if not already mapped
            if not mapping.production_approver_id:
                requires_mapping = True

        # Step 9: Build webhook mappings
        # First, identify which webhooks are actually used by system approvers in policies
        used_webhook_ids = set()
        for approver in all_approvers:
            if (approver.approver_type.value == "system" and
                approver.webhook_id and
                approver.approver_id in used_approver_ids):
                used_webhook_ids.add(approver.webhook_id)

        webhook_pre_mappings = request.webhook_mappings if request else {}
        staging_webhook_mappings: list[WebhookMapping] = []

        for webhook_info in staging_webhooks_list:
            webhook_id = webhook_info["webhookId"]

            # Only include webhooks that are actually used by system approvers in policies
            if webhook_id not in used_webhook_ids:
                logger.info(f"[Promotion Preview] Skipping staging webhook {webhook_id} - not used by any policy approver")
                continue

            # Check for linked production webhook (from previous promotion)
            linked_webhook_id = webhook_info.get("linkedWebhookId") or webhook_pre_mappings.get(webhook_id)

            mapping = WebhookMapping(
                staging_webhook_id=webhook_id,
                staging_webhook_name=webhook_info["displayName"],
                staging_environment="staging",
                production_webhook_id=linked_webhook_id,
                production_webhook_name=None,
                action="create_new" if not linked_webhook_id else "use_existing",
            )

            if mapping.production_webhook_id:
                prod_webhook = next(
                    (w for w in production_webhooks_list if w["webhookId"] == mapping.production_webhook_id),
                    None
                )
                if prod_webhook:
                    mapping.production_webhook_name = prod_webhook["displayName"]

            staging_webhook_mappings.append(mapping)

        # Process global webhooks that are used by system approvers in policies
        # User must explicitly choose what to do with global webhooks when promoting
        for webhook_info in global_webhooks_list:
            webhook_id = webhook_info["webhookId"]

            # Only include global webhooks that are actually used by system approvers in policies
            if webhook_id not in used_webhook_ids:
                logger.info(f"[Promotion Preview] Skipping global webhook {webhook_id} - not used by any policy approver")
                continue

            # Check for linked production webhook (from previous promotion)
            linked_webhook_id = webhook_info.get("linkedWebhookId") or webhook_pre_mappings.get(webhook_id)

            mapping = WebhookMapping(
                staging_webhook_id=webhook_id,
                staging_webhook_name=webhook_info["displayName"],
                staging_environment=None,  # null indicates global webhook
                production_webhook_id=linked_webhook_id,
                production_webhook_name=None,
                action="" if not linked_webhook_id else "use_existing",  # No default for first time
            )

            if mapping.production_webhook_id:
                prod_webhook = next(
                    (w for w in production_webhooks_list + global_webhooks_list
                     if w["webhookId"] == mapping.production_webhook_id),
                    None
                )
                if prod_webhook:
                    mapping.production_webhook_name = prod_webhook["displayName"]

            staging_webhook_mappings.append(mapping)

        # Step 10: Build policy previews
        policy_previews: list[PolicyPreview] = []
        for policy in policies:
            policy_approver_mappings = [
                m for m in staging_approver_mappings
                if m.staging_approver_id in policy.approvers
            ]
            policy_requires_mapping = any(
                m.staging_approver_id in policy.approvers and not m.production_approver_id
                for m in staging_approver_mappings
            )

            policy_previews.append(PolicyPreview(
                policy_id=policy.policy_id,
                policy_name=policy.display_name,
                approvers=policy.approvers,
                approver_mappings=policy_approver_mappings,
                requires_mapping=policy_requires_mapping,
            ))

        # Step 10.5: Detect orphaned policies (in prod but not in staging)
        orphaned_policy_previews: list[PolicyPreview] = []
        if production_project:
            staging_policy_ids = {p.policy_id for p in policies}
            prod_policies = policy_service.list_policies(production_project.project_id)

            for prod_policy in prod_policies:
                if prod_policy.policy_id not in staging_policy_ids:
                    # This policy exists in production but not in staging - will be deleted
                    orphaned_policy_previews.append(PolicyPreview(
                        policy_id=prod_policy.policy_id,
                        policy_name=prod_policy.display_name,
                        approvers=prod_policy.approvers,
                        approver_mappings=[],  # No mapping needed for deletion
                        requires_mapping=False,
                    ))

            if orphaned_policy_previews:
                logger.info(
                    f"[Preview] Found {len(orphaned_policy_previews)} orphaned policies in production project"
                )

        # Step 11: Validation issues
        validation_issues: list[ValidationIssue] = []

        # Check for staging approvers used in policies without mappings
        if requires_mapping:
            validation_issues.append(ValidationIssue(
                field="approvers",
                message="Some staging approvers are used in policies but have no production mapping",
                severity="warning"
            ))

        # Check config for staging-specific values
        config = source_project.config or {}
        webhook_url = config.get("webhook_url", "")
        if webhook_url and ("staging" in webhook_url.lower() or "dev" in webhook_url.lower()):
            validation_issues.append(ValidationIssue(
                field="config.webhook_url",
                message="Webhook URL appears to contain staging/dev environment",
                severity="warning"
            ))

        # Determine if can promote (no blocking errors)
        can_promote = not any(issue.severity == "error" for issue in validation_issues)

        logger.info(
            f"Generated promotion preview for project {project_id}",
            extra={
                "company_id": company_id,
                "project_id": project_id,
                "staging_approvers": len(staging_approver_mappings),
                "staging_webhooks": len(staging_webhook_mappings),
                "requires_mapping": requires_mapping,
            }
        )

        return PromotionPreviewResponse(
            source_project_id=project_id,
            source_project_name=source_project.project_name,
            target_project_id=production_project.project_id if production_project else None,
            target_project_name=production_project.project_name if production_project else None,
            target_exists=production_project is not None,
            # Include link info so frontend can show target project
            linked_project_id=source_project.linked_project_id,
            linked_project_name=production_project.project_name if production_project and source_project.linked_project_id else None,
            staging_approvers=staging_approver_mappings,
            staging_webhooks=staging_webhook_mappings,
            global_approvers=global_approvers_list,
            production_approvers=production_approvers_list,
            global_webhooks=global_webhooks_list,
            production_webhooks=production_webhooks_list,
            policies=policy_previews,
            orphaned_policies=orphaned_policy_previews,  # Policies to be deleted
            requires_mapping=requires_mapping,
            can_promote=can_promote,
            validation_issues=validation_issues,
        )

    except HTTPException:
        raise

    except Exception as e:
        logger.error(f"Failed to generate promotion preview for {project_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate promotion preview: {e}"
        )


# ============================================================================
# POST /projects/:id/promote (Promote to Production)
# ============================================================================


class PromoteProjectRequest(BaseModel):
    """Request to promote project with approver/webhook mappings."""

    model_config = {"populate_by_name": True}

    approver_mappings: list[ApproverMapping] = Field(
        default_factory=list,
        alias="approverMappings",
        description="Mappings for staging approvers to production",
    )
    webhook_mappings: list[WebhookMapping] = Field(
        default_factory=list,
        alias="webhookMappings",
        description="Mappings for staging webhooks to production",
    )
    # Confirmation flag for orphaned policy deletion
    confirm_policy_deletion: bool = Field(
        default=False,
        alias="confirmPolicyDeletion",
        description="Must be True if orphaned policies exist in production (will be soft-deleted)",
    )


@router.post("/{project_id}/promote", response_model=PromoteProjectResponse)
async def promote_project(
    project_id: str,
    request: PromoteProjectRequest | None = None,
    current_user: dict = Depends(get_current_user)
) -> PromoteProjectResponse:
    """
    Promote project configuration from staging to production.

    This endpoint:
    1. Validates the source project is in staging environment
    2. Finds or creates matching production project
    3. Validates configuration for production compatibility
    4. Handles approver/webhook mappings:
       - "create_new": Creates production copy with env=production
       - "use_existing": Maps to existing production approver/webhook
       - "make_global": Changes staging approver/webhook to env=null
    5. Copies policies with mapped approvers

    Args:
        project_id: Source project ID (must be staging)
        request: Optional approver/webhook mappings
        current_user: Current user from JWT

    Returns:
        Promotion result with validation details

    Raises:
        400 Bad Request: Not a staging project or validation failed
        403 Forbidden: No access to production environment or coder role
        404 Not Found: Project not found
    """
    # Block coders from project endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    from portal.backend.src.models.approver import Approver
    from portal.backend.src.models.webhook import Webhook
    from portal.backend.src.services.policy_service import PolicyNotFoundError, get_policy_service

    try:
        company_id = current_user["company_id"]

        # Step 1: Get source project
        source_project = project_repo.find_by_project_id(company_id, project_id)

        if not source_project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Project {project_id} not found"
            )

        # Step 2: Validate source is staging
        if source_project.environment_id != "staging":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Configuration promotion is only available for staging projects"
            )

        # Step 3: Validate user has production access
        validate_environment_access(current_user, "production")

        # Step 4: Find existing production project
        # First try linked_project_id (survives renames), then fall back to name matching
        production_project = None
        all_projects = project_repo.list_by_company(current_user["company_id"])

        if source_project.linked_project_id:
            # Find by linked_project_id (re-promotion case)
            production_project = next(
                (p for p in all_projects
                 if p.environment_id == "production" and p.project_id == source_project.linked_project_id),
                None
            )
            if production_project:
                logger.info(f"[Promotion] Found linked production project: {production_project.project_id}")
            else:
                logger.warning(
                    f"[Promotion] Linked project {source_project.linked_project_id} not found, falling back to name matching"
                )

        if not production_project:
            # Fall back to name matching (first promotion or orphaned link)
            production_project = next(
                (p for p in all_projects
                 if p.environment_id == "production" and p.project_name == source_project.project_name),
                None
            )
            if production_project:
                logger.info(f"[Promotion] Found production project by name: {production_project.project_id}")

        # Step 5: Validate configuration (atomic validation)
        issues: list[ValidationIssue] = []

        # Check for required fields
        config = source_project.config or {}

        # Validate webhook URLs aren't staging-specific
        webhook_url = config.get("webhook_url", "")
        if webhook_url and ("staging" in webhook_url.lower() or "dev" in webhook_url.lower()):
            issues.append(ValidationIssue(
                field="config.webhook_url",
                message="Webhook URL appears to contain staging/dev environment. Ensure production URL is configured.",
                severity="warning"
            ))

        # Validate Slack workspace isn't empty if enabled
        slack_enabled = config.get("slack_enabled", False)
        slack_workspace_id = config.get("slack_workspace_id", "")
        if slack_enabled and not slack_workspace_id:
            issues.append(ValidationIssue(
                field="config.slack_workspace_id",
                message="Slack is enabled but no workspace ID configured",
                severity="error"
            ))

        # Check for circular dependencies
        if config.get("inherits_from") == "production":
            issues.append(ValidationIssue(
                field="config.inherits_from",
                message="Circular dependency detected: staging configuration inherits from production",
                severity="error"
            ))

        # Determine if validation passed (no errors, warnings are OK)
        has_errors = any(issue.severity == "error" for issue in issues)
        validation_result = ValidationResult(success=not has_errors, issues=issues)

        if has_errors:
            # Atomic rejection - don't promote if any errors
            return PromoteProjectResponse(
                message="Promotion failed due to validation errors",
                project_id=production_project.project_id if production_project else "",
                source_project_id=project_id,
                validation_result=validation_result
            )

        # =====================================================================
        # Promotion Wizard Hardening
        # Validate mappings before processing to ensure consistency with
        # normal flows. The wizard should NOT be a backdoor around verification.
        # =====================================================================
        if request and request.approver_mappings:
            for mapping in request.approver_mappings:
                staging_id = mapping.staging_approver_id
                staging_approver = approver_repo.get_by_id(company_id, staging_id)

                if not staging_approver:
                    continue

                # Block "create_new" for System Approvers
                # System approvers must be created and verified in Settings -> Webhooks first
                if mapping.action == "create_new" and staging_approver.is_system():
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail={
                            "error": "invalid_mapping",
                            "message": f"Cannot create new System Approver '{staging_approver.display_name}' during promotion. "
                                       f"System approvers must be created and verified in Settings → Webhooks first. "
                                       f"Please use 'Use Existing' to map to an existing production approver.",
                            "approverId": staging_id,
                            "approverType": "system",
                        }
                    )

                # Block "create_new" for Person Approvers with unverified emails
                # Emails must be verified at company level before creating new approver
                if mapping.action == "create_new" and not staging_approver.is_system():
                    email_verified, unverified_emails = get_approver_email_verification_status(company_id, staging_id)
                    if not email_verified:
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail={
                                "error": "unverified_emails",
                                "message": f"Cannot create new approver for '{staging_approver.display_name}' - "
                                           f"the following email(s) are not verified: {', '.join(unverified_emails)}. "
                                           f"Please verify these emails first or use 'Use Existing' to map to an existing production approver.",
                                "approverId": staging_id,
                                "unverifiedEmails": unverified_emails,
                            }
                        )

                # Block "make_global" for System Approvers
                # System approvers reference webhooks with environment-specific URLs
                # Making them global would cause production requests to go to staging webhook
                if mapping.action == "make_global" and staging_approver.is_system():
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail={
                            "error": "invalid_mapping",
                            "message": f"Cannot make System Approver '{staging_approver.display_name}' global. "
                                       f"System approvers use webhooks with environment-specific URLs. "
                                       f"Please create a production system approver in Settings → Approvers and use 'Use Existing'.",
                            "approverId": staging_id,
                            "approverType": "system",
                        }
                    )

        # Block "make_global" for webhooks
        # Webhook URLs are typically environment-specific (e.g., staging.servicenow.com)
        # Making them global is dangerous - force users to create separate production webhook
        if request and request.webhook_mappings:
            for mapping in request.webhook_mappings:
                if mapping.action == "make_global":
                    staging_webhook = webhook_repo.get_by_webhook_id(company_id, mapping.staging_webhook_id)
                    webhook_name = staging_webhook.display_name if staging_webhook else mapping.staging_webhook_id

                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail={
                            "error": "invalid_webhook_action",
                            "message": f"Cannot make webhook '{webhook_name}' global during promotion. "
                                       f"Webhook URLs are typically environment-specific (e.g., staging vs production endpoints). "
                                       f"Please create a separate production webhook in Settings → Webhooks and use 'Use Existing'.",
                            "webhookId": mapping.staging_webhook_id,
                        }
                    )

        # Step 6: Process approver mappings
        approver_id_map: dict[str, str] = {}  # staging_id -> production_id
        now = datetime.now(UTC).isoformat()

        if request and request.approver_mappings:
            for mapping in request.approver_mappings:
                staging_id = mapping.staging_approver_id

                if mapping.action == "use_existing" and mapping.production_approver_id:
                    # Map to existing production approver
                    approver_id_map[staging_id] = mapping.production_approver_id
                    logger.info(f"Mapped approver {staging_id} -> {mapping.production_approver_id} (use_existing)")

                    # Save the link for future re-promotions
                    try:
                        staging_approver = approver_repo.get_by_id(company_id, staging_id)
                        if staging_approver:
                            old_link = staging_approver.linked_approver_id
                            staging_approver.linked_approver_id = mapping.production_approver_id
                            approver_repo.update(staging_approver)

                            if old_link and old_link != mapping.production_approver_id:
                                logger.info(f"[Promotion] Updated link: {staging_id} -> {mapping.production_approver_id} (was: {old_link})")
                            elif old_link:
                                logger.info(f"[Promotion] Confirmed link: {staging_id} -> {mapping.production_approver_id}")
                            else:
                                logger.info(f"[Promotion] Set link: {staging_id} -> {mapping.production_approver_id}")
                            logger.info("[Promotion] ✅ Link saved for re-promotion defaults")
                        else:
                            logger.error(f"[Promotion] ERROR: Staging approver {staging_id} not found")
                    except Exception as e:
                        logger.error(f"[Promotion] ERROR updating link for {staging_id}: {e}", exc_info=True)

                elif mapping.action == "create_new":
                    # Handle create_new action - multiple paths possible
                    handled = False

                    # Case 1: User already created the production approver via AddApproverModal
                    # The frontend sends productionApproverId when user clicked "Configure" and created a new approver
                    if mapping.production_approver_id:
                        existing_approver = approver_repo.get_by_id(company_id, mapping.production_approver_id)
                        if existing_approver:
                            approver_id_map[staging_id] = mapping.production_approver_id
                            logger.info(f"Using pre-created production approver {mapping.production_approver_id} for staging {staging_id}")

                            # Update staging approver with linked_approver_id for future re-promotions
                            # CRITICAL: This enables default approver mapping on re-promotion
                            try:
                                staging_approver = approver_repo.get_by_id(company_id, staging_id)
                                if staging_approver:
                                    old_link = staging_approver.linked_approver_id
                                    # Always update the link to ensure it's current
                                    staging_approver.linked_approver_id = mapping.production_approver_id
                                    approver_repo.update(staging_approver)

                                    if old_link and old_link != mapping.production_approver_id:
                                        logger.info(f"[Promotion] Updated link: {staging_id} -> {mapping.production_approver_id} (was: {old_link})")
                                    elif old_link:
                                        logger.info(f"[Promotion] Confirmed link: {staging_id} -> {mapping.production_approver_id}")
                                    else:
                                        logger.info(f"[Promotion] Set link: {staging_id} -> {mapping.production_approver_id}")
                                    logger.info("[Promotion] ✅ Link saved - re-promotion will default to 'use_existing'")
                                else:
                                    logger.error(f"[Promotion] ERROR: Could not find staging approver {staging_id} in database!")
                            except Exception as e:
                                logger.error(f"[Promotion] ERROR updating linked_approver_id for {staging_id}: {e}", exc_info=True)
                                # Don't fail the whole promotion for this
                            handled = True
                        else:
                            logger.warning(f"Pre-created approver {mapping.production_approver_id} not found, will create copy")

                    # Case 2: User provided custom details for new approver (inline creation)
                    if not handled and mapping.new_approver_name and mapping.new_approver_type:
                        prod_approver_id = f"apr_{secrets.token_urlsafe(16)}"

                        from portal.backend.src.models.approver import ApproverStatus, ApproverType
                        approver_type = ApproverType.PERSON if mapping.new_approver_type == "person" else ApproverType.SYSTEM

                        prod_approver = Approver(
                            approver_id=prod_approver_id,
                            company_id=company_id,
                            display_name=mapping.new_approver_name,
                            approver_type=approver_type,
                            status=ApproverStatus.PENDING,
                            webhook_id=mapping.new_approver_webhook_id if approver_type == ApproverType.SYSTEM else None,
                            channels=mapping.new_approver_channels or [],
                            created_at=now,
                            created_by=current_user.get("email", ""),
                            environment_id="production",
                            linked_approver_id=None,
                        )
                        approver_repo.create(prod_approver)
                        approver_id_map[staging_id] = prod_approver_id
                        logger.info(f"Created brand new production approver {prod_approver_id}: {mapping.new_approver_name}")
                        handled = True

                    # Case 3: Fallback - Create production copy of staging approver
                    if not handled:
                        staging_approver = approver_repo.get_by_id(company_id, staging_id)
                        if staging_approver:
                            prod_approver_id = f"{staging_id}-prod"

                            existing_prod = approver_repo.get_by_id(company_id, prod_approver_id)
                            if existing_prod:
                                approver_id_map[staging_id] = prod_approver_id
                                logger.info(f"Reusing existing production approver {prod_approver_id}")
                            else:
                                prod_approver = Approver(
                                    approver_id=prod_approver_id,
                                    company_id=company_id,
                                    display_name=f"{staging_approver.display_name} (Production)",
                                    approver_type=staging_approver.approver_type,
                                    status=staging_approver.status,
                                    webhook_id=None,
                                    channels=staging_approver.channels.copy() if staging_approver.channels else [],
                                    created_at=now,
                                    created_by=current_user.get("email", ""),
                                    environment_id="production",
                                    linked_approver_id=staging_id,
                                    verified_at=staging_approver.verified_at,
                                )
                                approver_repo.create(prod_approver)
                                approver_id_map[staging_id] = prod_approver_id
                                logger.info(f"Created production approver {prod_approver_id} from {staging_id}")

                                staging_approver.linked_approver_id = prod_approver_id
                                approver_repo.update(staging_approver)

                elif mapping.action == "make_global":
                    # Change staging approver to global (env=null)
                    staging_approver = approver_repo.get_by_id(company_id, staging_id)
                    if staging_approver:
                        old_environment = staging_approver.environment_id
                        staging_approver.environment_id = None
                        # Self-link: approver stays same ID but becomes global
                        staging_approver.linked_approver_id = staging_id
                        staging_approver.updated_at = now
                        approver_repo.update(staging_approver)
                        # Use same ID since it's now global
                        approver_id_map[staging_id] = staging_id
                        logger.info(f"[Promotion] Made approver {staging_id} global (env=null, self-linked)")
                        logger.info("[Promotion] ✅ Link saved for re-promotion defaults")

                        # Note: scope change notification removed - email verification
                        # is company-wide, so no additional notification needed when scope changes.
                        # Environment badges are shown on actual approval requests (Feature 001).

        # Step 7: Process webhook mappings
        webhook_id_map: dict[str, str] = {}  # staging_id -> production_id

        if request and request.webhook_mappings:
            for mapping in request.webhook_mappings:
                staging_id = mapping.staging_webhook_id

                if mapping.action == "use_existing" and mapping.production_webhook_id:
                    # Map to existing production webhook
                    webhook_id_map[staging_id] = mapping.production_webhook_id
                    logger.info(f"Mapped webhook {staging_id} -> {mapping.production_webhook_id} (use_existing)")

                elif mapping.action == "create_new":
                    # Create production copy of staging webhook
                    staging_webhook = webhook_repo.get_by_webhook_id(company_id, staging_id)
                    if staging_webhook:
                        # Generate new ID for production webhook
                        prod_webhook_id = f"whk_{secrets.token_urlsafe(16)}"

                        # Create new production webhook
                        prod_webhook = Webhook(
                            webhook_id=prod_webhook_id,
                            company_id=company_id,
                            display_name=f"{staging_webhook.display_name} (Production)",
                            description=staging_webhook.description,
                            url=staging_webhook.url,  # User should update URL after promotion
                            auth_mode=staging_webhook.auth_mode,
                            outbound_auth_type=staging_webhook.outbound_auth_type,
                            outbound_auth_value=staging_webhook.outbound_auth_value,
                            outbound_auth_header=staging_webhook.outbound_auth_header,
                            callback_secret=f"whsec_{secrets.token_urlsafe(32)}",  # New secret
                            use_outbound_secret_for_callback=staging_webhook.use_outbound_secret_for_callback,
                            require_timestamp=staging_webhook.require_timestamp,
                            timestamp_tolerance_seconds=staging_webhook.timestamp_tolerance_seconds,
                            webhook_type=staging_webhook.webhook_type,
                            environment_id="production",
                            linked_webhook_id=staging_id,  # Track link to staging
                            payload_template=staging_webhook.payload_template,
                            callback_required_fields=staging_webhook.callback_required_fields,
                            callback_required_on_reject=staging_webhook.callback_required_on_reject,
                            callback_optional_fields=staging_webhook.callback_optional_fields,
                            events=staging_webhook.events,
                            enabled=True,
                        )
                        webhook_repo.create(prod_webhook)
                        webhook_id_map[staging_id] = prod_webhook_id
                        logger.info(f"Created production webhook {prod_webhook_id} from {staging_id}")

                        # Update staging webhook with linked_webhook_id
                        staging_webhook.linked_webhook_id = prod_webhook_id
                        webhook_repo.update(staging_webhook)

                elif mapping.action == "make_global":
                    # Change staging webhook to global (env=null)
                    staging_webhook = webhook_repo.get_by_webhook_id(company_id, staging_id)
                    if staging_webhook:
                        staging_webhook.environment_id = None
                        webhook_repo.update(staging_webhook)
                        # Use same ID since it's now global
                        webhook_id_map[staging_id] = staging_id
                        logger.info(f"Made webhook {staging_id} global (env=null)")

        # Step 8: Update system approvers with mapped webhook IDs
        # If a system approver uses a staging webhook that was mapped, update its webhook_id
        if request and request.approver_mappings:
            for mapping in request.approver_mappings:
                if mapping.action == "create_new":
                    staging_id = mapping.staging_approver_id
                    prod_id = approver_id_map.get(staging_id)
                    if prod_id:
                        staging_approver = approver_repo.get_by_id(company_id, staging_id)
                        if staging_approver and staging_approver.is_system() and staging_approver.webhook_id:
                            # Check if the webhook was also mapped
                            mapped_webhook_id = webhook_id_map.get(staging_approver.webhook_id)
                            if mapped_webhook_id:
                                prod_approver = approver_repo.get_by_id(company_id, prod_id)
                                if prod_approver:
                                    prod_approver.webhook_id = mapped_webhook_id
                                    approver_repo.update(prod_approver)
                                    logger.info(f"Updated production approver {prod_id} with webhook {mapped_webhook_id}")

        # Step 9: Create or update production project
        promoted_config = config.copy()

        if production_project:
            # Update existing production project
            production_project = Project(
                project_id=production_project.project_id,
                company_id=production_project.company_id,
                environment_id="production",
                project_name=production_project.project_name,
                description=source_project.description,
                created_at=production_project.created_at,
                updated_at=now,
                config=promoted_config,
                linked_project_id=source_project.project_id,  # Bidirectional link
                total_requests=production_project.total_requests,
                active_requests=production_project.active_requests,
            )
            project_repo.update(production_project)
            action = "updated"
        else:
            # Create new production project
            new_project_id = f"proj_{secrets.token_urlsafe(16)}"
            production_project = Project(
                project_id=new_project_id,
                company_id=company_id,
                environment_id="production",
                project_name=source_project.project_name,
                description=source_project.description,
                created_at=now,
                updated_at=now,
                created_by=current_user.get("email"),
                config=promoted_config,
                linked_project_id=source_project.project_id,  # Bidirectional link
                total_requests=0,
                active_requests=0,
            )
            project_repo.create(production_project)
            action = "created"

        # Save reverse link on staging project (staging → production)
        if source_project.linked_project_id != production_project.project_id:
            source_project.linked_project_id = production_project.project_id
            source_project.updated_at = now
            project_repo.update(source_project)
            logger.info(f"[Promotion] Saved bidirectional link: {source_project.project_id} ↔ {production_project.project_id}")

        # Step 10: Copy policies to production project with mapped approvers
        policy_service = get_policy_service()
        staging_policies = policy_service.list_policies(project_id)
        logger.info(f"[Promotion] Found {len(staging_policies)} staging policies to copy from project {project_id}")

        # Validate policies after approver mapping
        # Check that resulting production policies comply with approver type rules
        phase51_issues: list[ValidationIssue] = []
        for staging_policy in staging_policies:
            # Map approvers for validation
            mapped_approvers_for_validation = [
                approver_id_map.get(aid, aid) for aid in staging_policy.approvers
            ]
            mapped_esc_for_validation = None
            if staging_policy.escalation and staging_policy.escalation.approvers:
                mapped_esc_for_validation = [
                    approver_id_map.get(aid, aid) for aid in staging_policy.escalation.approvers
                ]

            # Check approver types
            has_person = False
            has_system = False
            for approver_id in mapped_approvers_for_validation:
                approver = approver_repo.get_by_id(company_id, approver_id)
                if approver:
                    if approver.is_system():
                        has_system = True
                    else:
                        has_person = True

            # FR365: Check for mixed Person + System
            if has_person and has_system:
                phase51_issues.append(ValidationIssue(
                    field=f"policy:{staging_policy.policy_id}",
                    message=f"Policy '{staging_policy.display_name or staging_policy.policy_id}' would mix Person and System approvers after mapping. "
                            f"Use approvers of only one type per policy.",
                    severity="error",
                ))

            # FR367: System policies require escalation
            if has_system and not has_person:
                if not mapped_esc_for_validation:
                    phase51_issues.append(ValidationIssue(
                        field=f"policy:{staging_policy.policy_id}",
                        message=f"Policy '{staging_policy.display_name or staging_policy.policy_id}' is a System Approver policy but has no escalation. "
                                f"Add a Person approver as escalation target in staging before promoting.",
                        severity="error",
                    ))
                else:
                    # FR366: Escalation targets must be Person only
                    for esc_approver_id in mapped_esc_for_validation:
                        esc_approver = approver_repo.get_by_id(company_id, esc_approver_id)
                        if esc_approver and esc_approver.is_system():
                            phase51_issues.append(ValidationIssue(
                                field=f"policy:{staging_policy.policy_id}",
                                message=f"Policy '{staging_policy.display_name or staging_policy.policy_id}' has System approver as escalation target. "
                                        f"Escalation targets must be Person approvers only.",
                                severity="error",
                            ))

            # FR365: System policies must have exactly 1 approver
            if has_system and len(mapped_approvers_for_validation) > 1:
                phase51_issues.append(ValidationIssue(
                    field=f"policy:{staging_policy.policy_id}",
                    message=f"Policy '{staging_policy.display_name or staging_policy.policy_id}' would have multiple System approvers after mapping. "
                            f"System Approver policies can only have one approver.",
                    severity="error",
                ))

        # If any Phase 51 validation errors, block promotion
        if phase51_issues:
            logger.warning(f"[Promotion] Phase 51 validation failed with {len(phase51_issues)} issues")
            all_issues = issues + phase51_issues
            return PromoteProjectResponse(
                message="Promotion blocked: Policy configuration would violate approver type rules",
                project_id=production_project.project_id if production_project else "",
                source_project_id=project_id,
                validation_result=ValidationResult(
                    success=False,
                    issues=all_issues,
                ),
            )

        for staging_policy in staging_policies:
            logger.info(f"[Promotion] Processing staging policy '{staging_policy.policy_id}' with {len(staging_policy.approvers)} approvers")
            # Map approver IDs from staging to production
            mapped_approvers = []
            for approver_id in staging_policy.approvers:
                # Use mapped ID if available, otherwise keep original (for global approvers)
                mapped_id = approver_id_map.get(approver_id, approver_id)
                mapped_approvers.append(mapped_id)

            # Map escalation approvers if present
            mapped_escalation = None
            if staging_policy.escalation and staging_policy.escalation.approvers:
                mapped_esc_approvers = []
                for approver_id in staging_policy.escalation.approvers:
                    mapped_id = approver_id_map.get(approver_id, approver_id)
                    mapped_esc_approvers.append(mapped_id)

                from portal.backend.src.models.policy import EscalationConfig
                mapped_escalation = EscalationConfig(
                    approvers=mapped_esc_approvers,
                    timeout_minutes=staging_policy.escalation.timeout_minutes,
                    auto_escalate=staging_policy.escalation.auto_escalate,
                )

            # Create or update production policy (policies are project-scoped)
            # First promotion: CREATE new policy
            # Re-promotion: UPDATE existing policy with new approvers
            try:
                existing_policy = policy_service.get_policy(
                    production_project.project_id,
                    staging_policy.policy_id
                )
                # Policy exists - UPDATE it
                logger.info(f"Policy '{staging_policy.policy_id}' exists, updating...")
                policy_service.update_policy(
                    company_id=company_id,
                    project_id=production_project.project_id,
                    policy_id=staging_policy.policy_id,
                    display_name=staging_policy.display_name,
                    description=staging_policy.description,
                    approvers=mapped_approvers,
                    escalation=mapped_escalation,
                    urgency=staging_policy.urgency,
                    is_default=staging_policy.is_default,
                )
                logger.info(f"Updated production policy '{staging_policy.policy_id}' with {len(mapped_approvers)} mapped approvers")
            except (ValueError, KeyError, LookupError, PolicyNotFoundError) as e:
                # Policy doesn't exist - CREATE it
                logger.info(f"Policy '{staging_policy.policy_id}' not found ({e.__class__.__name__}), creating...")
                policy_service.create_policy(
                    company_id=company_id,
                    project_id=production_project.project_id,
                    policy_id=staging_policy.policy_id,
                    display_name=staging_policy.display_name,
                    approvers=mapped_approvers,
                    created_by=current_user.get("email", ""),
                    description=staging_policy.description,
                    escalation=mapped_escalation,
                    urgency=staging_policy.urgency,
                    is_default=staging_policy.is_default,
                )
                logger.info(f"Created production policy '{staging_policy.policy_id}' with {len(mapped_approvers)} mapped approvers")

        # Step 11 - Soft-delete orphaned policies (in prod but not in staging)
        deleted_policy_count = 0
        staging_policy_ids = {p.policy_id for p in staging_policies}
        prod_policies = policy_service.list_policies(production_project.project_id)
        orphaned_policies = [p for p in prod_policies if p.policy_id not in staging_policy_ids]

        if orphaned_policies:
            # Validate confirmation flag
            confirm_deletion = request.confirm_policy_deletion if request else False
            if not confirm_deletion:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={
                        "error": "orphaned_policies_require_confirmation",
                        "message": f"Found {len(orphaned_policies)} policies in production that no longer exist in staging. "
                                   f"These will be removed during promotion. Set confirmPolicyDeletion=true to proceed.",
                        "orphanedPolicies": [
                            {"policyId": p.policy_id, "policyName": p.display_name}
                            for p in orphaned_policies
                        ],
                    }
                )

            # Soft-delete orphaned policies
            for orphaned_policy in orphaned_policies:
                try:
                    policy_service.delete_policy(
                        production_project.project_id,
                        orphaned_policy.policy_id,
                        removed_by=current_user.get("email", ""),
                    )
                    deleted_policy_count += 1
                    logger.info(f"[Promotion] Soft-deleted orphaned policy '{orphaned_policy.policy_id}' from production")

                    # Log audit entry for policy deletion during promotion
                    try:
                        activity_service.log_policy_deleted(
                            company_id=company_id,
                            user_id=current_user["user_id"],
                            user_email=current_user["email"],
                            project_id=production_project.project_id,
                            policy_id=orphaned_policy.policy_id,
                            display_name=f"{orphaned_policy.display_name} (removed during promotion)",
                        )
                    except Exception as audit_err:
                        logger.warning(f"[Promotion] Failed to log policy deletion audit: {audit_err}")

                except Exception as e:
                    logger.error(f"[Promotion] Failed to delete orphaned policy '{orphaned_policy.policy_id}': {e}")

        logger.info(
            f"Project promoted: {project_id} -> {production_project.project_id}",
            extra={
                "company_id": company_id,
                "source_project_id": project_id,
                "target_project_id": production_project.project_id,
                "action": action,
                "approvers_mapped": len(approver_id_map),
                "webhooks_mapped": len(webhook_id_map),
                "policies_copied": len(staging_policies),
                "policies_deleted": deleted_policy_count,
            }
        )

        # Log project promotion activity - logs TWO entries
        try:
            activity_service.log_project_promoted(
                company_id=company_id,
                user_id=current_user["user_id"],
                user_email=current_user["email"],
                source_project_id=project_id,
                source_project_name=source_project.project_name,
                target_project_id=production_project.project_id,
                target_project_name=production_project.project_name,
                target_action=action,  # "created" or "updated"
                from_environment="staging",
                to_environment="production",
            )
        except Exception as e:
            logger.warning(f"Failed to log project promotion activity: {e}")

        return PromoteProjectResponse(
            message=f"Configuration promoted to production successfully ({action})",
            project_id=production_project.project_id,
            source_project_id=project_id,
            validation_result=validation_result
        )

    except HTTPException:
        raise

    except Exception as e:
        logger.error(f"Failed to promote project {project_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to promote project: {e}"
        )


# ============================================================================
# DELETE /projects/:id (Delete)
# ============================================================================


@router.delete("/{project_id}", response_model=DeleteProjectResponse)
async def delete_project(
    project_id: str,
    current_user: dict = Depends(get_current_user)
) -> DeleteProjectResponse:
    """
    Delete project.

    Hard delete. Should validate no active requests exist before deletion.

    Args:
        project_id: Project ID
        current_user: Current user from JWT

    Returns:
        Success message

    Raises:
        403 Forbidden: No access to project's environment or coder role
        404 Not Found: Project not found
        500 Internal Server Error: Database error
    """
    # Block coders from project endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        # Get existing project to find environment_id
        existing = project_repo.find_by_project_id(current_user["company_id"], project_id)

        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Project {project_id} not found"
            )

        # Validate environment access
        validate_environment_access(current_user, existing.environment_id)

        # Delete project
        project_repo.delete(current_user["company_id"], existing.environment_id, project_id)

        # Log activity
        activity_service.log_project_deleted(
            company_id=current_user["company_id"],
            user_id=current_user["user_id"],
            user_email=current_user["email"],
            project_id=project_id,
            project_name=existing.project_name,
            environment=existing.environment_id,
        )

        logger.info(
            f"Project deleted: {project_id}",
            extra={"company_id": current_user["company_id"], "project_id": project_id}
        )

        return DeleteProjectResponse(message=f"Project {project_id} deleted successfully")

    except HTTPException:
        raise

    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))

    except Exception as e:
        logger.error(f"Failed to delete project {project_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete project: {e}"
        )


# ============================================================================
# POST /projects/:id/test-approval (Test Approval Flow)
# ============================================================================


class TestApprovalRequest(BaseModel):
    """Request to test approval flow via Gateway."""

    model_config = {"populate_by_name": True}

    api_key: str = Field(
        ...,
        alias="apiKey",
        description="API key to authenticate with Gateway"
    )
    test_method: str | None = Field(
        default="python_sdk",
        alias="testMethod",
        description="Test execution method: python_sdk or javascript_sdk"
    )
    policy_id: str | None = Field(
        default=None,
        alias="policyId",
        description="Policy ID to use (optional, will use default policy if not specified)"
    )
    title: str = Field(
        default="Test Approval Request",
        min_length=1,
        max_length=200,
        description="Request title shown in notifications"
    )
    description: str | None = Field(
        default=None,
        max_length=1000,
        description="Optional description for context"
    )
    payload: dict[str, Any] = Field(
        default_factory=lambda: {"action": "test", "source": "portal"},
        description="Sample payload (JSON object)"
    )
    urgency: str | None = Field(
        default=None,
        description="Urgency level: critical, standard, extended (uses policy default if not specified)"
    )
    callback_url: str | None = Field(
        default=None,
        alias="callbackUrl",
        description="Optional callback URL for agent resumption (advanced feature)"
    )
    callback_secret: str | None = Field(
        default=None,
        alias="callbackSecret",
        description="Optional secret for HMAC signature verification of callbacks"
    )


class CodeSnippet(BaseModel):
    """Code snippet for integration."""

    language: str = Field(..., description="Programming language")
    label: str = Field(..., description="Display label")
    code: str = Field(..., description="Code snippet")


class WebhookApproverInfo(BaseModel):
    """Info about a webhook/system approver that was notified."""

    model_config = {"populate_by_name": True}

    webhook_id: str = Field(..., alias="webhookId", description="Webhook ID")
    display_name: str = Field(..., alias="displayName", description="Display name")


class TestApprovalResponse(BaseModel):
    """Response from test approval flow."""

    model_config = {"populate_by_name": True}

    success: bool = Field(..., description="Whether the test succeeded")
    request_id: str | None = Field(
        default=None, alias="requestId", description="Gateway request ID"
    )
    status: str | None = Field(default=None, description="Request status")
    assignees: list[str] | None = Field(
        default=None, description="Notification recipients"
    )
    webhook_approvers: list[WebhookApproverInfo] = Field(
        default_factory=list, alias="webhookApprovers",
        description="Webhook/System approvers that were notified (for callback testing)"
    )
    approval_link: str | None = Field(
        default=None, alias="approvalLink", description="Link to approve/reject"
    )
    error: str | None = Field(default=None, description="Error message if failed")
    code_snippets: list[CodeSnippet] = Field(
        default_factory=list, alias="codeSnippets", description="Integration code examples"
    )


class TestWebhookCallbackRequest(BaseModel):
    """Request to test webhook callback (System Approver decision)."""

    model_config = {"populate_by_name": True}

    request_id: str = Field(
        ...,
        alias="requestId",
        description="Request ID from the test approval"
    )
    decision: str = Field(
        ...,
        description="Decision: approved or rejected"
    )
    decided_by: str = Field(
        ...,
        alias="decidedBy",
        description="Who made the decision"
    )
    reason: str | None = Field(
        default=None,
        description="Reason for decision (required for rejection)"
    )


class TestWebhookCallbackResponse(BaseModel):
    """Response from webhook callback test."""

    success: bool = Field(..., description="Whether the test succeeded")
    message: str = Field(..., description="Result message")


def _generate_code_snippets(
    gateway_url: str,
    project_id: str,
    policy_id: str | None,
    title: str,
    description: str | None,
    payload: dict[str, Any],
    urgency: str | None,
    test_method: str = "python_sdk",
) -> list[CodeSnippet]:
    """
    Generate integration code snippets for Python and JavaScript SDKs and REST API.

    Args:
        test_method: Test method used (python_sdk or javascript_sdk) - used for logging only
    """

    # Build the request body
    request_body = {
        "projectId": project_id,
        "title": title,
        "payload": payload,
    }
    if policy_id:
        request_body["policyId"] = policy_id
    if description:
        request_body["description"] = description
    if urgency:
        request_body["urgency"] = urgency

    # Format payload for display
    import json
    payload_str = json.dumps(payload, indent=2)
    payload_str_js = json.dumps(payload, indent=4)

    # Determine if this is a production environment
    # Show production URL for external users, dev/staging URL for Lassare team
    is_production = "api.lassare.com" in gateway_url
    display_url = "https://api.lassare.com" if is_production else gateway_url
    env_note = "" if is_production else f"\n# NOTE: For Lassare team - Using {gateway_url}\n# External users should use https://api.lassare.com\n"

    # Python snippet (raw API - async/non-blocking)
    python_code = f'''{env_note}# RAW API (async) - Returns immediately, you must poll for decision
# For blocking behavior, use the Lassare SDK instead (see "Python SDK" tab)

import requests
import time

GATEWAY_URL = "{display_url}"
API_KEY = "your_api_key_here"  # Replace with your actual API key

def create_approval_request(payload: dict) -> dict:
    """
    Create an approval request (NON-BLOCKING).

    Returns immediately with request ID. You must poll for the decision
    or configure a callback URL to receive the decision asynchronously.
    """
    response = requests.post(
        f"{{GATEWAY_URL}}/v1/pause",
        headers={{
            "Authorization": f"Bearer {{API_KEY}}",
            "Content-Type": "application/json",
        }},
        json={{
            "projectId": "{project_id}",'''

    if policy_id:
        python_code += f'''
            "policyId": "{policy_id}",'''
    else:
        python_code += '''
            # "policyId": "pol_xyz",  # Optional: omit to use default policy'''

    python_code += f'''
            "title": "{title}",'''

    if description:
        python_code += f'''
            "description": "{description}",'''

    if urgency:
        python_code += f'''
            "urgency": "{urgency}",'''

    python_code += f'''
            "payload": payload,
        }},
    )
    response.raise_for_status()
    return response.json()


def poll_for_decision(request_id: str, timeout: int = 300, interval: int = 5) -> dict:
    """Poll until a decision is made or timeout is reached."""
    start = time.time()
    while time.time() - start < timeout:
        response = requests.get(
            f"{{GATEWAY_URL}}/v1/requests/{{request_id}}",
            headers={{"Authorization": f"Bearer {{API_KEY}}"}},
        )
        response.raise_for_status()
        result = response.json()
        if result["status"] != "pending":
            return result  # Decision made: approved, rejected, or expired
        time.sleep(interval)
    raise TimeoutError(f"No decision after {{timeout}}s")


# Example usage
result = create_approval_request({payload_str})
request_id = result["requestId"]
print(f"Request created: {{request_id}}")
print(f"Status: {{result['status']}}")  # Will be "pending"

# Poll for decision (or use callbackUrl for async notification)
decision = poll_for_decision(request_id)
print(f"Decision: {{decision['status']}} by {{decision.get('decidedBy', 'N/A')}}")'''

    # JavaScript/Node.js snippet (raw API - async/non-blocking)
    env_note_js = "" if is_production else f"// NOTE: For Lassare team - Using {gateway_url}\n// External users should use https://api.lassare.com\n\n"
    js_code = f'''{env_note_js}// RAW API (async) - Returns immediately, you must poll for decision
// For blocking behavior, use the Lassare SDK instead (see "JavaScript SDK" tab)

const GATEWAY_URL = "{display_url}";
const API_KEY = "your_api_key_here"; // Replace with your actual API key

async function createApprovalRequest(payload) {{
    /**
     * Create an approval request (NON-BLOCKING).
     *
     * Returns immediately with request ID. You must poll for the decision
     * or configure a callbackUrl to receive the decision asynchronously.
     */
    const response = await fetch(`${{GATEWAY_URL}}/v1/pause`, {{
        method: "POST",
        headers: {{
            "Authorization": `Bearer ${{API_KEY}}`,
            "Content-Type": "application/json",
        }},
        body: JSON.stringify({{
            projectId: "{project_id}",'''

    if policy_id:
        js_code += f'''
            policyId: "{policy_id}",'''
    else:
        js_code += '''
            // policyId: "pol_xyz",  // Optional: omit to use default policy'''

    js_code += f'''
            title: "{title}",'''

    if description:
        js_code += f'''
            description: "{description}",'''

    if urgency:
        js_code += f'''
            urgency: "{urgency}",'''

    js_code += f'''
            payload: payload,
        }}),
    }});

    if (!response.ok) {{
        throw new Error(`Request failed: ${{response.status}}`);
    }}

    return response.json();
}}

async function pollForDecision(requestId, timeoutMs = 300000, intervalMs = 5000) {{
    /** Poll until a decision is made or timeout is reached. */
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {{
        const response = await fetch(`${{GATEWAY_URL}}/v1/requests/${{requestId}}`, {{
            headers: {{ "Authorization": `Bearer ${{API_KEY}}` }},
        }});
        if (!response.ok) throw new Error(`Poll failed: ${{response.status}}`);
        const result = await response.json();
        if (result.status !== "pending") {{
            return result; // Decision made: approved, rejected, or expired
        }}
        await new Promise(r => setTimeout(r, intervalMs));
    }}
    throw new Error(`No decision after ${{timeoutMs}}ms`);
}}

// Example usage
const result = await createApprovalRequest({payload_str_js});
const requestId = result.requestId;
console.log(`Request created: ${{requestId}}`);
console.log(`Status: ${{result.status}}`); // Will be "pending"

// Poll for decision (or use callbackUrl for async notification)
const decision = await pollForDecision(requestId);
console.log(`Decision: ${{decision.status}} by ${{decision.decidedBy || "N/A"}}`);'''

    # cURL snippet (raw API - async/non-blocking)
    curl_note = "" if is_production else f"# NOTE: For Lassare team - Using {gateway_url}\n# External users should use https://api.lassare.com\n\n"

    # Build the request body as a comment hint if policy_id is None
    policy_hint = ""
    if not policy_id:
        policy_hint = "# Optional: omit policyId to use default policy\n"

    curl_code = f'''{curl_note}# RAW API (async) - Returns immediately, you must poll for decision
# For blocking behavior, use the Python or JavaScript SDK instead

{policy_hint}# Step 1: Create the approval request
curl -X POST "{display_url}/v1/pause" \\
  -H "Authorization: Bearer YOUR_API_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{{
    "projectId": "{project_id}",'''

    if policy_id:
        curl_code += f'''
    "policyId": "{policy_id}",'''

    curl_code += f'''
    "title": "{title}",'''

    if description:
        curl_code += f'''
    "description": "{description}",'''

    if urgency:
        curl_code += f'''
    "urgency": "{urgency}",'''

    curl_code += f'''
    "payload": {json.dumps(payload)}
  }}'

# Response will include: {{"requestId": "req_xxx", "status": "pending", ...}}

# Step 2: Poll for decision (replace REQUEST_ID with actual ID from step 1)
curl -X GET "{display_url}/v1/requests/REQUEST_ID" \\
  -H "Authorization: Bearer YOUR_API_KEY"

# Repeat Step 2 until status is "approved", "rejected", or "expired"'''

    # Python SDK snippet (using Lassare SDK)
    # Determine WebSocket URL for snippets (production: wss://ws.lassare.com)
    ws_display_url = "wss://ws.lassare.com" if is_production else "wss://ws-dev.lassare.com"

    ws_url_python = f'\n    ws_url="{ws_display_url}",' if not is_production else ""

    python_sdk_code = f'''{env_note}# Using Lassare Python SDK (recommended)
# Install: pip install lassare

from lassare import LassareClient, PauseRequest, RequestStatus

# Initialize client with API key
client = LassareClient({ws_url_python}
    api_key="your_api_key_here"  # Your Lassare API key (lsk_...)
)

# Use context manager for automatic connect/disconnect
with client:
    # This call BLOCKS until a human approves, rejects, or it expires.
    # Your agent code will pause here and wait for the decision.
    decision = client.pause_for_human(PauseRequest(
        project_id="{project_id}",'''

    if policy_id:
        python_sdk_code += f'''
        policy_id="{policy_id}",'''
    else:
        python_sdk_code += '''
        # policy_id="pol_xyz",  # Optional: omit to use default policy'''

    python_sdk_code += f'''
        title="{title}",'''

    if description:
        python_sdk_code += f'''
        description="{description}",'''

    python_sdk_code += f'''
        payload={payload_str},'''

    if urgency:
        python_sdk_code += f'''
        urgency="{urgency}",'''

    python_sdk_code += '''
    ))

    # Code only reaches here AFTER human decision - no polling needed!
    if decision.status == RequestStatus.APPROVED:
        print(f"Approved by {{decision.decided_by}}!")
        # Continue with your action...
    elif decision.status == RequestStatus.REJECTED:
        print(f"Rejected: {{decision.comment}}")
        # Handle rejection...
    else:  # EXPIRED
        print("Request expired without decision")
        # Handle timeout...'''

    # JavaScript SDK snippet (using Lassare SDK)
    # Use same ws_display_url as Python SDK
    ws_display_url_js = "wss://ws.lassare.com" if is_production else "wss://ws-dev.lassare.com"

    ws_url_js = f'wsUrl: "{ws_display_url_js}",\n    ' if not is_production else ""

    js_sdk_code = f'''{env_note_js}// Using Lassare JavaScript SDK (recommended)
// Install: npm install @lassare/sdk

import {{ LassareClient, RequestStatus }} from '@lassare/sdk';

// Initialize client with API key
const client = new LassareClient({{
    {ws_url_js}apiKey: "your_api_key_here"  // Your Lassare API key (lsk_...)
}});

// Connect to WebSocket
await client.connect();

try {{
    // This call BLOCKS until a human approves, rejects, or it expires.
    // Your agent code will pause here and wait for the decision.
    const decision = await client.pauseForHuman({{
        projectId: "{project_id}",'''

    if policy_id:
        js_sdk_code += f'''
        policyId: "{policy_id}",'''
    else:
        js_sdk_code += '''
        // policyId: "pol_xyz",  // Optional: omit to use default policy'''

    js_sdk_code += f'''
        title: "{title}",'''

    if description:
        js_sdk_code += f'''
        description: "{description}",'''

    js_sdk_code += f'''
        payload: {payload_str_js},'''

    if urgency:
        js_sdk_code += f'''
        urgency: "{urgency}",'''

    js_sdk_code += '''
    }});

    // Code only reaches here AFTER human decision - no polling needed!
    if (decision.status === RequestStatus.APPROVED) {{
        console.log(`Approved by ${{decision.decidedBy}}!`);
        // Continue with your action...
    }} else if (decision.status === RequestStatus.REJECTED) {{
        console.log(`Rejected: ${{decision.comment}}`);
        // Handle rejection...
    }} else {{ // EXPIRED
        console.log("Request expired without decision");
        // Handle timeout...
    }}
}} finally {{
    // Always disconnect when done
    await client.disconnect();
}}'''

    # Return SDK snippets only
    # REST API kept for internal use but not documented/exposed to users
    return [
        CodeSnippet(language="python", label="Python SDK", code=python_sdk_code),
        CodeSnippet(language="javascript", label="JavaScript SDK", code=js_sdk_code),
    ]


@router.post("/{project_id}/test-approval", response_model=TestApprovalResponse)
async def test_approval_flow(
    project_id: str,
    request: TestApprovalRequest,
    current_user: dict = Depends(get_current_user),
) -> TestApprovalResponse:
    """
    Test the approval flow by sending a test request to Gateway.

    This endpoint allows developers to test their Lassare integration before
    going live. It sends a real request to the Gateway which will:
    1. Resolve approvers based on policy_id or project configuration
    2. Send notifications to all configured channels (Slack, Email)
    3. Return a request ID and approval link

    The response includes code snippets showing how to integrate this
    call in Python and JavaScript.

    Args:
        project_id: Project ID
        request: Test approval request with API key and parameters
        current_user: Current user from JWT

    Returns:
        TestApprovalResponse with request details and code snippets

    Raises:
        403 Forbidden: No access to project's environment or coder role
        404 Not Found: Project not found
        502 Bad Gateway: Gateway request failed
    """
    # Block coders from project endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        # Get project to validate access
        existing = project_repo.find_by_project_id(current_user["company_id"], project_id)

        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Project {project_id} not found"
            )

        # Validate environment access
        validate_environment_access(current_user, existing.environment_id)

        # Get Gateway URL from settings
        settings = get_portal_settings()
        gateway_url = settings.gateway_api_url

        # Generate code snippets (regardless of success/failure)
        code_snippets = _generate_code_snippets(
            gateway_url=gateway_url,
            project_id=project_id,
            policy_id=request.policy_id,
            title=request.title,
            description=request.description,
            payload=request.payload,
            urgency=request.urgency,
            test_method=request.test_method or "python_sdk",
        )

        # Build Gateway request
        gateway_payload: dict[str, Any] = {
            "projectId": project_id,
            "title": request.title,
            "payload": request.payload,
        }
        if request.policy_id:
            gateway_payload["policyId"] = request.policy_id
        if request.description:
            gateway_payload["description"] = request.description
        if request.urgency:
            gateway_payload["urgency"] = request.urgency
        if request.callback_url:
            gateway_payload["callbackUrl"] = request.callback_url
        if request.callback_secret:
            gateway_payload["callbackSecret"] = request.callback_secret

        # Execute test based on selected method
        test_method = request.test_method or "python_sdk"

        # Call Gateway
        try:
            if test_method == "python_sdk":
                # Use Lassare Python SDK with WebSocket transport
                from lassare import LassareWebSocketClient, PauseRequest
                from lassare import Urgency as LassareUrgency
                from lassare import WebSocketError, AuthenticationError as WSAuthError

                logger.info(f"Testing with Python SDK (WebSocket) for project {project_id}")

                # Get WebSocket URL from settings
                ws_url = settings.gateway_ws_url

                client = LassareWebSocketClient(
                    ws_url=ws_url,
                    api_key=request.api_key
                )

                # Map urgency string to SDK enum
                urgency_map = {
                    "critical": LassareUrgency.CRITICAL,
                    "standard": LassareUrgency.STANDARD,
                    "extended": LassareUrgency.EXTENDED,
                }
                sdk_urgency = urgency_map.get(request.urgency or "standard", LassareUrgency.STANDARD)

                pause_req = PauseRequest(
                    project_id=project_id,
                    policy_id=request.policy_id,
                    title=request.title,
                    description=request.description,
                    payload=request.payload,
                    urgency=sdk_urgency,
                    callback_url=request.callback_url,
                    callback_secret=request.callback_secret,
                )

                # Execute SDK call - create request, return immediately (frontend polls for status)
                try:
                    # Connect and create request
                    client.connect()
                    response = client.create_approval_request(pause_req)

                    logger.info(
                        f"Test approval request created via WebSocket SDK: {response.request_id}",
                        extra={
                            "project_id": project_id,
                            "request_id": response.request_id,
                            "user_id": current_user["user_id"],
                        },
                    )

                    # Resolve assignee IDs to display names
                    raw_assignees = response.assignees or []
                    display_names = resolve_assignee_display_names(
                        raw_assignees, current_user["company_id"]
                    )
                    webhook_approvers = extract_webhook_approvers(
                        raw_assignees, current_user["company_id"]
                    )

                    return TestApprovalResponse(
                        success=True,
                        request_id=response.request_id,
                        status=response.status,
                        assignees=display_names,
                        webhook_approvers=[
                            WebhookApproverInfo(webhook_id=w["webhook_id"], display_name=w["display_name"])
                            for w in webhook_approvers
                        ],
                        approval_link=None,
                        code_snippets=code_snippets,
                    )
                except WSAuthError:
                    return TestApprovalResponse(
                        success=False,
                        error="Invalid or expired API key. Please check your API key and try again.",
                        code_snippets=code_snippets,
                    )
                except WebSocketError as ws_error:
                    logger.error(f"WebSocket SDK test failed: {ws_error}", exc_info=True)
                    error_msg = str(ws_error)
                    error_code = getattr(ws_error, 'error_code', None)

                    if error_code == "INVALID_PROJECT":
                        error_msg = "Project not found. Please verify your configuration."
                    elif error_code == "INVALID_POLICY":
                        error_msg = "Policy not found. Please verify your configuration."
                    elif "connection" in error_msg.lower() or "timeout" in error_msg.lower():
                        error_msg = "Failed to connect to Gateway. Please try again."

                    return TestApprovalResponse(
                        success=False,
                        error=error_msg,
                        code_snippets=code_snippets,
                    )
                except Exception as sdk_error:
                    logger.error(f"SDK test failed: {sdk_error}", exc_info=True)
                    return TestApprovalResponse(
                        success=False,
                        error=f"Request failed: {str(sdk_error)}",
                        code_snippets=code_snippets,
                    )
                finally:
                    # Always disconnect WebSocket
                    try:
                        client.disconnect()
                    except Exception:
                        pass

            elif test_method == "javascript_sdk":
                # JavaScript SDK needs to be built and integrated into frontend
                # Current limitation: Backend can't execute JS SDK (would need Node.js runtime)
                return TestApprovalResponse(
                    success=False,
                    error=(
                        "\n"
                        "The JavaScript SDK is fully functional and ready to use in your application.\n\n"
                        "However, testing it through this portal requires a browser environment, "
                        "which is not available in the backend.\n\n"
                        "This feature is coming soon.\n\n"
                        "For now, please use Python SDK or Direct API to test your workflow."
                    ),
                    code_snippets=code_snippets,
                )

            # Invalid test method
            else:
                return TestApprovalResponse(
                    success=False,
                    error=f"Unknown test method: {test_method}. Use 'python_sdk' or 'javascript_sdk'.",
                    code_snippets=code_snippets,
                )

        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error during test method execution: {e}", exc_info=True)
            return TestApprovalResponse(
                success=False,
                error=f"Test method execution failed: {e}",
                code_snippets=code_snippets,
            )

    except HTTPException:
        raise

    except Exception as e:
        logger.error(f"Failed to test approval flow: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to test approval flow: {e}"
        )


# ============================================================================
# GET /projects/:id/request-status/:request_id (Get Request Status for Polling)
# ============================================================================


class RequestStatusResponse(BaseModel):
    """Response for request status check."""

    model_config = {"populate_by_name": True}

    request_id: str = Field(..., alias="requestId", description="Request ID")
    status: str = Field(..., description="Current status: pending, approved, rejected, expired")
    decided_by: str | None = Field(default=None, alias="decidedBy", description="Who made the decision")
    decided_at: str | None = Field(default=None, alias="decidedAt", description="When decision was made")
    comment: str | None = Field(default=None, description="Decision comment/reason")


@router.get("/{project_id}/request-status/{request_id}", response_model=RequestStatusResponse)
async def get_request_status(
    project_id: str,
    request_id: str,
    api_key: str = Query(..., alias="apiKey", description="API key for Gateway authentication"),
    current_user: dict = Depends(get_current_user),
) -> RequestStatusResponse:
    """
    Get the current status of an approval request.

    This endpoint is used by the Portal UI to poll for status updates
    after creating a test request. It proxies to the Gateway API.

    Args:
        project_id: Project ID
        request_id: Request ID to check
        api_key: API key for Gateway authentication
        current_user: Current user from JWT

    Returns:
        RequestStatusResponse with current status

    Raises:
        403 Forbidden: No access to project's environment or coder role
        404 Not Found: Project or request not found
        502 Bad Gateway: Gateway request failed
    """
    # Block coders from project endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        # Get project to validate access
        existing = project_repo.find_by_project_id(current_user["company_id"], project_id)

        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Project {project_id} not found"
            )

        # Validate environment access
        validate_environment_access(current_user, existing.environment_id)

        # Get Gateway URL from settings
        settings = get_portal_settings()
        gateway_url = settings.gateway_api_url

        # Call Gateway to get status
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                f"{gateway_url}/v1/requests/{request_id}",
                headers={
                    "Authorization": f"Bearer {api_key}",
                },
            )

            if response.status_code == 200:
                result = response.json()
                return RequestStatusResponse(
                    request_id=result.get("requestId", request_id),
                    status=result.get("status", "unknown"),
                    decided_by=result.get("decidedBy"),
                    decided_at=result.get("decidedAt"),
                    comment=result.get("comment"),
                )
            elif response.status_code == 404:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Request {request_id} not found"
                )
            else:
                error_detail = response.text
                try:
                    error_json = response.json()
                    error_detail = error_json.get("detail", error_detail)
                except Exception:
                    pass
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=f"Gateway error ({response.status_code}): {error_detail}"
                )

    except HTTPException:
        raise

    except httpx.TimeoutException:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Gateway request timed out"
        )

    except Exception as e:
        logger.error(f"Failed to get request status: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get request status: {e}"
        )


@router.post("/{project_id}/test-webhook-callback", response_model=TestWebhookCallbackResponse)
async def test_webhook_callback(
    project_id: str,
    request: TestWebhookCallbackRequest,
    current_user: dict = Depends(get_current_user),
) -> TestWebhookCallbackResponse:
    """
    Test webhook callback by simulating a System Approver sending a decision back to Lassare.

    This endpoint:
    1. Looks up the webhook configuration to get the callback secret
    2. Builds an HMAC-signed request
    3. Calls Gateway's POST /v1/webhooks/decisions/{webhook_id} with {"test": true}
    4. Returns the signature validation result

    Args:
        project_id: Project ID
        request: Webhook callback test request
        current_user: Current user from JWT

    Returns:
        TestWebhookCallbackResponse with validation result

    Raises:
        403 Forbidden: No access to project's environment or coder role
        404 Not Found: Project or webhook not found
        502 Bad Gateway: Gateway request failed
    """
    # Block coders from project endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        # Get project to validate access
        existing = project_repo.find_by_project_id(current_user["company_id"], project_id)

        if not existing:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Project {project_id} not found"
            )

        # Validate environment access
        validate_environment_access(current_user, existing.environment_id)

        # Get all webhooks for this company
        webhooks = webhook_repo.list_by_company(current_user["company_id"])

        if not webhooks:
            return TestWebhookCallbackResponse(
                success=False,
                message="No webhooks configured for this company"
            )

        # For now, use the first webhook (can be enhanced to select specific webhook)
        webhook = webhooks[0]
        webhook_id = webhook.webhook_id

        # Get webhook secret for callback authentication
        # If use_outbound_secret_for_callback is true, use outbound_auth_value
        # Otherwise, use callback_secret
        if webhook.use_outbound_secret_for_callback and webhook.outbound_auth_value:
            callback_secret = webhook.outbound_auth_value
        else:
            callback_secret = webhook.callback_secret

        if not callback_secret:
            return TestWebhookCallbackResponse(
                success=False,
                message="Webhook has no callback secret configured"
            )

        # Build the callback payload
        callback_payload = {
            "requestId": request.request_id,
            "decision": request.decision,
            "decidedBy": request.decided_by,
            "test": True  # This flag tells Gateway to validate signature without recording decision
        }

        if request.reason:
            callback_payload["reason"] = request.reason

        # Generate HMAC signature (same format as Gateway expects)
        timestamp = str(int(time.time()))
        payload_json = json.dumps(callback_payload, separators=(',', ':'))

        # Create signature string: {timestamp}.{payload_json}
        sig_string = f"{timestamp}.{payload_json}"
        signature = hmac.new(
            callback_secret.encode('utf-8'),
            sig_string.encode('utf-8'),
            hashlib.sha256
        ).hexdigest()

        # Build signature header (Lassare format: t={timestamp},v1={signature})
        signature_header = f"t={timestamp},v1={signature}"

        # Get Gateway URL from settings
        settings = get_portal_settings()
        gateway_url = settings.gateway_api_url

        # Call Gateway webhook decision endpoint
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    f"{gateway_url}/v1/webhooks/decisions/{webhook_id}",
                    headers={
                        "Content-Type": "application/json",
                        "X-Lassare-Signature": signature_header,
                    },
                    json=callback_payload,
                )

                if response.status_code == 200:
                    result = response.json()
                    logger.info(
                        f"Webhook callback test successful for webhook {webhook_id}",
                        extra={
                            "webhook_id": webhook_id,
                            "request_id": request.request_id,
                            "user_id": current_user["user_id"],
                        },
                    )

                    return TestWebhookCallbackResponse(
                        success=True,
                        message=f"Signature validated successfully! Gateway confirmed HMAC signature is correct for webhook '{webhook.display_name}'."
                    )
                else:
                    # Gateway returned an error
                    error_detail = response.text
                    try:
                        error_json = response.json()
                        error_detail = error_json.get("detail", error_detail)
                    except Exception:
                        pass

                    logger.warning(
                        f"Gateway webhook callback test failed: {response.status_code} - {error_detail}",
                        extra={
                            "webhook_id": webhook_id,
                            "request_id": request.request_id,
                            "status_code": response.status_code,
                            "user_id": current_user["user_id"],
                        },
                    )

                    return TestWebhookCallbackResponse(
                        success=False,
                        message=f"Gateway error ({response.status_code}): {error_detail}"
                    )

        except httpx.TimeoutException:
            return TestWebhookCallbackResponse(
                success=False,
                message="Gateway request timed out after 30 seconds"
            )
        except httpx.RequestError as e:
            return TestWebhookCallbackResponse(
                success=False,
                message=f"Failed to connect to Gateway: {str(e)}"
            )

    except HTTPException:
        raise

    except Exception as e:
        logger.error(f"Failed to test webhook callback: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to test webhook callback: {e}"
        )
