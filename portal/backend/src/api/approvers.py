"""
Approver Management API Endpoints

REST API for Approver Directory management.

Endpoints:
- GET /approvers: List all approvers for company
- POST /approvers: Create new approver
- GET /approvers/{id}: Get approver details
- PUT /approvers/{id}: Update approver
- DELETE /approvers/{id}: Remove approver (soft delete)
- POST /approvers/{id}/verify: Send verification
- POST /approvers/{id}/resend-verification: Resend verification
- GET /approvers/verify: Email verification callback

Authorization: Requires JWT auth + admin role for management operations
"""

import logging
import os
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import HTMLResponse
from portal.backend.src.api.dependencies import get_current_user
from portal.backend.src.api.middleware.environment_access import (
    validate_environment_id_for_create,
)
from portal.backend.src.models.approver import ApproverStatus, ApproverType, ChannelStatus, ChannelType
from portal.backend.src.repositories.company_repo import CompanyRepository
from portal.backend.src.repositories.webhook_repository import WebhookRepository
from portal.backend.src.services.activity_service import activity_service
from portal.backend.src.services.approver_service import (
    ApproverExistsError,
    ApproverInUseError,
    ApproverNotFoundError,
    ApproverService,
    InvalidStatusTransitionError,
    get_approver_service,
)
from portal.backend.src.services.approver_verification_service import (
    VerificationTokenError,
    get_approver_verification_service,
)
from portal.backend.src.utils.exceptions import (
    BadRequestError,
    ConflictError,
    InsufficientPermissionsError,
    NotFoundError,
)
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/approvers", tags=["Approvers"])


# ============================================================================
# Dependencies
# ============================================================================


async def require_admin(
    current_user: Annotated[dict[str, Any], Depends(get_current_user)]
) -> dict[str, Any]:
    """
    Require admin role for approver management.

    Args:
        current_user: Current user from JWT token

    Returns:
        Current user dict

    Raises:
        HTTPException 403: If user is not admin
    """
    if current_user.get("role") != "admin":
        logger.warning(
            "Non-admin user attempted approver management operation",
            extra={"user_id": current_user.get("user_id"), "role": current_user.get("role")},
        )
        raise InsufficientPermissionsError(
            message="This operation requires admin role",
            required_role="admin",
        )
    return current_user


def validate_approver_write_access(
    current_user: dict[str, Any],
    environment_id: str | None,
    action: str = "modify",
) -> None:
    """
    Validate user can create/modify/delete an approver based on its environment.

    Rules:
    - Admins can do anything
    - Non-admins can only modify staging approvers
    - Non-admins cannot create/modify/delete production or global approvers

    Args:
        current_user: Current user dict from JWT
        environment_id: Approver's environment_id (None = global)
        action: Action being performed (for error message)

    Raises:
        InsufficientPermissionsError: If user lacks permission
    """
    user_role = current_user.get("role", "")

    # Admins can do anything
    if user_role == "admin":
        return

    # Non-admins can only modify staging approvers
    if environment_id != "staging":
        env_display = environment_id if environment_id else "global"
        raise InsufficientPermissionsError(
            message=f"Only admins can {action} {env_display} approvers. "
            "Non-admin users can only manage staging approvers.",
            required_role="admin",
        )


# ============================================================================
# Request/Response Models
# ============================================================================


class ChannelInput(BaseModel):
    """Channel configuration input."""

    type: str = Field(..., description="Channel type: email, slack_user, slack_channel")

    # Email channel fields
    email: str | None = Field(default=None, description="Email address (for email type)")

    # Slack user channel fields
    slack_user_id: str | None = Field(
        default=None, alias="slackUserId", description="Slack user ID (for slack_user type)"
    )

    # Slack channel fields
    slack_channel_id: str | None = Field(
        default=None, alias="slackChannelId", description="Slack channel ID (for slack_channel type)"
    )

    # Common Slack fields
    slack_workspace_id: str | None = Field(
        default=None, alias="slackWorkspaceId", description="Slack workspace ID"
    )

    # Primary channel designation for ordered delivery with fallback
    is_primary: bool = Field(
        default=False, alias="isPrimary", description="Whether this is the primary notification channel"
    )

    model_config = {"populate_by_name": True}


class CreateApproverRequest(BaseModel):
    """Request to create a new approver."""

    approver_id: str = Field(
        ...,
        alias="approverId",
        min_length=1,
        max_length=50,
        description="Unique approver ID (slug format, e.g., 'john-cfo')",
    )
    display_name: str = Field(
        ...,
        alias="displayName",
        min_length=1,
        max_length=100,
        description="Human-readable name (e.g., 'John Smith (CFO)')",
    )
    # Approver type - person (default) or system
    approver_type: str = Field(
        default="person",
        alias="approverType",
        description="Approver type: 'person' (email/Slack) or 'system' (webhook)",
    )
    # Webhook ID for system approvers
    webhook_id: str | None = Field(
        default=None,
        alias="webhookId",
        description="Webhook ID for system approvers (required if approverType='system')",
    )
    # Note: channels required for person approvers, must be empty for system
    channels: list[ChannelInput] = Field(
        default_factory=list, description="Notification channels (required for person approvers)"
    )
    # Environment-scoped resources
    environment_id: str | None = Field(
        default=None,
        alias="environmentId",
        description="Environment scope: null (all environments), 'staging', or 'production'. "
        "For person approvers only; system approvers inherit from webhook.",
    )
    # Auto-verify flag for promotion wizard
    auto_verify: bool | None = Field(
        default=None,
        alias="autoVerify",
        description="If true, approver will be created with VERIFIED status (for promotion wizard)",
    )

    model_config = {"populate_by_name": True}


class UpdateApproverRequest(BaseModel):
    """Request to update an approver."""

    display_name: str | None = Field(
        default=None,
        alias="displayName",
        min_length=1,
        max_length=100,
        description="New display name",
    )
    # webhook_id can be updated for system approvers
    webhook_id: str | None = Field(
        default=None,
        alias="webhookId",
        description="New webhook ID (for system approvers only)",
    )
    channels: list[ChannelInput] | None = Field(
        default=None,
        min_length=1,
        description="New channels (triggers re-verification if changed, for person approvers only)",
    )
    # Environment-scoped resources
    environment_id: str | None = Field(
        default=None,
        alias="environmentId",
        description="New environment scope (for person approvers only)",
    )

    model_config = {"populate_by_name": True}


class RemoveApproverRequest(BaseModel):
    """Request to remove an approver."""

    reason: str | None = Field(
        default=None, max_length=500, description="Reason for removal"
    )
    force: bool = Field(
        default=False, description="Force removal even if approver is in use"
    )

    model_config = {"populate_by_name": True}


class ChannelResponse(BaseModel):
    """Channel response model."""

    type: str
    email: str | None = None
    slack_user_id: str | None = Field(default=None, alias="slackUserId")
    slack_channel_id: str | None = Field(default=None, alias="slackChannelId")
    slack_workspace_id: str | None = Field(default=None, alias="slackWorkspaceId")
    status: str
    verified_at: str | None = Field(default=None, alias="verifiedAt")

    model_config = {"populate_by_name": True}


class ApproverResponse(BaseModel):
    """Approver response model."""

    approver_id: str = Field(alias="approverId")
    company_id: str = Field(alias="companyId")
    display_name: str = Field(alias="displayName")
    # Approver type
    approver_type: str = Field(default="person", alias="approverType")
    # Webhook ID for system approvers
    webhook_id: str | None = Field(default=None, alias="webhookId")
    # Webhook name for display (UX improvement)
    webhook_name: str | None = Field(default=None, alias="webhookName")
    status: str
    channels: list[dict[str, Any]]
    created_at: str = Field(alias="createdAt")
    created_by: str = Field(alias="createdBy")
    updated_at: str | None = Field(default=None, alias="updatedAt")
    verification_sent_at: str | None = Field(default=None, alias="verificationSentAt")
    verification_expires_at: str | None = Field(default=None, alias="verificationExpiresAt")
    verified_at: str | None = Field(default=None, alias="verifiedAt")
    removed_at: str | None = Field(default=None, alias="removedAt")
    removed_by: str | None = Field(default=None, alias="removedBy")
    removal_reason: str | None = Field(default=None, alias="removalReason")
    # Environment-scoped resources
    environment_id: str | None = Field(default=None, alias="environmentId")
    linked_approver_id: str | None = Field(default=None, alias="linkedApproverId")

    model_config = {"populate_by_name": True}


class ApproverListResponse(BaseModel):
    """Response for listing approvers."""

    approvers: list[ApproverResponse]
    total: int

    model_config = {"populate_by_name": True}


class VerificationSendResponse(BaseModel):
    """Response for sending verification."""

    approver_id: str = Field(alias="approverId")
    status: str
    verification_expires_at: str | None = Field(alias="verificationExpiresAt")
    channels_sent: list[dict[str, Any]] = Field(alias="channelsSent")
    channels_failed: list[dict[str, Any]] = Field(alias="channelsFailed")

    model_config = {"populate_by_name": True}


class RemovalImpactResponse(BaseModel):
    """Response for checking removal impact."""

    approver_id: str = Field(alias="approverId")
    affected_policies: list[str] = Field(alias="affectedPolicies")
    pending_requests_count: int = Field(alias="pendingRequestsCount")
    can_remove: bool = Field(alias="canRemove")

    model_config = {"populate_by_name": True}


class VerificationCallbackResponse(BaseModel):
    """Response for email verification callback."""

    success: bool
    approver_id: str = Field(alias="approverId")
    display_name: str = Field(alias="displayName")
    status: str
    all_channels_verified: bool = Field(alias="allChannelsVerified")

    model_config = {"populate_by_name": True}


# ============================================================================
# Endpoints
# ============================================================================


@router.get("", response_model=ApproverListResponse)
async def list_approvers(
    current_user: Annotated[dict[str, Any], Depends(get_current_user)],
    status_filter: str | None = Query(
        default=None,
        alias="status",
        description="Filter by status (draft, pending_verify, verified, expired, declined, removed)",
    ),
    include_removed: bool = Query(default=False, alias="includeRemoved"),
) -> ApproverListResponse:
    """
    List all approvers for the current company.

    Returns approvers sorted by status (verified first) then by display_name.
    By default, removed approvers are not included.
    """
    company_id = current_user.get("company_id")
    if not company_id:
        raise BadRequestError("Company ID not found in token")

    service = get_approver_service()

    # Parse status filter
    status_enum = None
    if status_filter:
        try:
            status_enum = ApproverStatus(status_filter)
        except ValueError:
            raise BadRequestError(f"Invalid status filter: {status_filter}")

    approvers = service.list_approvers(
        company_id=company_id,
        status=status_enum,
        include_removed=include_removed,
    )

    # Sort: verified first, then by display_name
    approvers.sort(
        key=lambda a: (
            0 if a.status == ApproverStatus.VERIFIED else 1,
            a.display_name.lower(),
        )
    )

    return ApproverListResponse(
        approvers=[_approver_to_response(a) for a in approvers],
        total=len(approvers),
    )


@router.post("", response_model=ApproverResponse, status_code=status.HTTP_201_CREATED)
async def create_approver(
    request: CreateApproverRequest,
    current_user: Annotated[dict[str, Any], Depends(get_current_user)],
) -> ApproverResponse:
    """
    Create a new approver in draft status.

    The approver must be verified before they can be assigned to policies.
    """
    company_id = current_user.get("company_id")
    if not company_id:
        raise BadRequestError("Company ID not found in token")

    user_email = current_user.get("email", "unknown")

    service = get_approver_service()

    # Convert channels to dict format
    channels = [_channel_input_to_dict(c) for c in request.channels]

    # Parse approver type
    try:
        approver_type = ApproverType(request.approver_type)
    except ValueError:
        raise BadRequestError(
            f"Invalid approver type: '{request.approver_type}'. Must be 'person' or 'system'."
        )

    # Validate environment access for creating resources
    # Person approvers can have their own environment_id
    # System approvers inherit from their webhook
    environment_id: str | None = None

    if approver_type == ApproverType.PERSON:
        # Person approvers use the requested environment_id
        environment_id = request.environment_id
        if environment_id is not None:
            try:
                validate_environment_id_for_create(current_user, environment_id)
            except Exception as e:
                raise BadRequestError(str(e))
    else:
        # System approvers inherit environment from their webhook
        if request.webhook_id:
            webhook_repo = WebhookRepository()
            webhook = webhook_repo.get_by_webhook_id(company_id, request.webhook_id)
            if webhook:
                environment_id = webhook.environment_id
                logger.info(f"System approver inheriting environment '{environment_id}' from webhook {request.webhook_id}")

    # Environment access control: Non-admins can only create staging approvers
    validate_approver_write_access(current_user, environment_id, "create")

    # DEBUG: Log what we're receiving
    logger.info(
        f"[DEBUG] Creating approver - type: {approver_type.value}, "
        f"request.environment_id: {request.environment_id}, "
        f"webhook_id: {request.webhook_id}, "
        f"final environment_id: {environment_id}"
    )

    try:
        approver = service.create_approver(
            company_id=company_id,
            approver_id=request.approver_id,
            display_name=request.display_name,
            channels=channels,
            created_by=user_email,
            approver_type=approver_type,
            webhook_id=request.webhook_id,
            environment_id=environment_id,
            auto_verify=request.auto_verify or False,
        )

        # Log creation with auto-verify status
        logger.info(
            f"Created approver {approver.approver_id} (auto_verify={request.auto_verify})",
            extra={
                "company_id": company_id,
                "approver_id": approver.approver_id,
                "created_by": user_email,
                "auto_verified": request.auto_verify or False,
            },
        )

        # Audit log
        activity_service.log_approver_created(
            company_id=company_id,
            user_id=current_user.get("sub", "unknown"),
            user_email=user_email,
            approver_id=approver.approver_id,
            display_name=approver.display_name,
            channels=approver.channels,
            auto_verified=request.auto_verify or False,
            environment_id=approver.environment_id,
        )

        return _approver_to_response(approver)

    except ApproverExistsError as e:
        raise ConflictError(str(e))
    except ValueError as e:
        raise BadRequestError(str(e))


# Lassare CDN for logo (same as email_service.py)
_CDN_BASE = os.getenv("CDN_BASE_URL", "https://assets-dev.lassare.com")
_LASSARE_LOGO_URL = f"{_CDN_BASE}/logos/lassare-wordmark-white-nopadding-1200w.png"


def _verification_html_page(success: bool, title: str, message: str, detail: str = "") -> str:
    """Generate HTML page for verification result."""
    icon = "✓" if success else "✗"
    color = "#52c41a" if success else "#ff4d4f"
    bg_color = "#f6ffed" if success else "#fff2f0"
    border_color = "#b7eb8f" if success else "#ffccc7"

    return f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>{title} - Lassare</title>
        <style>
            body {{
                font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
                background: #f5f5f5;
                margin: 0;
                padding: 40px 20px;
                min-height: 100vh;
                display: flex;
                align-items: center;
                justify-content: center;
            }}
            .container {{
                max-width: 500px;
                background: white;
                border-radius: 8px;
                box-shadow: 0 2px 8px rgba(0,0,0,0.1);
                overflow: hidden;
            }}
            .header {{
                background: linear-gradient(90deg, #222222 0%, #111111 100%);
                color: white;
                padding: 30px;
                text-align: center;
            }}
            .header .logo {{
                max-width: 180px;
                height: auto;
                display: block;
                margin: 0 auto;
            }}
            .header .logo-text {{
                font-size: 28px;
                font-weight: bold;
                color: white;
                text-decoration: none;
            }}
            .content {{
                padding: 40px 30px;
                text-align: center;
            }}
            .icon {{
                font-size: 64px;
                color: {color};
                margin-bottom: 20px;
            }}
            .message {{
                font-size: 20px;
                color: #262626;
                margin-bottom: 16px;
            }}
            .detail {{
                color: #8c8c8c;
                font-size: 14px;
            }}
            .status-box {{
                background: {bg_color};
                border: 1px solid {border_color};
                border-radius: 6px;
                padding: 16px;
                margin-top: 24px;
            }}
            .footer {{
                padding: 20px 30px;
                text-align: center;
                background: #fafafa;
                border-top: 1px solid #e8e8e8;
                color: #8c8c8c;
                font-size: 12px;
            }}
            .footer a {{
                color: #1890ff;
                text-decoration: none;
            }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <img src="{_LASSARE_LOGO_URL}" alt="Lassare" class="logo" onerror="this.style.display='none'; this.nextElementSibling.style.display='block';" />
                <span class="logo-text" style="display: none;">Lassare</span>
            </div>
            <div class="content">
                <div class="icon">{icon}</div>
                <div class="message">{message}</div>
                <div class="detail">{detail}</div>
                <div class="status-box">
                    <strong>{title}</strong>
                </div>
            </div>
            <div class="footer">
                <p>Lassare - Human Approval for AI Agents</p>
                <p><a href="https://lassare.com">lassare.com</a></p>
            </div>
        </div>
    </body>
    </html>
    """


@router.get("/verify", response_class=HTMLResponse)
async def verify_email_callback(
    token: str = Query(..., description="Verification token from email"),
) -> HTMLResponse:
    """
    Handle email verification callback.

    This endpoint is called when user clicks the verification link in email.
    No authentication required (token contains authorization).
    Returns HTML page for browser display.
    """
    service = get_approver_verification_service()

    try:
        result = service.verify_email_token(token)

        # Audit log for email verification
        activity_service.log_approver_verified(
            company_id=result["company_id"],
            approver_id=result["approver_id"],
            display_name=result["display_name"],
            channel_type="email",
            environment_id=result.get("environment_id"),
        )

        html = _verification_html_page(
            success=True,
            title="Email Verified",
            message=f"Thank you, {result['display_name']}!",
            detail="Your email has been verified. You can now receive approval requests." if result["all_channels_verified"]
                   else "Your email has been verified. Please verify any remaining channels.",
        )
        return HTMLResponse(content=html, status_code=200)

    except VerificationTokenError as e:
        html = _verification_html_page(
            success=False,
            title="Verification Failed",
            message="Invalid or Expired Link",
            detail=str(e),
        )
        return HTMLResponse(content=html, status_code=400)
    except ApproverNotFoundError:
        html = _verification_html_page(
            success=False,
            title="Verification Failed",
            message="Approver Not Found",
            detail="This approver may have been removed from the system.",
        )
        return HTMLResponse(content=html, status_code=404)
    except InvalidStatusTransitionError as e:
        html = _verification_html_page(
            success=False,
            title="Verification Failed",
            message="Already Verified",
            detail=str(e),
        )
        return HTMLResponse(content=html, status_code=400)


@router.get("/{approver_id}", response_model=ApproverResponse)
async def get_approver(
    approver_id: str,
    current_user: Annotated[dict[str, Any], Depends(get_current_user)],
) -> ApproverResponse:
    """Get approver details by ID."""
    company_id = current_user.get("company_id")
    if not company_id:
        raise BadRequestError("Company ID not found in token")

    service = get_approver_service()

    try:
        approver = service.get_approver(company_id, approver_id)
        return _approver_to_response(approver)

    except ApproverNotFoundError:
        raise NotFoundError(f"Approver '{approver_id}' not found")


@router.put("/{approver_id}", response_model=ApproverResponse)
async def update_approver(
    approver_id: str,
    request: UpdateApproverRequest,
    current_user: Annotated[dict[str, Any], Depends(get_current_user)],
) -> ApproverResponse:
    """
    Update an approver.

    Only draft and verified approvers can be edited.
    Changing channels on a verified approver resets them to draft status.
    """
    company_id = current_user.get("company_id")
    if not company_id:
        raise BadRequestError("Company ID not found in token")

    service = get_approver_service()

    # Get original approver before update to compute diff
    try:
        original_approver = service.get_approver(company_id, approver_id)
    except ApproverNotFoundError:
        raise NotFoundError(f"Approver '{approver_id}' not found")

    # Environment access control: Non-admins can only update staging approvers
    validate_approver_write_access(current_user, original_approver.environment_id, "update")

    # Also check new environment if changing
    if request.environment_id is not None and request.environment_id != original_approver.environment_id:
        validate_approver_write_access(current_user, request.environment_id, "move approver to")

    # Convert channels if provided
    channels = None
    if request.channels is not None:
        channels = [_channel_input_to_dict(c) for c in request.channels]

    try:
        approver = service.update_approver(
            company_id=company_id,
            approver_id=approver_id,
            display_name=request.display_name,
            channels=channels,
            webhook_id=request.webhook_id,
        )

        user_email = current_user.get("email", "unknown")
        logger.info(
            f"Updated approver {approver_id}",
            extra={
                "company_id": company_id,
                "approver_id": approver_id,
                "updated_by": user_email,
            },
        )

        # Compute detailed changes for audit log
        changes = _compute_approver_changes(original_approver, approver, request)

        # Audit log
        activity_service.log_approver_updated(
            company_id=company_id,
            user_id=current_user.get("sub", "unknown"),
            user_email=user_email,
            approver_id=approver_id,
            display_name=approver.display_name,
            changes=changes,
            environment_id=approver.environment_id,
        )

        return _approver_to_response(approver)

    except ApproverNotFoundError:
        raise NotFoundError(f"Approver '{approver_id}' not found")
    except InvalidStatusTransitionError as e:
        raise BadRequestError(str(e))
    except ValueError as e:
        raise BadRequestError(str(e))


@router.delete("/{approver_id}", response_model=ApproverResponse)
async def remove_approver(
    approver_id: str,
    current_user: Annotated[dict[str, Any], Depends(get_current_user)],
    request: RemoveApproverRequest | None = None,
) -> ApproverResponse:
    """
    Remove an approver (soft delete).

    By default, fails if approver is assigned to policies or has pending requests.
    Use force=true to override.
    """
    company_id = current_user.get("company_id")
    if not company_id:
        raise BadRequestError("Company ID not found in token")

    user_email = current_user.get("email", "unknown")
    service = get_approver_service()

    # Get approver to check environment access
    try:
        approver_to_remove = service.get_approver(company_id, approver_id)
    except ApproverNotFoundError:
        raise NotFoundError(f"Approver '{approver_id}' not found")

    # Environment access control: Non-admins can only remove staging approvers
    validate_approver_write_access(current_user, approver_to_remove.environment_id, "remove")

    reason = request.reason if request else None
    force = request.force if request else False

    try:
        # Get impact before removal (for email notification)
        impact = service.check_removal_impact(company_id, approver_id)
        pending_requests_count = impact.get("pending_requests_count", 0)

        approver = service.remove_approver(
            company_id=company_id,
            approver_id=approver_id,
            removed_by=user_email,
            removal_reason=reason,
            force=force,
        )

        logger.info(
            f"Removed approver {approver_id}",
            extra={
                "company_id": company_id,
                "approver_id": approver_id,
                "removed_by": user_email,
                "reason": reason,
                "force": force,
            },
        )

        # Audit log
        activity_service.log_approver_removed(
            company_id=company_id,
            user_id=current_user.get("sub", "unknown"),
            user_email=user_email,
            approver_id=approver_id,
            display_name=approver.display_name,
            reason=reason,
            environment_id=approver.environment_id,
        )

        # Note: Removal notification removed. With company-level email verification,
        # the email remains trusted and can be re-added without re-verification.
        # Future: May add policy-linked notifications instead.

        return _approver_to_response(approver)

    except ApproverNotFoundError:
        raise NotFoundError(f"Approver '{approver_id}' not found")
    except ApproverInUseError as e:
        raise ConflictError(
            f"Cannot remove approver: {str(e)}. "
            f"Affected policies: {e.policies}, Pending requests: {e.pending_requests}. "
            "Use force=true to override."
        )
    except InvalidStatusTransitionError as e:
        raise BadRequestError(str(e))


@router.get("/{approver_id}/removal-impact", response_model=RemovalImpactResponse)
async def check_removal_impact(
    approver_id: str,
    current_user: Annotated[dict[str, Any], Depends(require_admin)],
) -> RemovalImpactResponse:
    """
    Check the impact of removing an approver.

    Returns affected policies and pending requests.
    """
    company_id = current_user.get("company_id")
    if not company_id:
        raise BadRequestError("Company ID not found in token")

    service = get_approver_service()

    try:
        impact = service.check_removal_impact(company_id, approver_id)

        return RemovalImpactResponse(
            approver_id=impact["approver_id"],
            affected_policies=impact["affected_policies"],
            pending_requests_count=impact["pending_requests_count"],
            can_remove=impact["can_remove"],
        )

    except ApproverNotFoundError:
        raise NotFoundError(f"Approver '{approver_id}' not found")


@router.post("/{approver_id}/verify", response_model=VerificationSendResponse)
async def send_verification(
    approver_id: str,
    current_user: Annotated[dict[str, Any], Depends(require_admin)],
) -> VerificationSendResponse:
    """
    Send verification to all channels for an approver.

    Approver must be in draft or expired status.
    """
    company_id = current_user.get("company_id")
    if not company_id:
        raise BadRequestError("Company ID not found in token")

    verification_service = get_approver_verification_service()
    company_repo = CompanyRepository()

    # Get company name for email template
    company = company_repo.get(company_id)
    company_name = company.company_name if company else "Your Company"

    try:
        result = verification_service.send_verification(
            company_id=company_id,
            approver_id=approver_id,
            company_name=company_name,
        )

        # Get updated approver
        approver_service = get_approver_service()
        approver = approver_service.get_approver(company_id, approver_id)

        user_email = current_user.get("email", "unknown")

        # Audit log
        activity_service.log_approver_verification_sent(
            company_id=company_id,
            user_id=current_user.get("sub", "unknown"),
            user_email=user_email,
            approver_id=approver_id,
            display_name=approver.display_name,
            channels_count=len(result["channels_sent"]),
            environment_id=approver.environment_id,
        )

        return VerificationSendResponse(
            approver_id=approver_id,
            status=approver.status.value,
            verification_expires_at=approver.verification_expires_at,
            channels_sent=result["channels_sent"],
            channels_failed=result["channels_failed"],
        )

    except ApproverNotFoundError:
        raise NotFoundError(f"Approver '{approver_id}' not found")
    except InvalidStatusTransitionError as e:
        raise BadRequestError(str(e))


@router.post("/{approver_id}/resend-verification", response_model=VerificationSendResponse)
async def resend_verification(
    approver_id: str,
    current_user: Annotated[dict[str, Any], Depends(require_admin)],
) -> VerificationSendResponse:
    """
    Resend verification for an expired approver.

    Same as /verify endpoint but explicitly for resending.
    """
    return await send_verification(approver_id, current_user)


class VerifyWebhookRequest(BaseModel):
    """Request body for verifying a system approver via webhook test."""

    success: bool = Field(..., description="Whether the webhook test succeeded")
    response_code: int | None = Field(
        default=None, alias="responseCode", description="HTTP response code from webhook"
    )
    error: str | None = Field(default=None, description="Error message if failed")

    model_config = {"populate_by_name": True}


class VerifyWebhookResponse(BaseModel):
    """Response for system approver webhook verification."""

    success: bool
    approver_id: str = Field(..., alias="approverId")
    status: str
    message: str

    model_config = {"populate_by_name": True}


@router.post("/{approver_id}/verify-webhook", response_model=VerifyWebhookResponse)
async def verify_system_approver_webhook(
    approver_id: str,
    request: VerifyWebhookRequest,
    current_user: Annotated[dict[str, Any], Depends(require_admin)],
) -> VerifyWebhookResponse:
    """
    Verify a system approver via webhook test result.

    Called after testing the webhook to mark the system approver as verified.
    Only works for system approvers (approver_type='system').
    """
    company_id = current_user.get("company_id")
    if not company_id:
        raise BadRequestError("Company ID not found in token")

    verification_service = get_approver_verification_service()

    try:
        result = verification_service.verify_system_approver(
            company_id=company_id,
            approver_id=approver_id,
            webhook_test_success=request.success,
            webhook_response_code=request.response_code,
            webhook_error=request.error,
        )

        # Audit log
        if result["success"]:
            approver_service = get_approver_service()
            approver = approver_service.get_approver(company_id, approver_id)
            activity_service.log_approver_verified(
                company_id=company_id,
                approver_id=approver_id,
                display_name=approver.display_name,
                channel_type="webhook",
                environment_id=approver.environment_id,
            )

        return VerifyWebhookResponse(
            success=result["success"],
            approverId=result["approver_id"],
            status=result["status"],
            message=result["message"],
        )

    except ApproverNotFoundError:
        raise NotFoundError(f"Approver '{approver_id}' not found")
    except InvalidStatusTransitionError as e:
        raise BadRequestError(str(e))


@router.post("/{approver_id}/revoke-verification", response_model=ApproverResponse)
async def revoke_verification(
    approver_id: str,
    current_user: Annotated[dict[str, Any], Depends(require_admin)],
) -> ApproverResponse:
    """
    Revoke a pending verification (admin action).

    Resets approver back to draft status, clearing verification data.
    Use case: verification sent to wrong person, need to cancel and re-send.
    """
    company_id = current_user.get("company_id")
    if not company_id:
        raise BadRequestError("Company ID not found in token")

    company_repo_guard = CompanyRepository()
    company = company_repo_guard.get(company_id)

    service = get_approver_service()
    user_email = current_user.get("email", "unknown")

    try:
        # Get approver email before revoking (needed for notification)
        approver_before = service.get_approver(company_id, approver_id)
        approver_email = _get_approver_email(approver_before)

        approver = service.revoke_verification(company_id, approver_id)

        # Use specific event type for approver verification revoked
        activity_service.log_approver_verification_revoked(
            company_id=company_id,
            user_id=current_user.get("sub", "unknown"),
            user_email=user_email,
            approver_id=approver_id,
            display_name=approver.display_name,
            approver_email=approver_email,
            environment_id=approver.environment_id,
        )

        # Send notification email to approver (if they have an email)
        if approver_email:
            try:
                from portal.backend.src.services.email_service import send_approver_verification_revoked_notification

                # Get company name
                company_repo = CompanyRepository()
                company = company_repo.get(company_id)
                company_name = company.company_name if company else "your company"

                send_approver_verification_revoked_notification(
                    email=approver_email,
                    display_name=approver.display_name,
                    company_name=company_name,
                    revoked_by_email=user_email,
                )
            except Exception as e:
                # Log but don't fail the revocation
                logger.warning(
                    f"Failed to send verification revoked notification to approver: {e}",
                    extra={"approver_id": approver_id, "email": approver_email},
                )

        return _approver_to_response(approver)

    except ApproverNotFoundError:
        raise NotFoundError(f"Approver '{approver_id}' not found")
    except InvalidStatusTransitionError as e:
        raise BadRequestError(str(e))


# ============================================================================
# Slack Validation
# ============================================================================


class ValidateSlackRequest(BaseModel):
    """Request to validate a Slack user or channel ID."""

    slack_id: str = Field(
        ...,
        alias="slackId",
        description="Slack user ID (U...) or channel ID (C...)",
        min_length=1,
    )

    model_config = {"populate_by_name": True}


class ValidateSlackResponse(BaseModel):
    """Response for Slack ID validation."""

    valid: bool = Field(..., description="Whether the ID is valid")
    type: str | None = Field(
        default=None,
        description="Type: 'user' or 'channel'",
    )
    display_name: str | None = Field(
        default=None,
        alias="displayName",
        description="Display name (real name for users, channel name for channels)",
    )
    handle: str | None = Field(
        default=None,
        description="Handle (@username for users, #channel for channels)",
    )
    error: str | None = Field(
        default=None,
        description="Error message if validation failed",
    )

    model_config = {"populate_by_name": True}


@router.post("/validate-slack", response_model=ValidateSlackResponse)
async def validate_slack_id(
    request: ValidateSlackRequest,
    current_user: Annotated[dict[str, Any], Depends(require_admin)],
) -> ValidateSlackResponse:
    """
    Validate a Slack user or channel ID and return display information.

    This endpoint validates Slack IDs by calling the Gateway API, which has
    access to the Slack bot token. This prevents typos when entering Slack
    IDs for approvers.

    The company must have Slack integration configured (workspace ID set)
    before this endpoint can be used.

    Args:
        request: Slack ID to validate

    Returns:
        Validation result with display name and handle
    """
    import httpx
    from portal.backend.src.config import get_portal_settings

    company_id = current_user.get("company_id")
    if not company_id:
        raise BadRequestError("Company ID not found in token")

    # Get company's Slack workspace ID
    company_repo = CompanyRepository()
    company = company_repo.get(company_id)

    if not company:
        raise NotFoundError("Company not found")

    if not company.slack_workspace_id:
        return ValidateSlackResponse(
            valid=False,
            error="Slack integration not configured. Please configure your Slack workspace in Company Settings first.",
        )

    settings = get_portal_settings()

    # Call Gateway API to validate Slack ID
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            gateway_url = f"{settings.gateway_api_url}/v1/slack/validate"

            headers = {}
            if settings.gateway_api_key:
                headers["X-API-Key"] = settings.gateway_api_key

            response = await client.post(
                gateway_url,
                json={
                    "slackId": request.slack_id,
                    "workspaceId": company.slack_workspace_id,
                },
                headers=headers,
            )

            if response.status_code == 200:
                data = response.json()
                return ValidateSlackResponse(
                    valid=data.get("valid", False),
                    type=data.get("type"),
                    display_name=data.get("displayName"),
                    handle=data.get("handle"),
                    error=data.get("error"),
                )
            else:
                logger.error(
                    f"Gateway Slack validation failed: {response.status_code}",
                    extra={
                        "company_id": company_id,
                        "slack_id": request.slack_id,
                        "status_code": response.status_code,
                    },
                )
                return ValidateSlackResponse(
                    valid=False,
                    error="Failed to validate Slack ID. Please try again later.",
                )

    except httpx.TimeoutException:
        logger.error(
            "Gateway Slack validation timed out",
            extra={"company_id": company_id, "slack_id": request.slack_id},
        )
        return ValidateSlackResponse(
            valid=False,
            error="Validation timed out. Please try again.",
        )
    except Exception as e:
        logger.error(
            f"Unexpected error during Slack validation: {e}",
            extra={"company_id": company_id, "slack_id": request.slack_id},
            exc_info=True,
        )
        return ValidateSlackResponse(
            valid=False,
            error="An unexpected error occurred. Please try again.",
        )


# ============================================================================
# Teams Validation
# ============================================================================


class ValidateTeamsRequest(BaseModel):
    """Request to validate a Teams user or channel ID."""

    teams_id: str = Field(
        ...,
        alias="teamsId",
        description="Teams user ID (Azure AD Object ID/UPN) or channel ID",
        min_length=1,
    )
    id_type: str = Field(
        ...,
        alias="idType",
        description="ID type: 'user' or 'channel'",
    )

    model_config = {"populate_by_name": True}


class ValidateTeamsResponse(BaseModel):
    """Response for Teams ID validation."""

    valid: bool = Field(..., description="Whether the ID is valid")
    type: str | None = Field(
        default=None,
        description="Type: 'user' or 'channel'",
    )
    display_name: str | None = Field(
        default=None,
        alias="displayName",
        description="Display name from Microsoft Graph",
    )
    error: str | None = Field(
        default=None,
        description="Error message if validation failed",
    )
    warning: str | None = Field(
        default=None,
        description="Warning message (e.g., deferred validation)",
    )

    model_config = {"populate_by_name": True}


@router.post("/validate-teams", response_model=ValidateTeamsResponse)
async def validate_teams_id(
    request: ValidateTeamsRequest,
    current_user: Annotated[dict[str, Any], Depends(require_admin)],
) -> ValidateTeamsResponse:
    """
    Validate a Teams user or channel ID and return display information.

    This endpoint validates Teams IDs by calling the Gateway API, which has
    access to the Microsoft Graph API via the company's Teams integration.
    This enables validation before adding Teams channels to approvers.

    The company must have Teams integration configured (tenant ID set)
    before this endpoint can be used.

    Args:
        request: Teams ID and type to validate

    Returns:
        Validation result with display name if valid
    """
    import httpx
    from portal.backend.src.config import get_portal_settings

    company_id = current_user.get("company_id")
    if not company_id:
        raise BadRequestError("Company ID not found in token")

    # Validate id_type
    if request.id_type not in ("user", "channel"):
        return ValidateTeamsResponse(
            valid=False,
            error="Invalid idType. Must be 'user' or 'channel'.",
        )

    # Get company's Teams tenant ID
    company_repo = CompanyRepository()
    company = company_repo.get(company_id)

    if not company:
        raise NotFoundError("Company not found")

    if not company.teams_tenant_id:
        return ValidateTeamsResponse(
            valid=False,
            error="Microsoft Teams integration not configured. Please configure your Teams tenant in Company Settings first.",
        )

    settings = get_portal_settings()

    # Call Gateway API to validate Teams ID
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            gateway_url = f"{settings.gateway_api_url}/v1/test/teams/validate"

            headers = {}
            if settings.gateway_api_key:
                headers["X-API-Key"] = settings.gateway_api_key

            response = await client.post(
                gateway_url,
                json={
                    "companyId": company_id,
                    "teamsId": request.teams_id,
                    "idType": request.id_type,
                },
                headers=headers,
            )

            if response.status_code == 200:
                data = response.json()
                return ValidateTeamsResponse(
                    valid=data.get("valid", False),
                    type=data.get("type"),
                    display_name=data.get("displayName"),
                    error=data.get("error"),
                    warning=data.get("warning"),
                )
            else:
                logger.error(
                    f"Gateway Teams validation failed: {response.status_code}",
                    extra={
                        "company_id": company_id,
                        "teams_id": request.teams_id,
                        "id_type": request.id_type,
                        "status_code": response.status_code,
                    },
                )
                return ValidateTeamsResponse(
                    valid=False,
                    error="Failed to validate Teams ID. Please try again later.",
                )

    except httpx.TimeoutException:
        logger.error(
            "Gateway Teams validation timed out",
            extra={"company_id": company_id, "teams_id": request.teams_id},
        )
        return ValidateTeamsResponse(
            valid=False,
            error="Validation timed out. Please try again.",
        )
    except Exception as e:
        logger.error(
            f"Unexpected error during Teams validation: {e}",
            extra={"company_id": company_id, "teams_id": request.teams_id},
            exc_info=True,
        )
        return ValidateTeamsResponse(
            valid=False,
            error="An unexpected error occurred. Please try again.",
        )


# ============================================================================
# Helpers
# ============================================================================


def _channel_input_to_dict(channel: ChannelInput) -> dict[str, Any]:
    """Convert ChannelInput to dict for service layer."""
    result: dict[str, Any] = {"type": channel.type}

    if channel.type == ChannelType.EMAIL.value:
        result["email"] = channel.email

    elif channel.type == ChannelType.SLACK_USER.value:
        result["slackUserId"] = channel.slack_user_id
        result["slackWorkspaceId"] = channel.slack_workspace_id

    elif channel.type == ChannelType.SLACK_CHANNEL.value:
        result["slackChannelId"] = channel.slack_channel_id
        result["slackWorkspaceId"] = channel.slack_workspace_id

    # Include primary channel flag
    if channel.is_primary:
        result["isPrimary"] = True

    return result


def _transform_channel_for_response(channel: dict[str, Any]) -> dict[str, Any]:
    """Transform channel dict for API response (type -> channelType, email -> channelId)."""
    channel_type = channel.get("type", "email")

    # Determine channelId based on type
    if channel_type == "email":
        channel_id = channel.get("email", "")
    elif channel_type == "slack_user":
        channel_id = channel.get("slackUserId", channel.get("slack_user_id", ""))
    elif channel_type == "slack_channel":
        channel_id = channel.get("slackChannelId", channel.get("slack_channel_id", ""))
    else:
        channel_id = ""

    result = {
        "channelType": channel_type,
        "channelId": channel_id,
        "status": channel.get("status", "pending"),
        "verifiedAt": channel.get("verifiedAt", channel.get("verified_at")),
        "verificationSentAt": channel.get("verificationSentAt", channel.get("verification_sent_at")),
        "errorMessage": channel.get("errorMessage", channel.get("error_message")),
        # Include primary channel flag
        "isPrimary": channel.get("isPrimary", channel.get("is_primary", False)),
    }

    # Include Slack display name if available
    slack_display_name = channel.get("slack_display_name") or channel.get("slackDisplayName")
    slack_handle = channel.get("slack_handle") or channel.get("slackHandle")

    if slack_display_name:
        result["slackDisplayName"] = slack_display_name
    if slack_handle:
        result["slackHandle"] = slack_handle

    return result


def _approver_to_response(approver) -> ApproverResponse:
    """Convert Approver model to API response."""
    # Transform channels to frontend format
    transformed_channels = [_transform_channel_for_response(c) for c in approver.channels]

    # Fetch webhook name if this is a system approver with a webhook
    webhook_name = None
    if approver.webhook_id and approver.company_id:
        try:
            webhook_repo = WebhookRepository()
            webhook = webhook_repo.get_by_webhook_id(approver.company_id, approver.webhook_id)
            if webhook:
                webhook_name = webhook.display_name
        except Exception as e:
            # Log error but don't fail the response
            logger.warning(f"Failed to fetch webhook name for {approver.webhook_id}: {e}")

    return ApproverResponse(
        approver_id=approver.approver_id,
        company_id=approver.company_id,
        display_name=approver.display_name,
        # Include approver type
        approver_type=approver.approver_type.value,
        # Include webhook_id for system approvers
        webhook_id=approver.webhook_id,
        webhook_name=webhook_name,
        status=approver.status.value,
        channels=transformed_channels,
        created_at=approver.created_at,
        created_by=approver.created_by,
        updated_at=approver.updated_at,
        verification_sent_at=approver.verification_sent_at,
        verification_expires_at=approver.verification_expires_at,
        verified_at=approver.verified_at,
        removed_at=approver.removed_at,
        removed_by=approver.removed_by,
        removal_reason=approver.removal_reason,
        # Environment-scoped resources
        environment_id=approver.environment_id,
        linked_approver_id=approver.linked_approver_id,
    )


def _get_approver_email(approver) -> str | None:
    """
    Get the primary email address from an approver's channels.

    Returns the email from the first email channel found, or None if no email channel.
    Person approvers may have email channels; system approvers (webhook) do not.
    """
    if not approver.channels:
        return None

    for channel in approver.channels:
        channel_type = channel.get("type", "")
        if channel_type == "email":
            return channel.get("email")

    return None


def _get_channel_display_name(channel: dict[str, Any]) -> str:
    """Get a human-readable display name for a channel."""
    channel_type = channel.get("type", "email")
    if channel_type == "email":
        return channel.get("email", "email")
    elif channel_type == "slack_user":
        handle = channel.get("slack_handle") or channel.get("slackHandle")
        if handle:
            return f"@{handle}"
        return channel.get("slackUserId", channel.get("slack_user_id", "slack user"))
    elif channel_type == "slack_channel":
        return channel.get("slackChannelId", channel.get("slack_channel_id", "slack channel"))
    return channel_type


def _compute_approver_changes(
    original, updated, request: UpdateApproverRequest
) -> dict[str, Any]:
    """
    Compute detailed changes between original and updated approver for audit log.

    Returns a dict with specific change descriptions.
    """
    changes: dict[str, Any] = {}

    # Track display name changes
    if request.display_name and original.display_name != updated.display_name:
        changes["display_name"] = {
            "from": original.display_name,
            "to": updated.display_name,
        }

    # Track channel changes (only if channels were provided in request)
    if request.channels is not None:
        original_channels = original.channels or []
        updated_channels = updated.channels or []

        # Track isPrimary changes
        original_primary = None
        updated_primary = None

        for ch in original_channels:
            if ch.get("isPrimary") or ch.get("is_primary"):
                original_primary = _get_channel_display_name(ch)
                break

        for ch in updated_channels:
            if ch.get("isPrimary") or ch.get("is_primary"):
                updated_primary = _get_channel_display_name(ch)
                break

        if original_primary != updated_primary:
            changes["primary_channel"] = {
                "from": original_primary or "(none)",
                "to": updated_primary or "(none)",
            }

        # Track channel additions/removals
        original_ids = set()
        updated_ids = set()

        for ch in original_channels:
            original_ids.add(_get_channel_display_name(ch))
        for ch in updated_channels:
            updated_ids.add(_get_channel_display_name(ch))

        added = updated_ids - original_ids
        removed = original_ids - updated_ids

        if added:
            changes["channels_added"] = list(added)
        if removed:
            changes["channels_removed"] = list(removed)

        # If no specific changes detected but channels were updated
        if not changes.get("primary_channel") and not added and not removed:
            if len(original_channels) != len(updated_channels):
                changes["channels_updated"] = True

    return changes


# ============================================================================
# Promotion Workflow Endpoints
# ============================================================================


class PromoteApproverRequest(BaseModel):
    """Request to promote an approver to production."""

    production_approver_id: str | None = Field(
        default=None,
        alias="productionApproverId",
        description="ID for the new production approver (auto-generated if not provided)",
    )
    copy_channels: bool = Field(
        default=True,
        alias="copyChannels",
        description="Copy channel configuration from staging approver",
    )

    model_config = {"populate_by_name": True}


class PromoteApproverResponse(BaseModel):
    """Response after promoting an approver."""

    staging_approver: ApproverResponse = Field(alias="stagingApprover")
    production_approver: ApproverResponse = Field(alias="productionApprover")
    message: str

    model_config = {"populate_by_name": True}


@router.post(
    "/{approver_id}/promote",
    response_model=PromoteApproverResponse,
    summary="Promote approver to production",
)
async def promote_approver(
    approver_id: str,
    request: PromoteApproverRequest | None = None,
    current_user: dict = Depends(get_current_user),
    service: ApproverService = Depends(get_approver_service),
) -> PromoteApproverResponse:
    """
    Promote a staging-scoped approver to production.

    Creates a production copy of the staging approver and links them together
    for tracking. The staging approver remains unchanged.

    Validation:
    - Source approver must have environment_id='staging'
    - User must have production environment access
    - Approver must be verified

    Args:
        approver_id: ID of the staging approver to promote
        request: Optional promotion options
        current_user: Current authenticated user

    Returns:
        Both the original staging approver and the new production approver

    Raises:
        HTTPException 400: Approver is not staging-scoped
        HTTPException 403: User lacks production access
        HTTPException 404: Approver not found
    """
    company_id = current_user["company_id"]
    user_email = current_user["email"]

    # Validate user has production access
    user_envs = current_user.get("environment_access", [])
    if "production" not in user_envs and current_user.get("role") != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": "insufficient_permissions",
                "message": "Production access required to promote approvers",
            },
        )

    # Get the staging approver
    try:
        staging_approver = service.get_approver(company_id, approver_id)
    except ApproverNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "not_found", "message": f"Approver not found: {approver_id}"},
        )

    # Validate it's a staging approver
    if staging_approver.environment_id != "staging":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "invalid_operation",
                "message": f"Cannot promote: approver '{approver_id}' is not staging-scoped "
                f"(current environment: {staging_approver.environment_id or 'global'})",
            },
        )

    # Validate approver is verified
    if staging_approver.status != ApproverStatus.VERIFIED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "invalid_operation",
                "message": f"Cannot promote: approver '{approver_id}' is not verified "
                f"(current status: {staging_approver.status.value})",
            },
        )

    # Determine production approver ID
    if request and request.production_approver_id:
        prod_approver_id = request.production_approver_id
    else:
        # Generate based on staging ID
        prod_approver_id = f"{approver_id}-prod"

    # Check if production approver already exists
    try:
        existing_prod = service.get_approver(company_id, prod_approver_id)
        if existing_prod:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "error": "conflict",
                    "message": f"Production approver '{prod_approver_id}' already exists",
                },
            )
    except ApproverNotFoundError:
        pass  # Good - production approver doesn't exist yet

    # Copy channels if requested
    channels = []
    if request is None or request.copy_channels:
        channels = [dict(ch) for ch in staging_approver.channels]
        # Reset verification status on copied channels
        for ch in channels:
            if ch.get("type") == "email":
                ch["status"] = ChannelStatus.PENDING.value
                ch["verifiedAt"] = None
                ch["verified_at"] = None

    # Create production approver
    try:
        production_approver = service.create_approver(
            company_id=company_id,
            approver_id=prod_approver_id,
            display_name=f"{staging_approver.display_name} (Production)",
            channels=channels,
            created_by=user_email,
            approver_type=staging_approver.approver_type,
            webhook_id=staging_approver.webhook_id,
            environment_id="production",
        )
    except Exception as e:
        logger.error(f"Failed to create production approver: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "error": "internal_error",
                "message": f"Failed to create production approver: {str(e)}",
            },
        )

    # Link the approvers together
    try:
        service.update_approver(
            company_id=company_id,
            approver_id=approver_id,
            linked_approver_id=prod_approver_id,
        )
        service.update_approver(
            company_id=company_id,
            approver_id=prod_approver_id,
            linked_approver_id=approver_id,
        )
    except Exception as e:
        logger.warning(f"Failed to link approvers: {e}")

    # Refetch to get updated data
    staging_approver = service.get_approver(company_id, approver_id)
    production_approver = service.get_approver(company_id, prod_approver_id)

    # Log activity
    activity_service.log_activity(
        company_id=company_id,
        user_id=current_user.get("user_id", ""),
        user_email=user_email,
        action="approver_promoted",
        resource_type="approver",
        resource_id=approver_id,
        details={
            "staging_approver_id": approver_id,
            "production_approver_id": prod_approver_id,
            "channels_copied": request is None or request.copy_channels,
        },
    )

    return PromoteApproverResponse(
        staging_approver=_approver_to_response(staging_approver),
        production_approver=_approver_to_response(production_approver),
        message=f"Successfully promoted '{approver_id}' to production as '{prod_approver_id}'",
    )


class GetCompatibleApproversResponse(BaseModel):
    """Response for compatible approvers query."""

    approvers: list[ApproverResponse]
    total: int
    environment: str = Field(description="Environment filter used")

    model_config = {"populate_by_name": True}


@router.get(
    "/compatible",
    response_model=GetCompatibleApproversResponse,
    summary="Get environment-compatible approvers",
)
async def get_compatible_approvers(
    environment: str = Query(..., description="Target environment: 'staging' or 'production'"),
    current_user: dict = Depends(get_current_user),
    service: ApproverService = Depends(get_approver_service),
) -> GetCompatibleApproversResponse:
    """
    Get approvers compatible with a specific environment.

    Returns all approvers that can be assigned to policies in the specified environment.
    This includes:
    - Global approvers (environment_id=null) - compatible with all environments
    - Environment-specific approvers matching the requested environment

    Args:
        environment: Target environment ('staging' or 'production')
        current_user: Current authenticated user

    Returns:
        List of compatible approvers
    """
    if environment not in ["staging", "production"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": "invalid_input",
                "message": "Environment must be 'staging' or 'production'",
            },
        )

    company_id = current_user["company_id"]

    # Get all approvers
    all_approvers = service.list_approvers(company_id, include_removed=False)

    # Build webhook environment lookup for system approvers
    webhook_repo = WebhookRepository()
    webhook_env_lookup = {}
    for approver in all_approvers:
        if approver.webhook_id and approver.webhook_id not in webhook_env_lookup:
            webhook = webhook_repo.get_by_webhook_id(company_id, approver.webhook_id)
            if webhook:
                webhook_env_lookup[approver.webhook_id] = webhook.environment_id

    # Filter to compatible approvers
    compatible = []
    for approver in all_approvers:
        # Get effective environment
        if approver.webhook_id:
            approver_env = webhook_env_lookup.get(approver.webhook_id)
        else:
            approver_env = approver.environment_id

        # Check compatibility: null (global) is compatible with all, otherwise must match
        if approver_env is None or approver_env == environment:
            compatible.append(approver)

    return GetCompatibleApproversResponse(
        approvers=[_approver_to_response(a) for a in compatible],
        total=len(compatible),
        environment=environment,
    )
