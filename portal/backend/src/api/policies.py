"""
Policy Management API Endpoints

REST API for approval policy management.

Endpoints:
- GET /projects/{project_id}/policies: List policies for project
- POST /projects/{project_id}/policies: Create new policy
- GET /projects/{project_id}/policies/{policy_id}: Get policy details
- PUT /projects/{project_id}/policies/{policy_id}: Update policy
- DELETE /projects/{project_id}/policies/{policy_id}: Delete policy
- GET /projects/{project_id}/policies/{policy_id}/validate: Validate policy approvers

Authorization: Requires JWT auth + admin role for management operations
"""

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, status
from portal.backend.src.api.dependencies import get_current_user
from portal.backend.src.models.policy import EscalationConfig, UrgencyLevel
from portal.backend.src.repositories.approver_repository import ApproverRepository
from portal.backend.src.repositories.project_repository import ProjectRepository
from portal.backend.src.services.activity_service import activity_service
from portal.backend.src.services.policy_service import (
    DefaultPolicyError,
    EscalationValidationError,
    InvalidApproverError,
    PolicyApproverTypeError,
    PolicyExistsError,
    PolicyNotFoundError,
    get_policy_service,
)
from portal.backend.src.utils.exceptions import (
    BadRequestError,
    ConflictError,
    InsufficientPermissionsError,
    NotFoundError,
)
from pydantic import BaseModel, Field

# Repositories
_project_repo = ProjectRepository()
approver_repo = ApproverRepository()

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects/{project_id}/policies", tags=["Policies"])


# ============================================================================
# Dependencies
# ============================================================================


async def require_admin(
    current_user: Annotated[dict[str, Any], Depends(get_current_user)]
) -> dict[str, Any]:
    """
    Require admin role for policy management.

    Args:
        current_user: Current user from JWT token

    Returns:
        Current user dict

    Raises:
        HTTPException 403: If user is not admin
    """
    if current_user.get("role") != "admin":
        logger.warning(
            "Non-admin user attempted policy management operation",
            extra={"user_id": current_user.get("user_id"), "role": current_user.get("role")},
        )
        raise InsufficientPermissionsError(
            message="This operation requires admin role",
            required_role="admin",
        )
    return current_user


# ============================================================================
# Request/Response Models
# ============================================================================


class EscalationConfigInput(BaseModel):
    """
    Escalation configuration input.

    Note: Timing (reminder/escalation) is now percentage-based per urgency level,
    not custom minutes. This simplifies the model - just specify approvers.
    """

    approvers: list[str] = Field(
        default_factory=list, description="Escalation approver IDs"
    )

    model_config = {"populate_by_name": True}


class CreatePolicyRequest(BaseModel):
    """Request to create a new policy."""

    policy_id: str = Field(
        ...,
        alias="policyId",
        min_length=1,
        max_length=50,
        description="Unique policy ID (slug format, e.g., 'default', 'high-value')",
    )
    display_name: str = Field(
        ...,
        alias="displayName",
        min_length=1,
        max_length=100,
        description="Human-readable name",
    )
    description: str | None = Field(
        default=None, max_length=500, description="Optional description"
    )
    approvers: list[str] = Field(
        ...,
        min_length=1,
        description="Primary approver IDs (must be verified)",
    )
    escalation: EscalationConfigInput | None = Field(
        default=None, description="Escalation configuration"
    )
    urgency: str = Field(
        default="standard",
        description="Urgency level: critical, standard, extended",
    )
    reminder_enabled: bool = Field(
        default=True,
        alias="reminderEnabled",
        description="Whether to send reminder notifications before escalation",
    )
    is_default: bool = Field(
        default=False, alias="isDefault", description="Set as default policy"
    )

    model_config = {"populate_by_name": True}


class UpdatePolicyRequest(BaseModel):
    """Request to update a policy."""

    display_name: str | None = Field(
        default=None,
        alias="displayName",
        min_length=1,
        max_length=100,
        description="New display name",
    )
    description: str | None = Field(
        default=None, max_length=500, description="New description"
    )
    approvers: list[str] | None = Field(
        default=None,
        min_length=1,
        description="New approvers (requires validation)",
    )
    escalation: EscalationConfigInput | None = Field(
        default=None, description="New escalation configuration"
    )
    urgency: str | None = Field(
        default=None,
        description="New urgency level: critical, standard, extended",
    )
    reminder_enabled: bool | None = Field(
        default=None,
        alias="reminderEnabled",
        description="Whether to send reminder notifications",
    )
    is_default: bool | None = Field(
        default=None, alias="isDefault", description="Set as default policy"
    )

    model_config = {"populate_by_name": True}


class EscalationResponse(BaseModel):
    """Escalation configuration response."""

    approvers: list[str]

    model_config = {"populate_by_name": True}


class PolicyResponse(BaseModel):
    """Policy response model."""

    policy_id: str = Field(alias="policyId")
    project_id: str = Field(alias="projectId")
    company_id: str = Field(alias="companyId")
    display_name: str = Field(alias="displayName")
    description: str | None = None
    approvers: list[str]
    escalation: EscalationResponse | None = None
    urgency: str
    reminder_enabled: bool = Field(default=True, alias="reminderEnabled")
    is_default: bool = Field(alias="isDefault")
    has_system_approver: bool = Field(
        default=False,
        alias="hasSystemApprover",
        description="True if policy has at least one System (webhook) approver"
    )
    system_approver_webhook_id: str | None = Field(
        default=None,
        alias="systemApproverWebhookId",
        description="Webhook ID of the first System Approver (for payload preview)"
    )
    created_at: str = Field(alias="createdAt")
    created_by: str = Field(alias="createdBy")
    updated_at: str | None = Field(default=None, alias="updatedAt")

    model_config = {"populate_by_name": True}


class PolicyListResponse(BaseModel):
    """Response for listing policies."""

    policies: list[PolicyResponse]
    total: int

    model_config = {"populate_by_name": True}


class PolicyValidationResponse(BaseModel):
    """Response for policy validation."""

    policy_id: str = Field(alias="policyId")
    valid: bool
    invalid_approvers: list[dict[str, str]] = Field(alias="invalidApprovers")
    warnings: list[dict[str, str]]

    model_config = {"populate_by_name": True}


# ============================================================================
# Endpoints
# ============================================================================


@router.get("", response_model=PolicyListResponse)
async def list_policies(
    project_id: str,
    current_user: Annotated[dict[str, Any], Depends(get_current_user)],
) -> PolicyListResponse:
    """
    List all policies for a project.

    Returns policies sorted by: default first, then alphabetically.
    """
    company_id = current_user.get("company_id")
    if not company_id:
        raise BadRequestError("Company ID not found in token")

    service = get_policy_service()

    policies = service.list_policies(project_id)

    return PolicyListResponse(
        policies=[_policy_to_response(p) for p in policies],
        total=len(policies),
    )


@router.post("", response_model=PolicyResponse, status_code=status.HTTP_201_CREATED)
async def create_policy(
    project_id: str,
    request: CreatePolicyRequest,
    current_user: Annotated[dict[str, Any], Depends(require_admin)],
) -> PolicyResponse:
    """
    Create a new approval policy.

    All approvers must be verified before they can be assigned.
    """
    company_id = current_user.get("company_id")
    if not company_id:
        raise BadRequestError("Company ID not found in token")

    user_email = current_user.get("email", "unknown")
    service = get_policy_service()

    # Parse urgency
    try:
        urgency = UrgencyLevel(request.urgency)
    except ValueError:
        raise BadRequestError(
            f"Invalid urgency level: {request.urgency}. "
            f"Must be: critical, standard, extended"
        )

    # Convert escalation
    escalation = None
    if request.escalation:
        escalation = EscalationConfig(approvers=request.escalation.approvers)

    try:
        policy = service.create_policy(
            company_id=company_id,
            project_id=project_id,
            policy_id=request.policy_id,
            display_name=request.display_name,
            description=request.description,
            approvers=request.approvers,
            escalation=escalation,
            urgency=urgency,
            reminder_enabled=request.reminder_enabled,
            is_default=request.is_default,
            created_by=user_email,
        )

        logger.info(
            f"Created policy {policy.policy_id}",
            extra={
                "company_id": company_id,
                "project_id": project_id,
                "policy_id": policy.policy_id,
                "created_by": user_email,
            },
        )

        # Get project details for audit log
        project_env = None
        project_name = None
        try:
            project = _project_repo.find_by_project_id(company_id, project_id)
            if project:
                project_env = project.environment_id
                project_name = project.project_name
        except Exception as e:
            logger.warning(f"Failed to get project details for audit: {e}")

        # Audit log
        activity_service.log_policy_created(
            company_id=company_id,
            user_id=current_user.get("sub", "unknown"),
            user_email=user_email,
            project_id=project_id,
            policy_id=policy.policy_id,
            display_name=policy.display_name,
            approvers=policy.approvers,
            is_default=policy.is_default,
            environment=project_env,
            project_name=project_name,
        )

        return _policy_to_response(policy)

    except PolicyExistsError as e:
        raise ConflictError(str(e))
    except InvalidApproverError as e:
        raise BadRequestError(str(e))
    except PolicyApproverTypeError as e:
        # Approver type validation
        raise BadRequestError(str(e))
    except EscalationValidationError as e:
        # Escalation validation
        raise BadRequestError(str(e))
    except ValueError as e:
        raise BadRequestError(str(e))


@router.get("/{policy_id}", response_model=PolicyResponse)
async def get_policy(
    project_id: str,
    policy_id: str,
    current_user: Annotated[dict[str, Any], Depends(get_current_user)],
) -> PolicyResponse:
    """Get policy details by ID."""
    service = get_policy_service()

    try:
        policy = service.get_policy(project_id, policy_id)
        return _policy_to_response(policy)

    except PolicyNotFoundError:
        raise NotFoundError(f"Policy '{policy_id}' not found in project")


@router.put("/{policy_id}", response_model=PolicyResponse)
async def update_policy(
    project_id: str,
    policy_id: str,
    request: UpdatePolicyRequest,
    current_user: Annotated[dict[str, Any], Depends(require_admin)],
) -> PolicyResponse:
    """
    Update an existing policy.

    If approvers are changed, they are re-validated.
    """
    company_id = current_user.get("company_id")
    if not company_id:
        raise BadRequestError("Company ID not found in token")

    service = get_policy_service()

    # Parse urgency if provided
    urgency = None
    if request.urgency:
        try:
            urgency = UrgencyLevel(request.urgency)
        except ValueError:
            raise BadRequestError(
                f"Invalid urgency level: {request.urgency}. "
                f"Must be: critical, standard, extended"
            )

    # Convert escalation if provided
    escalation = None
    if request.escalation:
        escalation = EscalationConfig(approvers=request.escalation.approvers)

    try:
        # Get old policy BEFORE update for audit diff
        old_policy = None
        old_approvers: list[str] = []
        try:
            old_policy = service.get_policy(project_id, policy_id)
            old_approvers = old_policy.approvers or []
        except PolicyNotFoundError:
            pass  # Will be raised again below

        policy = service.update_policy(
            company_id=company_id,
            project_id=project_id,
            policy_id=policy_id,
            display_name=request.display_name,
            description=request.description,
            approvers=request.approvers,
            escalation=escalation,
            urgency=urgency,
            reminder_enabled=request.reminder_enabled,
            is_default=request.is_default,
        )

        user_email = current_user.get("email", "unknown")
        logger.info(
            f"Updated policy {policy_id}",
            extra={
                "company_id": company_id,
                "project_id": project_id,
                "policy_id": policy_id,
                "updated_by": user_email,
            },
        )

        # Get project details for audit log
        project_env = None
        project_name = None
        try:
            project = _project_repo.find_by_project_id(company_id, project_id)
            if project:
                project_env = project.environment_id
                project_name = project.project_name
        except Exception as e:
            logger.warning(f"Failed to get project details for audit: {e}")

        # Build detailed changes for audit log
        changes: dict[str, Any] = {}

        if request.display_name is not None:
            changes["display_name"] = request.display_name
        if request.description is not None:
            changes["description"] = request.description
        if request.urgency is not None:
            changes["urgency"] = request.urgency
        if request.is_default is not None:
            changes["is_default"] = request.is_default
        if request.reminder_enabled is not None:
            changes["reminder_enabled"] = request.reminder_enabled
        # Helper to get approver names for readability
        def get_approver_name(approver_id: str) -> str:
            try:
                approver = approver_repo.get_by_id(company_id, approver_id)
                if approver:
                    return f"{approver.display_name} ({approver_id})"
            except Exception:
                pass
            return approver_id

        # Calculate detailed escalation changes
        if request.escalation is not None:
            old_escalation = old_policy.escalation if old_policy else None
            old_esc_approvers = old_escalation.approvers if old_escalation else []
            new_esc_approvers = request.escalation.approvers

            # Show approver changes in escalation tier
            added_esc = [a for a in new_esc_approvers if a not in old_esc_approvers]
            removed_esc = [a for a in old_esc_approvers if a not in new_esc_approvers]

            if added_esc or removed_esc or not old_escalation:
                escalation_details: dict[str, Any] = {
                    "added": [get_approver_name(a) for a in added_esc],
                    "removed": [get_approver_name(a) for a in removed_esc],
                }
                if not old_escalation:
                    # New escalation config - show all approvers as added
                    escalation_details["added"] = [
                        get_approver_name(a) for a in new_esc_approvers
                    ]
                changes["escalation_approvers"] = escalation_details

        # Calculate detailed approver changes
        if request.approvers is not None:
            new_approvers = request.approvers
            added_ids = [a for a in new_approvers if a not in old_approvers]
            removed_ids = [a for a in old_approvers if a not in new_approvers]

            if added_ids or removed_ids:
                changes["approvers"] = {
                    "added": [get_approver_name(a) for a in added_ids],
                    "removed": [get_approver_name(a) for a in removed_ids],
                }
            else:
                # Approvers list was provided but unchanged
                changes["approvers"] = {"changed": False}

        # Audit log
        activity_service.log_policy_updated(
            company_id=company_id,
            user_id=current_user.get("sub", "unknown"),
            user_email=user_email,
            project_id=project_id,
            policy_id=policy_id,
            display_name=policy.display_name,
            changes=changes,
            environment=project_env,
            project_name=project_name,
        )

        return _policy_to_response(policy)

    except PolicyNotFoundError:
        raise NotFoundError(f"Policy '{policy_id}' not found in project")
    except InvalidApproverError as e:
        raise BadRequestError(str(e))
    except PolicyApproverTypeError as e:
        # Approver type validation
        raise BadRequestError(str(e))
    except EscalationValidationError as e:
        # Escalation validation
        raise BadRequestError(str(e))
    except ValueError as e:
        raise BadRequestError(str(e))


@router.delete("/{policy_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_policy(
    project_id: str,
    policy_id: str,
    current_user: Annotated[dict[str, Any], Depends(require_admin)],
) -> None:
    """
    Delete a policy (soft delete for audit trail).

    Cannot delete the only policy or the default policy without setting another.
    """
    company_id = current_user.get("company_id")
    if not company_id:
        raise BadRequestError("Company ID not found in token")

    user_email = current_user.get("email", "unknown")
    service = get_policy_service()

    try:
        # Get policy details before deleting for audit log
        policy = service.get_policy(project_id, policy_id)
        display_name = policy.display_name

        # Soft delete with audit trail
        service.delete_policy(project_id, policy_id, removed_by=user_email)

        logger.info(
            f"Soft-deleted policy {policy_id}",
            extra={
                "project_id": project_id,
                "policy_id": policy_id,
                "deleted_by": user_email,
            },
        )

        # Get project details for audit log
        project_env = None
        project_name = None
        try:
            project = _project_repo.find_by_project_id(company_id, project_id)
            if project:
                project_env = project.environment_id
                project_name = project.project_name
        except Exception as e:
            logger.warning(f"Failed to get project details for audit: {e}")

        # Audit log
        activity_service.log_policy_deleted(
            company_id=company_id,
            user_id=current_user.get("sub", "unknown"),
            user_email=user_email,
            project_id=project_id,
            policy_id=policy_id,
            display_name=display_name,
            environment=project_env,
            project_name=project_name,
        )

    except PolicyNotFoundError:
        raise NotFoundError(f"Policy '{policy_id}' not found in project")
    except DefaultPolicyError as e:
        raise ConflictError(str(e))


@router.get("/{policy_id}/validate", response_model=PolicyValidationResponse)
async def validate_policy(
    project_id: str,
    policy_id: str,
    current_user: Annotated[dict[str, Any], Depends(get_current_user)],
) -> PolicyValidationResponse:
    """
    Validate that all approvers in a policy are still valid.

    Returns validation status and any issues found.
    """
    company_id = current_user.get("company_id")
    if not company_id:
        raise BadRequestError("Company ID not found in token")

    service = get_policy_service()

    try:
        result = service.validate_policy_approvers(company_id, project_id, policy_id)

        return PolicyValidationResponse(
            policy_id=result["policy_id"],
            valid=result["valid"],
            invalid_approvers=result["invalid_approvers"],
            warnings=result["warnings"],
        )

    except PolicyNotFoundError:
        raise NotFoundError(f"Policy '{policy_id}' not found in project")


# ============================================================================
# Helpers
# ============================================================================


def _policy_to_response(policy) -> PolicyResponse:
    """Convert Policy model to API response."""
    escalation = None
    if policy.escalation:
        escalation = EscalationResponse(approvers=policy.escalation.approvers)

    # Check if any approver is a System (webhook) type and get webhook_id
    has_system_approver = False
    system_approver_webhook_id = None

    for approver_id in policy.approvers:
        try:
            approver = approver_repo.get_by_id(policy.company_id, approver_id)
            if approver and approver.approver_type.value == "system":
                has_system_approver = True
                system_approver_webhook_id = approver.webhook_id
                break
        except Exception:
            pass  # If we can't check, assume no system approver

    return PolicyResponse(
        policy_id=policy.policy_id,
        project_id=policy.project_id,
        company_id=policy.company_id,
        display_name=policy.display_name,
        description=policy.description,
        approvers=policy.approvers,
        escalation=escalation,
        urgency=policy.urgency.value,
        reminder_enabled=policy.reminder_enabled,
        is_default=policy.is_default,
        has_system_approver=has_system_approver,
        system_approver_webhook_id=system_approver_webhook_id,
        created_at=policy.created_at,
        created_by=policy.created_by,
        updated_at=policy.updated_at,
    )
