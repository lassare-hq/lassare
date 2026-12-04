"""
User Profile API Endpoints

Provides endpoints for user profile management:
- GET /users/me - Get current user profile
- PATCH /users/me - Update user profile (name, avatar)
- POST /auth/change-password - Change user password

Authorization: Requires JWT auth
"""

import logging
from datetime import UTC, datetime

import boto3
from botocore.exceptions import ClientError
from fastapi import APIRouter, Depends, HTTPException, Request, status
from portal.backend.src.api.dependencies import get_current_user
from portal.backend.src.config import get_portal_settings
from portal.backend.src.repositories.user_repo import UserRepository
from portal.backend.src.services.activity_service import activity_service
from portal.backend.src.utils.exceptions import NotFoundError
from pydantic import BaseModel, EmailStr, Field

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Users"])

# Repository and clients
user_repo = UserRepository()
settings = get_portal_settings()
cognito_client = boto3.client("cognito-idp", region_name=settings.aws_region)


# ============================================================================
# Request/Response Models
# ============================================================================


class UserProfileResponse(BaseModel):
    """User profile response."""

    user_id: str = Field(..., alias="userId", description="Portal user ID")
    cognito_user_id: str = Field(..., alias="cognitoUserId", description="Cognito user ID")
    company_id: str = Field(..., alias="companyId", description="Company ID")
    email: EmailStr = Field(..., description="User email")
    full_name: str | None = Field(None, alias="fullName", description="User's full name")
    avatar_url: str | None = Field(None, alias="avatarUrl", description="Avatar URL")
    role: str = Field(..., description="User role (admin/developer)")
    environment_access: list[str] = Field(..., alias="environmentAccess", description="Environment access")
    active: bool = Field(..., description="Account status")
    mfa_enabled: bool = Field(False, alias="mfaEnabled", description="MFA status")
    created_at: str = Field(..., alias="createdAt", description="Account creation date")
    last_login_at: str | None = Field(None, alias="lastLoginAt", description="Last login date")

    model_config = {"populate_by_name": True}


class UpdateProfileRequest(BaseModel):
    """Request to update user profile."""

    full_name: str | None = Field(
        None,
        alias="fullName",
        min_length=1,
        max_length=100,
        description="User's full name",
    )
    avatar_url: str | None = Field(
        None,
        alias="avatarUrl",
        description="Avatar URL",
    )

    model_config = {"populate_by_name": True}


class UpdateProfileResponse(BaseModel):
    """Response after updating profile."""

    user_id: str = Field(..., alias="userId")
    full_name: str | None = Field(None, alias="fullName")
    avatar_url: str | None = Field(None, alias="avatarUrl")
    updated_at: str = Field(..., alias="updatedAt")
    message: str = Field(default="Profile updated successfully")

    model_config = {"populate_by_name": True}


class ChangePasswordRequest(BaseModel):
    """Request to change password."""

    current_password: str = Field(
        ...,
        alias="currentPassword",
        min_length=1,  # No complexity validation on current password - just verify it's correct
        description="Current password",
    )
    new_password: str = Field(
        ...,
        alias="newPassword",
        min_length=8,
        max_length=128,
        description="New password (min 8 chars)",
    )

    model_config = {"populate_by_name": True}


class ChangePasswordResponse(BaseModel):
    """Response after password change."""

    success: bool = Field(True)
    message: str = Field(default="Password changed successfully")


class UserPreferences(BaseModel):
    """User preferences schema."""

    model_config = {"populate_by_name": True}

    # Dashboard preferences
    dashboard_environment: str | None = Field(
        None,
        alias="dashboardEnvironment",
        description="Preferred environment for dashboard (staging/production)",
    )

    # Pinned projects - shown first in project list and dashboard
    pinned_project_ids: list[str] | None = Field(
        None,
        alias="pinnedProjectIds",
        description="List of project IDs to pin at top of lists",
    )

    # Timezone preference
    # null = inherit from company, otherwise IANA timezone string
    timezone: str | None = Field(
        None,
        description="User timezone override (IANA format, e.g., 'Europe/Rome'). Null = use company default.",
    )

    # Onboarding dismiss (solo users can hide the checklist)
    onboarding_dismissed: bool | None = Field(
        None,
        alias="onboardingDismissed",
        description="Whether the user dismissed the onboarding checklist",
    )


class UpdatePreferencesRequest(BaseModel):
    """Request to update user preferences."""

    model_config = {"populate_by_name": True}

    preferences: UserPreferences = Field(..., description="User preferences to update")


class AcceptTermsRequest(BaseModel):
    """Request to accept current terms, privacy policy, and DPA."""

    model_config = {"populate_by_name": True}

    terms_version: str = Field(
        ...,
        alias="termsVersion",
        description="Terms of Service version being accepted",
    )
    privacy_version: str = Field(
        ...,
        alias="privacyVersion",
        description="Privacy Policy version being accepted",
    )
    dpa_version: str = Field(
        ...,
        alias="dpaVersion",
        description="Data Processing Agreement version being accepted",
    )


class AcceptTermsResponse(BaseModel):
    """Response after accepting terms."""

    model_config = {"populate_by_name": True}

    success: bool = Field(True)
    terms_version: str = Field(..., alias="termsVersion")
    privacy_version: str = Field(..., alias="privacyVersion")
    dpa_version: str = Field(..., alias="dpaVersion")
    accepted_at: str = Field(..., alias="acceptedAt")
    message: str = Field(default="Legal documents accepted successfully")


class PreferencesResponse(BaseModel):
    """Response with user preferences."""

    model_config = {"populate_by_name": True}

    preferences: UserPreferences = Field(..., description="Current user preferences")
    updated_at: str | None = Field(None, alias="updatedAt")


# ============================================================================
# GET /users/me - Get User Profile
# ============================================================================


@router.get("/users/me", response_model=UserProfileResponse)
async def get_user_profile(
    current_user: dict = Depends(get_current_user),
) -> UserProfileResponse:
    """
    Get current user's profile.

    Returns full user profile from DynamoDB including:
    - Personal info (name, email, avatar)
    - Role and permissions
    - Account status and timestamps

    Args:
        current_user: Current authenticated user

    Returns:
        User profile

    Raises:
        HTTPException 404: If user not found
    """
    try:
        cognito_user_id = current_user["user_id"]  # This is actually Cognito sub

        # Fetch user from DynamoDB using Cognito user ID (GSI1 lookup)
        user = user_repo.get_by_cognito_user_id(cognito_user_id)

        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found",
            )

        logger.info(f"Retrieved profile for user {user.user_id}")

        return UserProfileResponse(
            userId=user.user_id,
            cognitoUserId=user.cognito_user_id,
            companyId=user.company_id,
            email=user.email,
            fullName=user.full_name,
            avatarUrl=user.avatar_url,
            role=user.role.value,
            environmentAccess=user.environment_access,
            active=user.active,
            mfaEnabled=False,  # Would need to check Cognito for actual status
            createdAt=user.created_at,
            lastLoginAt=user.last_login_at,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get user profile: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve profile",
        )


# ============================================================================
# PATCH /users/me - Update User Profile
# ============================================================================


@router.patch("/users/me", response_model=UpdateProfileResponse)
async def update_user_profile(
    request: UpdateProfileRequest,
    http_request: Request,
    current_user: dict = Depends(get_current_user),
) -> UpdateProfileResponse:
    """
    Update current user's profile.

    Supports updating:
    - Full name
    - Avatar URL

    Args:
        request: Update request
        current_user: Current authenticated user

    Returns:
        Updated profile details

    Raises:
        HTTPException 404: If user not found
    """
    try:
        cognito_user_id = current_user["user_id"]  # This is actually Cognito sub

        # First, find the user by Cognito ID to get the actual Portal user_id
        user = user_repo.get_by_cognito_user_id(cognito_user_id)
        if not user:
            raise NotFoundError("User not found")

        # Update user in DynamoDB using the actual Portal IDs
        updated_user = user_repo.update_profile(
            company_id=user.company_id,
            user_id=user.user_id,
            full_name=request.full_name,
            avatar_url=request.avatar_url,
        )

        logger.info(f"Updated profile for user {user.user_id}")

        # Log settings_updated event for profile changes
        try:
            changes = {}
            if request.full_name is not None:
                changes["full_name"] = request.full_name
            if request.avatar_url is not None:
                changes["avatar_url"] = str(request.avatar_url) if request.avatar_url else None

            if changes:
                # Include IP address in audit event
                activity_service.log_settings_updated(
                    company_id=user.company_id,
                    user_id=user.user_id,
                    user_email=user.email,
                    setting_type="user_profile",
                    changes=changes,
                    ip_address=http_request.client.host if http_request.client else None,
                )
        except Exception as e:
            logger.warning(f"Failed to log profile update: {e}")

        return UpdateProfileResponse(
            userId=updated_user.user_id,
            fullName=updated_user.full_name,
            avatarUrl=updated_user.avatar_url,
            updatedAt=updated_user.updated_at or datetime.now(UTC).isoformat(),
            message="Profile updated successfully",
        )

    except NotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )
    except Exception as e:
        logger.error(f"Failed to update profile: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update profile",
        )


# ============================================================================
# POST /auth/change-password - Change Password
# ============================================================================


@router.post("/auth/change-password", response_model=ChangePasswordResponse)
async def change_password(
    request: ChangePasswordRequest,
    current_user: dict = Depends(get_current_user),
) -> ChangePasswordResponse:
    """
    Change current user's password.

    Uses AWS Cognito to change the password.
    Requires current password for verification.

    Args:
        request: Password change request
        current_user: Current authenticated user

    Returns:
        Success response

    Raises:
        HTTPException 400: If current password is incorrect
        HTTPException 400: If new password doesn't meet requirements
    """
    try:
        # Get user's email for authentication
        user_email = current_user.get("email")
        cognito_user_id = current_user.get("user_id")

        if not user_email or not cognito_user_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unable to identify user",
            )

        # Step 1: Verify current password by attempting authentication
        try:
            cognito_client.admin_initiate_auth(
                UserPoolId=settings.cognito_user_pool_id,
                ClientId=settings.cognito_client_id,
                AuthFlow="ADMIN_USER_PASSWORD_AUTH",
                AuthParameters={
                    "USERNAME": user_email,
                    "PASSWORD": request.current_password,
                },
            )
        except ClientError as e:
            error_code = e.response.get("Error", {}).get("Code", "")
            if error_code in ["NotAuthorizedException", "UserNotFoundException"]:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Current password is incorrect",
                )
            else:
                logger.error(f"Cognito auth error: {error_code}")
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Failed to verify current password",
                )

        # Step 2: Set the new password (current password verified)
        try:
            cognito_client.admin_set_user_password(
                UserPoolId=settings.cognito_user_pool_id,
                Username=cognito_user_id,
                Password=request.new_password,
                Permanent=True,
            )
        except ClientError as e:
            error_code = e.response.get("Error", {}).get("Code", "")
            error_message = e.response.get("Error", {}).get("Message", "")

            if error_code == "InvalidPasswordException":
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="New password does not meet requirements. Must be at least 8 characters with uppercase, lowercase, number, and symbol.",
                )
            else:
                logger.error(f"Cognito error changing password: {error_code} - {error_message}")
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Failed to change password",
                )

        logger.info(f"Password changed for user {current_user['user_id']}")

        # Step 3: Send password change confirmation email (security best practice)
        try:
            from portal.backend.src.services.email_service import send_password_change_notification
            await send_password_change_notification(user_email)
        except Exception as email_error:
            # Don't fail the password change if email fails - just log it
            logger.warning(f"Failed to send password change notification email: {email_error}")

        # Step 4: Log password change activity
        try:
            activity_service.log_password_changed(
                company_id=current_user["company_id"],
                user_id=current_user["user_id"],
                user_email=user_email,
            )
        except Exception as e:
            logger.warning(f"Failed to log password change activity: {e}")

        return ChangePasswordResponse(
            success=True,
            message="Password changed successfully. A confirmation email has been sent.",
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to change password: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to change password",
        )


# ============================================================================
# GET /users/me/preferences - Get User Preferences
# ============================================================================


@router.get("/users/me/preferences", response_model=PreferencesResponse)
async def get_user_preferences(
    current_user: dict = Depends(get_current_user),
) -> PreferencesResponse:
    """
    Get current user's preferences.

    Returns preferences stored in user profile including:
    - Dashboard environment preference
    - Future: theme, timezone, notification settings

    Args:
        current_user: Current authenticated user

    Returns:
        User preferences

    Raises:
        HTTPException 404: If user not found
    """
    try:
        cognito_user_id = current_user["user_id"]

        # Fetch user from DynamoDB
        user = user_repo.get_by_cognito_user_id(cognito_user_id)

        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found",
            )

        # Parse preferences from user model
        prefs = user.preferences or {}

        return PreferencesResponse(
            preferences=UserPreferences(
                dashboardEnvironment=prefs.get("dashboardEnvironment"),
                pinnedProjectIds=prefs.get("pinnedProjectIds"),
                timezone=prefs.get("timezone"),
                onboardingDismissed=prefs.get("onboardingDismissed"),
            ),
            updatedAt=user.updated_at,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to get user preferences: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve preferences",
        )


# ============================================================================
# PUT /users/me/preferences - Update User Preferences
# ============================================================================


@router.put("/users/me/preferences", response_model=PreferencesResponse)
async def update_user_preferences(
    request: UpdatePreferencesRequest,
    http_request: Request,
    current_user: dict = Depends(get_current_user),
) -> PreferencesResponse:
    """
    Update current user's preferences.

    Merges new preferences with existing ones (partial update).

    Args:
        request: Preferences update request
        current_user: Current authenticated user

    Returns:
        Updated preferences

    Raises:
        HTTPException 404: If user not found
        HTTPException 400: If invalid preference value
    """
    try:
        cognito_user_id = current_user["user_id"]

        # Fetch user from DynamoDB
        user = user_repo.get_by_cognito_user_id(cognito_user_id)

        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found",
            )

        # Validate dashboard environment if provided
        new_prefs = request.preferences
        if new_prefs.dashboard_environment:
            valid_envs = {"staging", "production"}
            if new_prefs.dashboard_environment not in valid_envs:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid environment: {new_prefs.dashboard_environment}. Must be one of {valid_envs}",
                )

            # Validate user has access to this environment
            user_envs = set(current_user.get("environment_access", []))
            is_admin = current_user.get("role") == "admin"
            if not is_admin and new_prefs.dashboard_environment not in user_envs:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"You don't have access to {new_prefs.dashboard_environment} environment",
                )

        # Validate timezone if provided (basic IANA format check)
        if new_prefs.timezone:
            # Check it looks like a valid IANA timezone (e.g., "Europe/Rome", "America/New_York")
            import zoneinfo

            try:
                zoneinfo.ZoneInfo(new_prefs.timezone)
            except (KeyError, zoneinfo.ZoneInfoNotFoundError):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid timezone: {new_prefs.timezone}. Must be a valid IANA timezone (e.g., 'Europe/Rome').",
                )

        # Merge with existing preferences
        existing_prefs = user.preferences or {}
        updated_prefs = {**existing_prefs}

        # Update only fields that were provided (allow None to clear values)
        if new_prefs.dashboard_environment is not None:
            updated_prefs["dashboardEnvironment"] = new_prefs.dashboard_environment
        if new_prefs.timezone is not None:
            updated_prefs["timezone"] = new_prefs.timezone
        if new_prefs.pinned_project_ids is not None:
            updated_prefs["pinnedProjectIds"] = new_prefs.pinned_project_ids
        if new_prefs.onboarding_dismissed is not None:
            updated_prefs["onboardingDismissed"] = new_prefs.onboarding_dismissed

        # Update in DynamoDB
        updated_user = user_repo.update_profile(
            company_id=user.company_id,
            user_id=user.user_id,
            preferences=updated_prefs,
        )

        logger.info(f"Updated preferences for user {user.user_id}")

        # Log settings_updated event for user preferences
        try:
            changes = {}
            if new_prefs.dashboard_environment is not None:
                changes["dashboardEnvironment"] = new_prefs.dashboard_environment
            if new_prefs.timezone is not None:
                changes["timezone"] = new_prefs.timezone
            if new_prefs.pinned_project_ids is not None:
                changes["pinnedProjectIds"] = new_prefs.pinned_project_ids
            if new_prefs.onboarding_dismissed is not None:
                changes["onboardingDismissed"] = new_prefs.onboarding_dismissed

            if changes:
                # Include IP address in audit event
                activity_service.log_settings_updated(
                    company_id=user.company_id,
                    user_id=user.user_id,
                    user_email=user.email,
                    setting_type="user_preferences",
                    changes=changes,
                    ip_address=http_request.client.host if http_request.client else None,
                )
        except Exception as e:
            logger.warning(f"Failed to log preferences update: {e}")

        return PreferencesResponse(
            preferences=UserPreferences(
                dashboardEnvironment=updated_prefs.get("dashboardEnvironment"),
                pinnedProjectIds=updated_prefs.get("pinnedProjectIds"),
                timezone=updated_prefs.get("timezone"),
                onboardingDismissed=updated_prefs.get("onboardingDismissed"),
            ),
            updatedAt=updated_user.updated_at,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to update preferences: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update preferences",
        )


# ============================================================================
# POST /users/me/accept-terms - Accept Terms and Privacy Policy
# ============================================================================


@router.post("/users/me/accept-terms", response_model=AcceptTermsResponse)
async def accept_terms(
    request: AcceptTermsRequest,
    http_request: Request,
    current_user: dict = Depends(get_current_user),
) -> AcceptTermsResponse:
    """
    Accept current Terms of Service and Privacy Policy.

    Required when user's accepted version is outdated.
    Frontend should block access until user re-accepts.

    Args:
        request: Terms acceptance request with versions
        current_user: Current authenticated user

    Returns:
        Success response with acceptance timestamp

    Raises:
        HTTPException 400: If versions don't match current versions
        HTTPException 404: If user not found
    """
    try:
        cognito_user_id = current_user["user_id"]

        # Fetch user from DynamoDB
        user = user_repo.get_by_cognito_user_id(cognito_user_id)

        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found",
            )

        # Validate versions match current versions
        if request.terms_version != settings.current_terms_version:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid terms version. Current version is {settings.current_terms_version}",
            )

        if request.privacy_version != settings.current_privacy_version:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid privacy version. Current version is {settings.current_privacy_version}",
            )

        if request.dpa_version != settings.current_dpa_version:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid DPA version. Current version is {settings.current_dpa_version}",
            )

        # Update user with new acceptance
        now = datetime.now(UTC).isoformat()
        updated_user = user_repo.update_terms_acceptance(
            company_id=user.company_id,
            user_id=user.user_id,
            terms_version=request.terms_version,
            privacy_version=request.privacy_version,
            dpa_version=request.dpa_version,
            accepted_at=now,
        )

        logger.info(
            f"User {user.user_id} accepted terms v{request.terms_version}, privacy v{request.privacy_version}, DPA v{request.dpa_version}"
        )

        # Log activity
        try:
            activity_service.log_settings_updated(
                company_id=user.company_id,
                user_id=user.user_id,
                user_email=user.email,
                setting_type="terms_acceptance",
                changes={
                    "termsVersion": request.terms_version,
                    "privacyVersion": request.privacy_version,
                    "dpaVersion": request.dpa_version,
                },
                ip_address=http_request.client.host if http_request.client else None,
            )
        except Exception as e:
            logger.warning(f"Failed to log terms acceptance: {e}")

        return AcceptTermsResponse(
            success=True,
            termsVersion=request.terms_version,
            privacyVersion=request.privacy_version,
            dpaVersion=request.dpa_version,
            acceptedAt=now,
            message="Legal documents accepted successfully",
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to accept terms: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to accept terms",
        )
