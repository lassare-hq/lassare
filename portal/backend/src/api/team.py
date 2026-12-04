"""
Team Management Endpoints

REST API for team collaboration and RBAC.

Endpoints:
- POST /team/invitations: Invite team member
- GET /team/invitations: List pending invitations
- DELETE /team/invitations/:id: Cancel invitation
- POST /team/invitations/:id/resend: Resend invitation email
- GET /team/members: List all team members
- PUT /team/members/:id: Update member role/access
- DELETE /team/members/:id: Remove team member

Authorization: Requires JWT auth + admin role for most operations
"""

import logging
import os
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from portal.backend.src.models.team_invitation import TeamInvitation
from portal.backend.src.models.user import User, UserRole
from portal.backend.src.repositories.api_key_repo import APIKeyRepository
from portal.backend.src.repositories.company_repo import CompanyRepository
from portal.backend.src.repositories.team_invitation_repository import TeamInvitationRepository
from portal.backend.src.repositories.user_repo import UserRepository
from portal.backend.src.services.activity_service import activity_service
from portal.backend.src.services.admin_notification_service import admin_notification_service
from portal.backend.src.services.email_service import (
    send_invitation_email,
    send_role_change_notification,
    send_welcome_email,
)
from portal.backend.src.utils.exceptions import (
    BadRequestError,
    ConflictError,
    InsufficientPermissionsError,
    InternalServerError,
    InvitationPendingError,
    NotFoundError,
    UserExistsError,
)
from pydantic import BaseModel, EmailStr, Field, model_validator

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/team", tags=["Team"])

# Initialize repositories
invitation_repo = TeamInvitationRepository()
user_repo = UserRepository()
api_key_repo = APIKeyRepository()


# ============================================================================
# Dependencies (Shared authentication)
# ============================================================================

from portal.backend.src.api.dependencies import get_current_user


async def require_admin(current_user: Annotated[dict[str, any], Depends(get_current_user)]) -> dict[str, any]:
    """
    Require admin role for operation.

    Args:
        current_user: Current user from JWT token

    Returns:
        Current user dict

    Raises:
        HTTPException 403: If user is not admin
    """
    if current_user.get("role") != "admin":
        logger.warning(
            "Non-admin user attempted team management operation",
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


class InviteTeamMemberRequest(BaseModel):
    """Request to invite new team member"""

    model_config = {"populate_by_name": True}

    email: EmailStr = Field(..., description="Email address of invitee")
    role: str = Field(..., pattern="^(admin|developer|coder)$", description="Role to assign (includes coder)")
    environment_access: list[str] = Field(
        default=[],
        alias="environmentAccess",
        description="Environments the user can access (staging, production). Empty for coders.",
    )

    @model_validator(mode="after")
    def validate_environment_access(self) -> "InviteTeamMemberRequest":
        """Coders don't need environment access, but admins/developers do."""
        if self.role in ("admin", "developer") and len(self.environment_access) == 0:
            raise ValueError("Admin and developer roles require at least one environment")
        return self


class InvitationResponse(BaseModel):
    """Response for invitation operations"""

    model_config = {"populate_by_name": True}

    invitation_id: str = Field(..., alias="invitationId")
    email: EmailStr
    role: str
    environment_access: list[str] = Field(..., alias="environmentAccess")
    invited_by: str = Field(..., alias="invitedBy")
    inviter_email: str | None = Field(None, alias="inviterEmail")
    invited_at: str = Field(..., alias="invitedAt")
    expires_at: str = Field(..., alias="expiresAt")
    status: str


class InvitationListResponse(BaseModel):
    """Response for list invitations endpoint"""

    model_config = {"populate_by_name": True}

    invitations: list[InvitationResponse]
    total: int


class MemberResponse(BaseModel):
    """Response for team member operations"""

    model_config = {"populate_by_name": True}

    user_id: str = Field(..., alias="userId")
    email: EmailStr
    name: str | None = Field(None, description="User's full name")
    role: str
    environment_access: list[str] = Field(..., alias="environmentAccess")
    created_at: str = Field(..., alias="createdAt")
    last_login_at: str | None = Field(None, alias="lastLoginAt")


class MemberListResponse(BaseModel):
    """Response for list members endpoint"""

    model_config = {"populate_by_name": True}

    members: list[MemberResponse]
    total: int


class UpdateMemberRequest(BaseModel):
    """Request to update team member"""

    model_config = {"populate_by_name": True}

    role: str | None = Field(None, pattern="^(admin|developer|coder)$")  # includes coder
    environment_access: list[str] | None = Field(None, alias="environmentAccess", min_length=1)


# ============================================================================
# POST /team/invitations - Invite Team Member
# ============================================================================


@router.post(
    "/invitations",
    response_model=InvitationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def invite_team_member(
    request: InviteTeamMemberRequest,
    current_user: dict = Depends(require_admin),
) -> InvitationResponse:
    """
    Invite new team member with role-based access.

    Validates:
    - Email not already a user in company
    - No pending invitation for same email
    - Inviter is admin (enforced by require_admin)

    Sends:
    - Email invitation with 7-day expiration link

    Args:
        request: Invitation details
        current_user: Current admin user

    Returns:
        Created invitation with token (for testing)

    Raises:
        HTTPException 400: Email already in use or pending invitation
        HTTPException 403: Not admin
    """
    try:
        company_id = current_user["company_id"]
        inviter_id = current_user["user_id"]

        # Fetch company for email template
        company_repo = CompanyRepository()
        company = company_repo.get(company_id)
        company_name = company.company_name if company else "the team"

        # Check if active user already exists
        # Allow re-inviting deleted/inactive users
        existing_user = user_repo.get_by_email(company_id, request.email)
        if existing_user and existing_user.active:
            raise UserExistsError(email=request.email)

        # Check for pending invitation
        existing_invitation = invitation_repo.get_by_email(company_id, request.email)
        if existing_invitation and existing_invitation.status == "pending":
            raise InvitationPendingError(
                email=request.email,
                expires_at=existing_invitation.expires_at,
            )

        # Generate invitation token
        invitation_id = f"inv_{secrets.token_urlsafe(16)}"
        invitation_token = secrets.token_urlsafe(32)  # 32-byte secure token

        # Create invitation
        now = datetime.now(UTC)
        expires_at = now + timedelta(days=7)  # 7-day expiration

        invitation = TeamInvitation(
            invitation_id=invitation_id,
            company_id=company_id,
            email=request.email,
            token=invitation_token,
            role=request.role,
            environment_access=request.environment_access,
            invited_by=inviter_id,
            inviter_email=current_user["email"],  # Store inviter email for display
            invited_at=now.isoformat(),
            expires_at=expires_at.isoformat(),
            status="pending",
            ttl=int((expires_at + timedelta(days=30)).timestamp()),  # Auto-delete 30 days after expiration
        )

        created_invitation = invitation_repo.create(invitation)

        # Send invitation email via SES
        portal_url = os.getenv("PORTAL_URL", "https://portal-dev.lassare.com")
        invitation_link = f"{portal_url}/accept-invitation?token={invitation_token}"
        try:
            send_invitation_email(
                email=request.email,
                invitation_link=invitation_link,
                inviter_email=current_user["email"],
                role=request.role,
                environment_access=request.environment_access,
                company_name=company_name,
            )
        except Exception as e:
            # Log but don't fail - invitation is created in DB
            logger.warning(f"Failed to send invitation email to {request.email}: {e}")

        logger.info(
            f"Team invitation created for {request.email}",
            extra={
                "company_id": company_id,
                "invitation_id": invitation_id,
                "inviter_id": inviter_id,
                "role": request.role,
            },
        )

        # Log activity
        activity_service.log_team_invitation_sent(
            company_id=company_id,
            user_id=inviter_id,
            user_email=current_user["email"],
            invitee_email=request.email,
            role=request.role,
            environment_access=request.environment_access,
        )

        return InvitationResponse(
            invitation_id=created_invitation.invitation_id,
            email=created_invitation.email,
            role=created_invitation.role,
            environment_access=created_invitation.environment_access,
            invited_by=created_invitation.invited_by,
            inviter_email=created_invitation.inviter_email,
            invited_at=created_invitation.invited_at,
            expires_at=created_invitation.expires_at,
            status=created_invitation.status,
        )

    except (ConflictError, InsufficientPermissionsError, HTTPException):
        raise
    except Exception as e:
        logger.error(f"Failed to create invitation: {e}", exc_info=True)
        raise InternalServerError(
            message="Failed to create invitation",
            details={"error": str(e)},
        )


# ============================================================================
# GET /team/invitations - List Pending Invitations
# ============================================================================


@router.get("/invitations", response_model=InvitationListResponse)
async def list_invitations(
    current_user: dict = Depends(require_admin),
    status_filter: str = Query("pending", alias="status", pattern="^(pending|accepted|expired)$"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> InvitationListResponse:
    """
    List team invitations with optional status filter (defaults to 'pending').

    Args:
        current_user: Current admin user
        status_filter: Filter by status (pending, accepted, expired) - defaults to 'pending'
        limit: Max results
        offset: Skip N results

    Returns:
        List of invitations

    Raises:
        HTTPException 403: Not admin
    """
    try:
        company_id = current_user["company_id"]

        # Query invitations
        invitations = invitation_repo.list_by_company(
            company_id=company_id,
            status=status_filter,  # Repository parameter is 'status' not 'status_filter'
        )

        # Apply pagination (repository doesn't support limit/offset yet)
        if offset:
            invitations = invitations[offset:]
        if limit:
            invitations = invitations[:limit]

        # Convert to response models
        invitation_responses = [
            InvitationResponse(
                invitation_id=inv.invitation_id,
                email=inv.email,
                role=inv.role,
                environment_access=inv.environment_access,
                invited_by=inv.invited_by,
                inviter_email=inv.inviter_email,
                invited_at=inv.invited_at,
                expires_at=inv.expires_at,
                status=inv.status,
            )
            for inv in invitations
        ]

        logger.info(
            f"Listed {len(invitations)} invitations",
            extra={"company_id": company_id, "status_filter": status_filter},
        )

        return InvitationListResponse(
            invitations=invitation_responses,
            total=len(invitation_responses),
        )

    except Exception as e:
        logger.error(f"Failed to list invitations: {e}", exc_info=True)
        raise InternalServerError(
            message="Failed to list invitations",
            details={"error": str(e)},
        )


# ============================================================================
# DELETE /team/invitations/{id} - Cancel Invitation
# ============================================================================


@router.delete("/invitations/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_invitation(
    invitation_id: str,
    current_user: dict = Depends(require_admin),
):
    """
    Cancel pending invitation.

    Args:
        invitation_id: Invitation ID
        current_user: Current admin user

    Returns:
        No content (204)

    Raises:
        HTTPException 403: Not admin
        HTTPException 404: Invitation not found
    """
    try:
        company_id = current_user["company_id"]

        # Get invitation to find email (DynamoDB key requires email)
        invitation = invitation_repo.get_by_id(company_id, invitation_id)
        if not invitation:
            raise NotFoundError(
                message=f"Invitation not found: {invitation_id}",
                details={"invitation_id": invitation_id},
            )

        # Delete invitation using email (SK key)
        invitation_repo.delete(company_id, invitation.email)

        logger.info(
            f"Canceled invitation {invitation_id}",
            extra={"company_id": company_id, "invitation_id": invitation_id, "email": invitation.email},
        )

        # Log invitation_cancelled event
        try:
            activity_service.log_team_invitation_cancelled(
                company_id=company_id,
                user_id=current_user.get("user_id", ""),
                user_email=current_user.get("email", ""),
                invitee_email=invitation.email,
            )
        except Exception as e:
            logger.warning(f"Failed to log invitation cancelled: {e}")

        return None

    except (NotFoundError, HTTPException):
        raise
    except Exception as e:
        logger.error(f"Failed to cancel invitation: {e}", exc_info=True)
        raise InternalServerError(
            message="Failed to cancel invitation",
            details={"error": str(e)},
        )


# ============================================================================
# POST /team/invitations/{id}/resend - Resend Invitation
# ============================================================================


@router.post("/invitations/{invitation_id}/resend", response_model=InvitationResponse)
async def resend_invitation(
    invitation_id: str,
    current_user: dict = Depends(require_admin),
) -> InvitationResponse:
    """
    Resend invitation email with new expiration date.

    Extends expiration by 7 days from now.

    Args:
        invitation_id: Invitation ID
        current_user: Current admin user

    Returns:
        Updated invitation

    Raises:
        HTTPException 403: Not admin
        HTTPException 404: Invitation not found
        HTTPException 400: Invitation already accepted
    """
    try:
        company_id = current_user["company_id"]

        # Fetch company for email template
        company_repo = CompanyRepository()
        company = company_repo.get(company_id)
        company_name = company.company_name if company else "the team"

        # Get invitation
        invitation = invitation_repo.get_by_id(company_id, invitation_id)
        if not invitation:
            raise NotFoundError(
                message=f"Invitation not found: {invitation_id}",
                details={"invitation_id": invitation_id},
            )

        if invitation.status == "accepted":
            raise BadRequestError(
                message="Cannot resend accepted invitation",
                details={"invitation_id": invitation_id, "status": "accepted"},
            )

        # Update expiration date
        now = datetime.now(UTC)
        new_expires_at = now + timedelta(days=7)

        updated_invitation = invitation_repo.update_expiration(
            company_id=company_id,
            invitation_id=invitation_id,
            new_expires_at=new_expires_at.isoformat(),
        )

        # Resend invitation email via SES
        portal_url = os.getenv("PORTAL_URL", "https://portal-dev.lassare.com")
        invitation_link = f"{portal_url}/accept-invitation?token={invitation.token}"
        try:
            send_invitation_email(
                email=invitation.email,
                invitation_link=invitation_link,
                inviter_email=current_user["email"],
                role=invitation.role,
                environment_access=invitation.environment_access,
                company_name=company_name,
            )
        except Exception as e:
            # Log but don't fail - invitation expiration is updated in DB
            logger.warning(f"Failed to resend invitation email to {invitation.email}: {e}")

        logger.info(
            f"Resent invitation {invitation_id}",
            extra={"company_id": company_id, "invitation_id": invitation_id},
        )

        return InvitationResponse(
            invitation_id=updated_invitation.invitation_id,
            email=updated_invitation.email,
            role=updated_invitation.role,
            environment_access=updated_invitation.environment_access,
            invited_by=updated_invitation.invited_by,
            invited_at=updated_invitation.invited_at,
            expires_at=updated_invitation.expires_at,
            status=updated_invitation.status,
        )

    except (NotFoundError, BadRequestError, HTTPException):
        raise
    except Exception as e:
        logger.error(f"Failed to resend invitation: {e}", exc_info=True)
        raise InternalServerError(
            message="Failed to resend invitation",
            details={"error": str(e)},
        )


# ============================================================================
# GET /team/invitations/validate - Validate Invitation Token (Public)
# ============================================================================


class InvitationDetailsResponse(BaseModel):
    """Response for invitation validation (public endpoint)"""

    model_config = {"populate_by_name": True}

    invitation_id: str = Field(..., alias="invitationId")
    company_id: str = Field(..., alias="companyId")
    company_name: str = Field(..., alias="companyName")
    email: EmailStr
    role: str
    environment_access: list[str] = Field(..., alias="environmentAccess")
    invited_by: str = Field(..., alias="invitedBy")
    inviter_email: str = Field(..., alias="inviterEmail")
    expires_at: str = Field(..., alias="expiresAt")


@router.get("/invitations/validate", response_model=InvitationDetailsResponse)
async def validate_invitation_token(
    token: str = Query(..., description="Invitation token from email link"),
) -> InvitationDetailsResponse:
    """
    Validate invitation token and return invitation details (PUBLIC endpoint).

    This endpoint is public (no authentication) to allow users to view
    invitation details before signing up.

    Args:
        token: Invitation token from email link

    Returns:
        Invitation details if valid (includes companyName and inviterEmail)

    Raises:
        HTTPException 404: Token not found
        HTTPException 400: Token expired
    """
    try:
        # Lazy-load repositories to avoid Lambda cold-start issues
        from portal.backend.src.repositories.company_repo import CompanyRepository

        company_repo_instance = CompanyRepository()

        # Query invitation by token (scan required - no GSI on token)
        invitation = invitation_repo.get_by_token(token)

        if not invitation:
            raise NotFoundError(
                message="Invitation not found",
                details={"hint": "This invitation link is invalid or has been canceled"},
            )

        # Check if expired
        expires_at = datetime.fromisoformat(invitation.expires_at.replace("Z", "+00:00"))
        if datetime.now(UTC) > expires_at:
            raise BadRequestError(
                message="Invitation has expired",
                details={"expires_at": invitation.expires_at},
            )

        # Check if already accepted
        if invitation.status == "accepted":
            raise BadRequestError(
                message="Invitation already accepted",
                details={"status": "accepted"},
            )

        # Get company name
        company = company_repo_instance.get_by_id(invitation.company_id)
        if not company:
            raise NotFoundError(
                message=f"Company not found: {invitation.company_id}",
                details={"company_id": invitation.company_id},
            )

        # Get inviter email (prefer stored email, fallback to lookup for old invitations)
        if invitation.inviter_email:
            inviter_email = invitation.inviter_email
        else:
            # Fallback for old invitations without stored inviter_email
            # Note: invited_by contains Cognito user ID (UUID), not Portal user_id
            inviter = user_repo.get_by_cognito_user_id(invitation.invited_by)
            if not inviter:
                logger.warning(f"Inviter not found by Cognito ID: {invitation.invited_by}, using fallback")
                inviter_email = "team@lassare.com"  # Fallback if inviter was deleted
            else:
                inviter_email = inviter.email

        logger.info(
            f"Validated invitation token for {invitation.email}",
            extra={"company_id": invitation.company_id, "invitation_id": invitation.invitation_id},
        )

        return InvitationDetailsResponse(
            invitation_id=invitation.invitation_id,
            company_id=invitation.company_id,
            company_name=company.company_name,
            email=invitation.email,
            role=invitation.role,
            environment_access=invitation.environment_access,
            invited_by=invitation.invited_by,
            inviter_email=inviter_email,
            expires_at=invitation.expires_at,
        )

    except (NotFoundError, BadRequestError):
        raise
    except Exception as e:
        logger.error(f"Failed to validate invitation: {e}", exc_info=True)
        raise InternalServerError(
            message="Failed to validate invitation",
            details={"error": str(e)},
        )


# ============================================================================
# POST /team/invitations/accept - Accept Invitation
# ============================================================================


class AcceptInvitationRequest(BaseModel):
    """Request to accept team invitation"""

    model_config = {"populate_by_name": True}

    token: str = Field(..., description="Invitation token from email link")
    password: str = Field(..., min_length=8, max_length=128, description="User password (8+ characters)")


class AcceptInvitationResponse(BaseModel):
    """Response for invitation acceptance (user must sign in manually)"""

    model_config = {"populate_by_name": True}

    message: str = Field(..., description="Success message")
    redirect_to: str | None = Field(default=None, alias="redirectTo", description="URL to redirect user to")
    access_token: str | None = Field(default=None, alias="accessToken", description="JWT access token (deprecated)")
    refresh_token: str | None = Field(default=None, alias="refreshToken", description="Refresh token (deprecated)")
    expires_in: int | None = Field(default=None, alias="expiresIn", description="Access token expiry (deprecated)")
    token_type: str = Field(default="Bearer", alias="tokenType", description="Token type")
    user: dict = Field(..., description="User details (userId, email, role, companyId)")


@router.post("/invitations/accept", response_model=AcceptInvitationResponse)
async def accept_invitation(request: AcceptInvitationRequest) -> AcceptInvitationResponse:
    """
    Accept team invitation, create user, and auto-login.

    This endpoint (PUBLIC, no auth required):
    1. Validates invitation token (not expired, not accepted)
    2. Creates Cognito user with email verified (no verification required)
    3. Creates DynamoDB user record linked to inviter's company
    4. Marks invitation as accepted
    5. Returns JWT tokens for immediate sign-in (auto-login)

    Args:
        request: Token and password

    Returns:
        JWT tokens and user details

    Raises:
        HTTPException 404: Token not found
        HTTPException 400: Token expired/accepted or password invalid
        HTTPException 409: Email already exists
        HTTPException 500: Failed to create user
    """
    import boto3
    from botocore.exceptions import ClientError
    from portal.backend.src.config import get_portal_settings
    from portal.backend.src.repositories.company_repo import CompanyRepository

    settings = get_portal_settings()
    cognito_client = boto3.client("cognito-idp", region_name=settings.aws_region)
    company_repo_instance = CompanyRepository()

    try:
        # Step 1: Validate invitation token (reuse validation logic)
        invitation = invitation_repo.get_by_token(request.token)

        if not invitation:
            raise NotFoundError(
                message="Invitation not found",
                details={"hint": "This invitation link is invalid or has been canceled"},
            )

        # Check if expired
        expires_at = datetime.fromisoformat(invitation.expires_at.replace("Z", "+00:00"))
        if datetime.now(UTC) > expires_at:
            raise BadRequestError(
                message="Invitation has expired",
                details={"expires_at": invitation.expires_at},
            )

        # Check if already accepted
        if invitation.status == "accepted":
            raise BadRequestError(
                message="Invitation already accepted",
                details={"status": "accepted"},
            )

        company = company_repo_instance.get_by_id(invitation.company_id)

        # Step 2: Create Cognito user with AdminCreateUser (email pre-verified)
        # This bypasses email verification and allows immediate sign-in
        try:
            cognito_response = cognito_client.admin_create_user(
                UserPoolId=settings.cognito_user_pool_id,
                Username=invitation.email,
                UserAttributes=[
                    {"Name": "email", "Value": invitation.email},
                    {"Name": "email_verified", "Value": "true"},  # Skip verification
                ],
                MessageAction="SUPPRESS",  # Don't send welcome email
                TemporaryPassword=request.password,  # Set temporary password
            )

            cognito_user_sub = cognito_response["User"]["Username"]  # Cognito sub (UUID)

        except cognito_client.exceptions.UsernameExistsException:
            logger.warning(f"Accept invitation failed - user already exists: {invitation.email}")
            raise UserExistsError(email=invitation.email)

        except cognito_client.exceptions.InvalidPasswordException as e:
            logger.warning(f"Accept invitation failed - invalid password: {e}")
            raise BadRequestError(
                message=f"Password does not meet requirements: {e}",
                details={"hint": "Password must be at least 8 characters"},
            )

        except ClientError as e:
            logger.error(f"Cognito admin_create_user failed: {e}", exc_info=True)
            raise InternalServerError(
                message="Failed to create user account",
                details={"error": str(e)},
            )

        # Step 3: Set permanent password (so user doesn't need to change it)
        try:
            cognito_client.admin_set_user_password(
                UserPoolId=settings.cognito_user_pool_id,
                Username=invitation.email,
                Password=request.password,
                Permanent=True,  # Make it permanent (not temporary)
            )
        except ClientError as e:
            logger.error(f"Failed to set permanent password: {e}", exc_info=True)
            # Continue - user can still sign in and change password

        # Step 4: Create DynamoDB user record linked to inviter's company
        user_id = f"user_{secrets.token_urlsafe(16)}"
        now = datetime.now(UTC).isoformat()

        new_user = User(
            user_id=user_id,
            cognito_user_id=cognito_user_sub,
            company_id=invitation.company_id,
            email=invitation.email,
            role=invitation.role,
            environment_access=invitation.environment_access,
            created_at=now,
            last_login_at=None,
        )

        try:
            user_repo.create(new_user)

            logger.info(
                f"Created user from invitation: {invitation.email}",
                extra={
                    "user_id": user_id,
                    "company_id": invitation.company_id,
                    "role": invitation.role,
                    "cognito_sub": cognito_user_sub,
                },
            )

        except Exception as e:
            # Rollback: Delete Cognito user if DynamoDB creation fails
            logger.error(f"Failed to create user record, rolling back Cognito user: {e}")
            try:
                cognito_client.admin_delete_user(UserPoolId=settings.cognito_user_pool_id, Username=invitation.email)
            except Exception as rollback_error:
                logger.error(f"Rollback failed: {rollback_error}")

            raise InternalServerError(
                message="Failed to create user account",
                details={"error": str(e)},
            )

        # Step 5: Mark invitation as accepted
        try:
            invitation_repo.accept(company_id=invitation.company_id, email=invitation.email)
        except Exception as e:
            logger.warning(f"Failed to mark invitation as accepted: {e}")
            # Continue - user is created, invitation status is not critical

        # Step 6: Send welcome email (PostConfirmation trigger doesn't fire for AdminCreateUser)
        try:
            company = company_repo_instance.get_by_id(invitation.company_id)
            company_name = company.company_name if company else "the team"
            send_welcome_email(
                email=invitation.email,
                company_name=company_name,
                role=invitation.role,
            )
        except Exception as e:
            # Log but don't fail - welcome email is non-critical
            logger.warning(f"Failed to send welcome email to {invitation.email}: {e}")

        # Step 7: Log activity
        activity_service.log_team_member_joined(
            company_id=invitation.company_id,
            user_id=user_id,
            user_email=invitation.email,
            role=invitation.role,
            invited_by=invitation.inviter_email,
        )

        # Step 8: Notify admins about new team member
        try:
            # Get user's display name (email prefix if no name set)
            display_name = invitation.email.split("@")[0]
            admin_notification_service.notify_member_joined(
                company_id=invitation.company_id,
                new_member_email=invitation.email,
                new_member_name=display_name,
                role=invitation.role,
                environment_access=invitation.environment_access,
            )
        except Exception as e:
            # Non-critical - log but don't fail
            logger.warning(f"Failed to send member joined notification: {e}")

        # Step 9: Return success (user must sign in manually)
        # Note: Auto-login removed due to Cognito auth flow configuration issues
        # Users will be redirected to /auth/signin to complete the process
        logger.info(
            f"Invitation accepted successfully: {invitation.email}",
            extra={"company_id": invitation.company_id, "user_id": user_id},
        )

        return AcceptInvitationResponse(
            message="Invitation accepted successfully! Please sign in with your new account.",
            redirect_to="/auth/signin",
            user={
                "userId": user_id,
                "email": invitation.email,
                "role": invitation.role,
                "companyId": invitation.company_id,
                "environmentAccess": invitation.environment_access,
            },
        )

    except (NotFoundError, BadRequestError, UserExistsError, InsufficientPermissionsError, HTTPException):
        raise
    except Exception as e:
        logger.error(f"Failed to accept invitation: {e}", exc_info=True)
        raise InternalServerError(
            message="Failed to accept invitation",
            details={"error": str(e)},
        )


# ============================================================================
# GET /team/members - List Team Members
# ============================================================================


@router.get("/members", response_model=MemberListResponse)
async def list_members(
    current_user: dict = Depends(get_current_user),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> MemberListResponse:
    """
    List all team members in company.

    Available to all authenticated users.

    Args:
        current_user: Current user
        limit: Max results
        offset: Skip N results

    Returns:
        List of team members
    """
    try:
        company_id = current_user["company_id"]

        # Query users (pagination handled in-memory for now)
        all_users = user_repo.list_by_company(company_id=company_id)

        # Apply pagination in-memory
        users = all_users[offset : offset + limit]

        # Convert to response models
        member_responses = [
            MemberResponse(
                user_id=user.user_id,
                email=user.email,
                name=user.full_name,
                role=user.role,
                environment_access=user.environment_access,
                created_at=user.created_at,
                last_login_at=user.last_login_at,
            )
            for user in users
        ]

        logger.info(
            f"Listed {len(users)} team members",
            extra={"company_id": company_id},
        )

        return MemberListResponse(
            members=member_responses,
            total=len(member_responses),
        )

    except Exception as e:
        logger.error(f"Failed to list members: {e}", exc_info=True)
        raise InternalServerError(
            message="Failed to list team members",
            details={"error": str(e)},
        )


# ============================================================================
# PUT /team/members/{id} - Update Team Member
# ============================================================================


@router.put("/members/{user_id}", response_model=MemberResponse)
async def update_member(
    user_id: str,
    request: UpdateMemberRequest,
    current_user: dict = Depends(require_admin),
) -> MemberResponse:
    """
    Update team member role or environment access.

    Sends email notification to affected user.

    Args:
        user_id: User ID to update
        request: Updates to apply
        current_user: Current admin user

    Returns:
        Updated member details

    Raises:
        HTTPException 400: Invalid update
        HTTPException 403: Not admin
        HTTPException 404: User not found
    """
    try:
        company_id = current_user["company_id"]

        # Validate at least one field is being updated
        updates = request.dict(exclude_unset=True)
        if not updates:
            raise BadRequestError(
                message="No updates provided",
                details={"hint": "Provide at least one field to update (role, environmentAccess)"},
            )

        # Get old user data for email comparison
        old_user = user_repo.get(company_id, user_id)
        if not old_user:
            raise NotFoundError(
                message=f"User not found: {user_id}",
                details={"user_id": user_id},
            )

        # Update user - extract role and environment_access from updates
        role_str = updates.get("role")
        role = UserRole(role_str) if role_str else None
        environment_access = updates.get("environment_access") or updates.get("environmentAccess")

        updated_user = user_repo.update_role_and_permissions(
            company_id=company_id,
            user_id=user_id,
            role=role,
            environment_access=environment_access,
        )

        if not updated_user:
            raise NotFoundError(
                message=f"User not found: {user_id}",
                details={"user_id": user_id},
            )

        # Send email notification
        try:
            # Convert UserRole enum to string value for email template
            old_role_str = old_user.role.value if old_user.role and "role" in updates else None
            new_role_str = updated_user.role.value if updated_user.role and "role" in updates else None

            send_role_change_notification(
                email=updated_user.email,
                old_role=old_role_str,
                new_role=new_role_str,
                old_environment_access=old_user.environment_access if "environment_access" in updates else None,
                new_environment_access=updated_user.environment_access if "environment_access" in updates else None,
                changed_by_email=current_user["email"],
            )
        except Exception as e:
            # Log but don't fail - user update is already saved
            logger.warning(f"Failed to send role change notification to {updated_user.email}: {e}")

        # Log activity for role change
        if "role" in updates and old_user.role != updated_user.role:
            activity_service.log_team_role_changed(
                company_id=company_id,
                user_id=current_user["user_id"],
                user_email=current_user["email"],
                target_user_email=updated_user.email,
                old_role=old_user.role,
                new_role=updated_user.role,
            )

        logger.info(
            f"Updated team member {user_id}",
            extra={
                "company_id": company_id,
                "user_id": user_id,
                "updates": updates,
                "updated_by": current_user["user_id"],
            },
        )

        return MemberResponse(
            user_id=updated_user.user_id,
            email=updated_user.email,
            name=updated_user.full_name,
            role=updated_user.role,
            environment_access=updated_user.environment_access,
            created_at=updated_user.created_at,
            last_login_at=updated_user.last_login_at,
        )

    except (BadRequestError, NotFoundError, HTTPException):
        raise
    except Exception as e:
        logger.error(f"Failed to update member: {e}", exc_info=True)
        raise InternalServerError(
            message="Failed to update team member",
            details={"error": str(e)},
        )


# ============================================================================
# DELETE /team/members/{id} - Remove Team Member
# ============================================================================


@router.delete("/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(
    user_id: str,
    current_user: dict = Depends(require_admin),
):
    """
    Remove team member from company.

    Protections:
    - Cannot remove the company owner
    - Admins cannot remove themselves
    - Cascading revocation of sessions and API keys

    Args:
        user_id: User ID to remove
        current_user: Current admin user

    Returns:
        No content (204)

    Raises:
        HTTPException 400: Cannot remove company owner or self
        HTTPException 403: Not admin
        HTTPException 404: User not found
    """
    try:
        company_id = current_user["company_id"]

        # The company owner cannot be removed
        company_repo = CompanyRepository()
        company = company_repo.get(company_id)
        if company and company.owner_user_id == user_id:
            raise BadRequestError(message="Cannot remove the company owner")

        # Admins cannot remove themselves
        if user_id == current_user["user_id"]:
            raise BadRequestError(
                message="You cannot remove yourself",
                details={"hint": "Another admin must remove you from the team"},
            )

        # Get user before deletion to log email and revoke API key
        user_to_remove = user_repo.get(company_id, user_id)
        removed_user_email = user_to_remove.email if user_to_remove else user_id

        # Cascading revocation: Revoke personal API key
        if user_to_remove and user_to_remove.personal_api_key_id:
            try:
                api_key_repo.delete(company_id, user_to_remove.personal_api_key_id)
                logger.info(
                    "Revoked personal API key during member removal",
                    extra={
                        "user_id": user_id,
                        "key_id": user_to_remove.personal_api_key_id,
                    },
                )
            except Exception as e:
                # Log but don't fail - user removal should still proceed
                logger.warning(f"Failed to revoke API key during member removal: {e}")

        # Check for company API keys created by this user (notify admins for review)
        company_api_keys_by_user: list[str] = []
        try:
            all_keys = api_key_repo.list_by_company(company_id, active_only=True)
            company_api_keys_by_user = [
                key.name for key in all_keys
                if key.created_by == user_id and key.key_id != (user_to_remove.personal_api_key_id if user_to_remove else None)
            ]
        except Exception as e:
            logger.warning(f"Failed to check company API keys during member removal: {e}")

        # Delete user
        deleted = user_repo.delete(company_id, user_id)

        if not deleted:
            raise NotFoundError(
                message=f"User not found: {user_id}",
                details={"user_id": user_id},
            )

        # Clear owner fields if deleted user was the owner
        if company and company.owner_user_id == user_id:
            try:
                company_repo.clear_owner(company_id)
                logger.info(
                    "Cleared owner fields after owner deletion",
                    extra={"company_id": company_id, "deleted_owner_id": user_id},
                )
            except Exception as e:
                logger.warning(f"Failed to clear owner fields: {e}")

        # Log activity
        activity_service.log_team_member_removed(
            company_id=company_id,
            user_id=current_user["user_id"],
            user_email=current_user["email"],
            removed_user_email=removed_user_email,
            removed_by_email=current_user["email"],
        )

        # Notify admins about member removal
        try:
            # Determine if self-removal or removed by admin
            is_self_removal = user_id == current_user["user_id"]
            reason = "removed_self" if is_self_removal else "removed"

            # Get display name (use email prefix)
            display_name = removed_user_email.split("@")[0] if "@" in removed_user_email else removed_user_email

            admin_notification_service.notify_member_left(
                company_id=company_id,
                member_email=removed_user_email,
                member_name=display_name,
                reason=reason,
                removed_by=None if is_self_removal else current_user["email"],
            )

            # Notify admins if removed user had created company API keys
            if company_api_keys_by_user:
                admin_notification_service.notify_api_keys_review_needed(
                    company_id=company_id,
                    removed_user_email=removed_user_email,
                    removed_user_name=display_name,
                    api_key_names=company_api_keys_by_user,
                )
        except Exception as e:
            # Non-critical - log but don't fail
            logger.warning(f"Failed to send member removal notification: {e}")

        logger.info(
            f"Removed team member {user_id}",
            extra={
                "company_id": company_id,
                "user_id": user_id,
                "removed_by": current_user["user_id"],
            },
        )

        return None

    except (BadRequestError, NotFoundError, HTTPException):
        raise
    except Exception as e:
        logger.error(f"Failed to remove member: {e}", exc_info=True)
        raise InternalServerError(
            message="Failed to remove team member",
            details={"error": str(e)},
        )
