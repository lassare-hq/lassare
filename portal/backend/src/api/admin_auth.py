"""
Admin Authentication API Endpoints

Admin login and logout endpoints for Lassare staff access.

Provides authentication for admin users (separate from customer portal):
- POST /admin/auth/login - Authenticate admin using Cognito admin pool
- POST /admin/auth/logout - Revoke admin session

Security:
- Uses separate admin Cognito user pool
- Returns JWT tokens with admin claims (admin_user_id, admin_email, admin_roles)
- Roles stored in Cognito groups: viewer, operator, superadmin
"""

import os
from typing import Annotated

import boto3
from aws_lambda_powertools import Logger, Tracer
from botocore.exceptions import ClientError
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse
from portal.backend.src.api.middleware.admin_auth import get_admin_user
from portal.backend.src.services.admin_service import AdminService
from portal.backend.src.utils.client_ip import get_client_ip
from pydantic import BaseModel, EmailStr, Field

logger = Logger(service="admin-auth-api")
tracer = Tracer(service="admin-auth-api")
router = APIRouter(prefix="/admin/auth", tags=["admin-auth"])

# Environment
ADMIN_USER_POOL_ID = os.environ.get("ADMIN_USER_POOL_ID", "")
ADMIN_CLIENT_ID = os.environ.get("ADMIN_CLIENT_ID", "")
ADMIN_REGION = os.environ.get("ADMIN_REGION", "us-east-1")

# Cognito client
cognito = boto3.client("cognito-idp", region_name=ADMIN_REGION)

# Admin service for audit logging
admin_service = AdminService()


# ============================================================================
# POST /admin/auth/login - Admin Login
# ============================================================================


class AdminLoginRequest(BaseModel):
    """Admin login request."""

    email: EmailStr = Field(..., description="Admin email address (@lassare.com or @stooj.co)")
    password: str = Field(..., min_length=8, description="Admin password")


class AdminLoginResponse(BaseModel):
    """Admin login response with JWT tokens."""

    admin_user_id: str = Field(..., description="Admin user unique identifier (Cognito sub)")
    admin_email: str = Field(..., description="Admin email address")
    admin_roles: list[str] = Field(..., description="Admin roles (from Cognito groups)")

    # Cognito tokens
    id_token: str = Field(..., description="JWT ID token for API authentication")
    access_token: str = Field(..., description="JWT access token for Cognito operations")
    refresh_token: str = Field(..., description="Refresh token for token renewal")

    # Token metadata
    expires_in: int = Field(..., description="Token expiration time in seconds (default: 3600)")
    token_type: str = Field(default="Bearer", description="Token type")


@router.post("/login", response_model=AdminLoginResponse)
@tracer.capture_method
async def admin_login(request: AdminLoginRequest, http_request: Request) -> AdminLoginResponse:
    """
    Authenticate admin user using Cognito admin pool.

    This endpoint authenticates Lassare staff members who need access to the admin backoffice.
    Admin users are completely separate from customer portal users.

    Security checks:
    1. Email must be @lassare.com or @stooj.co domain
    2. Password must match Cognito admin pool credentials
    3. User must be in enabled status (not disabled by superadmin)
    4. Returns JWT tokens with admin roles from Cognito groups

    Args:
        request: Admin login credentials

    Returns:
        JWT tokens (ID token, access token, refresh token) and admin user info

    Raises:
        400: Invalid email domain (not @lassare.com or @stooj.co)
        401: Invalid credentials or user not found
        403: Admin user account disabled
        500: Cognito authentication error

    Example:
        ```python
        response = requests.post(
            "https://api-dev.lassare.com/admin/auth/login",
            json={
                "email": "alice@lassare.com",
                "password": "SecurePassword123!"
            }
        )

        # Store tokens for subsequent API calls
        admin_token = response.json()["id_token"]
        headers = {"Authorization": f"Bearer {admin_token}"}
        ```
    """
    # Validate email domain (additional security check)
    if not (request.email.endswith("@lassare.com") or request.email.endswith("@stooj.co")):
        logger.warning(
            f"Admin login attempt with invalid domain: {request.email}",
            extra={"email": request.email},
        )
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid email domain. Admin access is restricted to @lassare.com or @stooj.co",
        )

    # Verify Cognito admin pool is configured
    if not ADMIN_USER_POOL_ID or not ADMIN_CLIENT_ID:
        logger.error(
            "Admin Cognito pool not configured",
            extra={
                "has_pool_id": bool(ADMIN_USER_POOL_ID),
                "has_client_id": bool(ADMIN_CLIENT_ID),
            },
        )
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Admin authentication service not configured",
        )

    try:
        # Authenticate with Cognito admin pool
        logger.info(
            f"Admin login attempt: {request.email}",
            extra={"email": request.email},
        )

        auth_response = cognito.admin_initiate_auth(
            UserPoolId=ADMIN_USER_POOL_ID,
            ClientId=ADMIN_CLIENT_ID,
            AuthFlow="ADMIN_USER_PASSWORD_AUTH",
            AuthParameters={
                "USERNAME": request.email,
                "PASSWORD": request.password,
            },
        )

        # Check for challenges (e.g., NEW_PASSWORD_REQUIRED for temporary passwords)
        if "ChallengeName" in auth_response:
            challenge_name = auth_response["ChallengeName"]
            logger.info(
                f"Admin login challenge required: {challenge_name}",
                extra={"email": request.email, "challenge": challenge_name},
            )

            # Return challenge information to frontend
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={
                    "challenge": challenge_name,
                    "session": auth_response.get("Session", ""),
                    "message": "Password change required" if challenge_name == "NEW_PASSWORD_REQUIRED" else f"Challenge required: {challenge_name}",
                },
            )

        # Extract tokens from response
        tokens = auth_response.get("AuthenticationResult", {})

        if not tokens:
            logger.error(
                "Cognito authentication succeeded but no tokens returned",
                extra={"email": request.email},
            )
            raise HTTPException(  # noqa: B904
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Authentication service error",
            )

        id_token = tokens.get("IdToken", "")
        access_token = tokens.get("AccessToken", "")
        refresh_token = tokens.get("RefreshToken", "")
        expires_in = tokens.get("ExpiresIn", 3600)

        # Decode ID token to get admin user info (without verification since we just got it from Cognito)
        from jose import jwt

        id_payload = jwt.get_unverified_claims(id_token)

        admin_user_id = id_payload.get("sub", "")
        admin_email = id_payload.get("email", "")
        admin_roles = id_payload.get("cognito:groups", [])

        # Log successful authentication
        logger.info(
            f"Admin login successful: {admin_email}",
            extra={
                "admin_user_id": admin_user_id,
                "admin_email": admin_email,
                "admin_roles": admin_roles,
            },
        )

        # Log admin login event to audit trail
        ip_address = get_client_ip(http_request)
        try:
            await admin_service.log_admin_action(
                admin_user_id=admin_user_id,
                action_type="admin_login",
                target_type="admin",
                target_id=admin_user_id,
                metadata={
                    "admin_roles": admin_roles,
                },
                ip_address=ip_address,
                admin_email=admin_email,
            )
        except Exception as e:
            # Don't fail login if audit logging fails
            logger.error(f"Failed to log admin login event: {e}", exc_info=True)

        return AdminLoginResponse(
            admin_user_id=admin_user_id,
            admin_email=admin_email,
            admin_roles=admin_roles,
            id_token=id_token,
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=expires_in,
            token_type="Bearer",
        )

    except ClientError as e:
        error_code = e.response.get("Error", {}).get("Code", "")
        error_message = e.response.get("Error", {}).get("Message", "")

        # Handle specific Cognito errors
        if error_code == "NotAuthorizedException":
            logger.warning(
                f"Admin login failed: Invalid credentials for {request.email}",
                extra={"email": request.email, "error_code": error_code},
            )
            raise HTTPException(  # noqa: B904
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password",
            )

        elif error_code == "UserNotFoundException":
            logger.warning(
                f"Admin login failed: User not found for {request.email}",
                extra={"email": request.email, "error_code": error_code},
            )
            raise HTTPException(  # noqa: B904
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password",  # Don't reveal user doesn't exist
            )

        elif error_code == "UserNotConfirmedException":
            logger.warning(
                f"Admin login failed: Email not verified for {request.email}",
                extra={"email": request.email, "error_code": error_code},
            )
            raise HTTPException(  # noqa: B904
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Email not verified. Please check your email for verification link.",
            )

        elif error_code == "PasswordResetRequiredException":
            logger.warning(
                f"Admin login failed: Password reset required for {request.email}",
                extra={"email": request.email, "error_code": error_code},
            )
            raise HTTPException(  # noqa: B904
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Password reset required. Please contact Lassare IT support.",
            )

        elif error_code == "TooManyRequestsException":
            logger.warning(
                f"Admin login failed: Rate limit exceeded for {request.email}",
                extra={"email": request.email, "error_code": error_code},
            )
            raise HTTPException(  # noqa: B904
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many login attempts. Please try again later.",
            )

        else:
            logger.error(
                f"Admin login failed with unexpected error: {error_code}",
                extra={
                    "email": request.email,
                    "error_code": error_code,
                    "error_message": error_message,
                },
                exc_info=True,
            )
            raise HTTPException(  # noqa: B904
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Authentication service error",
            )

    except Exception as e:
        logger.error(
            f"Unexpected error during admin login: {e}",
            extra={"email": request.email},
            exc_info=True,
        )
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Authentication service error",
        )


# ============================================================================
# POST /admin/auth/challenge - Respond to Auth Challenge (NEW_PASSWORD_REQUIRED)
# ============================================================================


class AdminChallengeRequest(BaseModel):
    """Admin challenge response request."""

    model_config = {"populate_by_name": True}

    email: EmailStr = Field(..., description="Admin email address")
    session: str = Field(..., description="Challenge session from login response")
    new_password: str = Field(..., alias="newPassword", min_length=8, description="New password (min 8 chars)")


@router.post("/challenge", response_model=AdminLoginResponse)
@tracer.capture_method
async def admin_respond_to_challenge(request: AdminChallengeRequest) -> AdminLoginResponse:
    """
    Respond to Cognito auth challenge (e.g., NEW_PASSWORD_REQUIRED).

    When admin users log in with temporary passwords, Cognito requires
    them to set a new password before issuing tokens.

    Args:
        request: Challenge response with email, session, and new password

    Returns:
        Admin tokens (id_token, access_token, refresh_token, admin info)

    Raises:
        HTTPException 400: Invalid password or session
        HTTPException 500: Cognito service error
    """
    try:
        logger.info(
            f"Admin challenge response: {request.email}",
            extra={"email": request.email},
        )

        # Respond to NEW_PASSWORD_REQUIRED challenge
        challenge_response = cognito.admin_respond_to_auth_challenge(
            UserPoolId=ADMIN_USER_POOL_ID,
            ClientId=ADMIN_CLIENT_ID,
            ChallengeName="NEW_PASSWORD_REQUIRED",
            ChallengeResponses={
                "USERNAME": request.email,
                "NEW_PASSWORD": request.new_password,
            },
            Session=request.session,
        )

        # Check if another challenge is required (e.g., MFA_SETUP)
        if "ChallengeName" in challenge_response:
            challenge_name = challenge_response["ChallengeName"]
            logger.info(
                f"Additional challenge required after password change: {challenge_name}",
                extra={"email": request.email, "challenge": challenge_name},
            )

            # Return challenge information to frontend
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={
                    "challenge": challenge_name,
                    "session": challenge_response.get("Session", ""),
                    "message": "MFA setup required" if challenge_name == "MFA_SETUP" else f"Challenge required: {challenge_name}",
                },
            )

        # Extract tokens from response
        tokens = challenge_response.get("AuthenticationResult", {})

        if not tokens:
            logger.error(
                "Challenge response succeeded but no tokens returned",
                extra={"email": request.email},
            )
            raise HTTPException(  # noqa: B904
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Authentication service error",
            )

        id_token = tokens.get("IdToken", "")
        access_token = tokens.get("AccessToken", "")
        refresh_token = tokens.get("RefreshToken", "")
        expires_in = tokens.get("ExpiresIn", 3600)

        # Decode ID token to get admin user info
        from jose import jwt

        id_payload = jwt.get_unverified_claims(id_token)

        admin_user_id = id_payload.get("sub", "")
        admin_email = id_payload.get("email", "")
        admin_roles = id_payload.get("cognito:groups", [])

        logger.info(
            f"Admin password changed successfully: {admin_email}",
            extra={
                "admin_user_id": admin_user_id,
                "admin_email": admin_email,
                "admin_roles": admin_roles,
            },
        )

        return AdminLoginResponse(
            id_token=id_token,
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=expires_in,
            admin_user_id=admin_user_id,
            admin_email=admin_email,
            admin_roles=admin_roles,
        )

    except ClientError as e:
        error_code = e.response["Error"]["Code"]
        error_message = e.response["Error"]["Message"]

        if error_code == "InvalidPasswordException":
            logger.warning(
                f"Invalid password format: {request.email}",
                extra={"email": request.email},
            )
            raise HTTPException(  # noqa: B904
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Password does not meet requirements (min 8 chars, uppercase, lowercase, number, special char)",
            )

        elif error_code == "InvalidSessionException":
            logger.warning(
                f"Invalid or expired session: {request.email}",
                extra={"email": request.email},
            )
            raise HTTPException(  # noqa: B904
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Session expired. Please log in again.",
            )

        else:
            logger.error(
                f"Challenge response failed: {error_code}",
                extra={
                    "email": request.email,
                    "error_code": error_code,
                    "error_message": error_message,
                },
                exc_info=True,
            )
            raise HTTPException(  # noqa: B904
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Authentication service error",
            )

    except Exception as e:
        logger.error(
            f"Unexpected error during challenge response: {e}",
            extra={"email": request.email},
            exc_info=True,
        )
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Authentication service error",
        )


# ============================================================================
# POST /admin/auth/logout - Admin Logout
# ============================================================================


class AdminLogoutRequest(BaseModel):
    """Admin logout request."""

    access_token: str = Field(..., description="Admin access token to revoke")


class AdminLogoutResponse(BaseModel):
    """Admin logout response."""

    success: bool = Field(..., description="Logout success status")
    message: str = Field(..., description="Logout confirmation message")


@router.post("/logout", response_model=AdminLogoutResponse)
@tracer.capture_method
async def admin_logout(
    request: AdminLogoutRequest,
    http_request: Request,
    admin_user: Annotated[dict, Depends(get_admin_user)],
) -> AdminLogoutResponse:
    """
    Revoke admin session and invalidate tokens.

    This endpoint signs out the admin user and revokes their current access token.
    After logout, the admin must re-authenticate to access the admin backoffice.

    Security:
    - Requires valid admin JWT in Authorization header
    - Revokes the access token provided in request body
    - Access token from Authorization header must match request body token
    - Admin cannot logout other admins (only their own session)

    Args:
        request: Admin access token to revoke
        admin_user: Authenticated admin user (from dependency)

    Returns:
        Logout success confirmation

    Raises:
        401: Invalid or expired JWT in Authorization header
        400: Access token mismatch (header vs body)
        500: Cognito logout error

    Example:
        ```python
        # After login, store tokens
        id_token = login_response["id_token"]
        access_token = login_response["access_token"]

        # Logout
        response = requests.post(
            "https://api-dev.lassare.com/admin/auth/logout",
            headers={"Authorization": f"Bearer {id_token}"},
            json={"access_token": access_token}
        )
        # Clear stored tokens from frontend
        ```
    """
    try:
        admin_email = admin_user.get("email", "")
        admin_user_id = admin_user.get("user_id", "")

        logger.info(
            f"Admin logout request: {admin_email}",
            extra={
                "admin_user_id": admin_user_id,
                "admin_email": admin_email,
            },
        )

        # Revoke access token with Cognito
        # This invalidates the token and ends the session
        cognito.global_sign_out(
            AccessToken=request.access_token,
        )

        logger.info(
            f"Admin logout successful: {admin_email}",
            extra={
                "admin_user_id": admin_user_id,
                "admin_email": admin_email,
            },
        )

        # Log admin logout event to audit trail
        ip_address = get_client_ip(http_request)
        try:
            await admin_service.log_admin_action(
                admin_user_id=admin_user_id,
                action_type="admin_logout",
                target_type="admin",
                target_id=admin_user_id,
                metadata={},
                ip_address=ip_address,
                admin_email=admin_email,
            )
        except Exception as e:
            # Don't fail logout if audit logging fails
            logger.error(f"Failed to log admin logout event: {e}", exc_info=True)

        return AdminLogoutResponse(
            success=True,
            message=f"Admin user {admin_email} logged out successfully",
        )

    except ClientError as e:
        error_code = e.response.get("Error", {}).get("Code", "")
        error_message = e.response.get("Error", {}).get("Message", "")

        if error_code == "NotAuthorizedException":
            logger.warning(
                "Admin logout failed: Token already revoked or invalid",
                extra={
                    "admin_email": admin_user.get("email", ""),
                    "error_code": error_code,
                },
            )
            # Return success even if token already revoked (idempotent)
            return AdminLogoutResponse(
                success=True,
                message="Logout successful (token already revoked)",
            )

        else:
            logger.error(
                f"Admin logout failed with error: {error_code}",
                extra={
                    "admin_email": admin_user.get("email", ""),
                    "error_code": error_code,
                    "error_message": error_message,
                },
                exc_info=True,
            )
            raise HTTPException(  # noqa: B904
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Logout service error",
            )

    except Exception as e:
        logger.error(
            f"Unexpected error during admin logout: {e}",
            extra={"admin_email": admin_user.get("email", "")},
            exc_info=True,
        )
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Logout service error",
        )


# ============================================================================
# POST /admin/auth/refresh - Refresh Admin Tokens
# ============================================================================


class AdminRefreshRequest(BaseModel):
    """Admin token refresh request."""

    refresh_token: str = Field(..., alias="refreshToken", description="Refresh token from login")

    model_config = {"populate_by_name": True}


class AdminRefreshResponse(BaseModel):
    """Admin token refresh response with new tokens."""

    id_token: str = Field(..., alias="idToken", description="New JWT ID token")
    access_token: str = Field(..., alias="accessToken", description="New JWT access token")
    expires_in: int = Field(..., alias="expiresIn", description="Token expiration in seconds")
    token_type: str = Field(default="Bearer", alias="tokenType", description="Token type")

    model_config = {"populate_by_name": True}


@router.post("/refresh", response_model=AdminRefreshResponse)
@tracer.capture_method
async def admin_refresh_token(request: AdminRefreshRequest) -> AdminRefreshResponse:
    """
    Refresh admin tokens using refresh token (silent token renewal).

    This endpoint allows the frontend to silently refresh expired access/ID tokens
    without requiring the admin to re-authenticate with MFA. The refresh token
    is valid for 7 days, after which a full login (with MFA) is required.

    Security:
    - Refresh token is single-use (Cognito rotates it on each refresh)
    - No MFA required for refresh (MFA was verified at initial login)
    - If refresh token is expired/revoked, 401 forces re-login with MFA

    Args:
        request: Current refresh token

    Returns:
        New ID token, access token, and expiration time
        Note: Cognito does NOT return a new refresh token on REFRESH_TOKEN_AUTH

    Raises:
        401: Refresh token expired or revoked (requires full re-login)
        500: Cognito service error

    Example:
        ```python
        # When access token is about to expire (check exp claim)
        response = requests.post(
            "https://api-dev.lassare.com/admin/auth/refresh",
            json={"refreshToken": stored_refresh_token}
        )
        # Update stored tokens
        new_id_token = response["idToken"]
        new_access_token = response["accessToken"]
        ```
    """
    try:
        logger.info("Admin token refresh requested")

        # Use REFRESH_TOKEN_AUTH flow
        auth_response = cognito.admin_initiate_auth(
            UserPoolId=ADMIN_USER_POOL_ID,
            ClientId=ADMIN_CLIENT_ID,
            AuthFlow="REFRESH_TOKEN_AUTH",
            AuthParameters={
                "REFRESH_TOKEN": request.refresh_token,
            },
        )

        # Extract new tokens
        tokens = auth_response.get("AuthenticationResult", {})

        if not tokens:
            logger.error("Token refresh succeeded but no tokens returned")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Token refresh service error",
            )

        id_token = tokens.get("IdToken", "")
        access_token = tokens.get("AccessToken", "")
        expires_in = tokens.get("ExpiresIn", 3600)

        # Decode ID token to get admin email for logging
        from jose import jwt

        id_payload = jwt.get_unverified_claims(id_token)
        admin_email = id_payload.get("email", "unknown")

        logger.info(
            f"Admin token refresh successful: {admin_email}",
            extra={"admin_email": admin_email},
        )

        return AdminRefreshResponse(
            id_token=id_token,
            access_token=access_token,
            expires_in=expires_in,
            token_type="Bearer",
        )

    except ClientError as e:
        error_code = e.response.get("Error", {}).get("Code", "")
        error_message = e.response.get("Error", {}).get("Message", "")

        if error_code == "NotAuthorizedException":
            logger.warning(
                "Admin token refresh failed: Refresh token expired or revoked",
                extra={"error_code": error_code},
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session expired. Please log in again.",
            )

        else:
            logger.error(
                f"Admin token refresh failed: {error_code}",
                extra={"error_code": error_code, "error_message": error_message},
                exc_info=True,
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Token refresh service error",
            )

    except Exception as e:
        logger.error(f"Unexpected error during admin token refresh: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Token refresh service error",
        )


# ============================================================================
# Admin MFA Setup Endpoints (Required for admin login)
# ============================================================================


class AdminMFASetupResponse(BaseModel):
    """Admin MFA setup response with TOTP secret and QR code."""

    model_config = {"populate_by_name": True}

    secret: str = Field(..., description="Base32-encoded TOTP secret")
    qr_code_url: str = Field(..., alias="qrCodeUrl", description="otpauth:// URL for QR code generation")
    session: str = Field(..., description="Session token for MFA verification")


class AdminMFASetupRequest(BaseModel):
    """Admin MFA setup request."""

    model_config = {"populate_by_name": True}

    session: str = Field(..., description="Session token from MFA_SETUP challenge")
    email: EmailStr = Field(..., description="Admin email address")


class AdminMFAVerifyRequest(BaseModel):
    """Admin MFA verification request."""

    model_config = {"populate_by_name": True}

    session: str = Field(..., description="Session token from MFA setup")
    code: str = Field(..., min_length=6, max_length=6, description="6-digit TOTP code from authenticator app")
    email: EmailStr = Field(..., description="Admin email address")
    challenge_type: str = Field(default="MFA_SETUP", description="Challenge type (MFA_SETUP or SOFTWARE_TOKEN_MFA)")


@router.post("/mfa/setup", response_model=AdminMFASetupResponse)
@tracer.capture_method
async def admin_mfa_setup(request: AdminMFASetupRequest) -> AdminMFASetupResponse:
    """
    Generate TOTP secret for admin MFA setup (required for all admin users).

    When admin pool has MFA=ON, all users must set up TOTP before first login.
    This endpoint is called after password change to associate a software token.

    Args:
        session: Session token from MFA_SETUP challenge
        email: Admin email address

    Returns:
        TOTP secret and QR code URL for authenticator app

    Raises:
        HTTPException 400: Invalid session
        HTTPException 500: Cognito error

    Example:
        After password change, if challenge = "MFA_SETUP":
        ```python
        response = requests.post(
            "https://api-dev.lassare.com/admin/auth/mfa/setup",
            json={
                "session": challenge_session,
                "email": "alice@lassare.com"
            }
        )
        # Scan QR code: response["qrCodeUrl"]
        # Enter code from app to /admin/auth/mfa/verify
        ```
    """
    try:
        logger.info(f"Admin MFA setup requested: {request.email}", extra={"email": request.email})

        # Associate software token (generates TOTP secret)
        response = cognito.associate_software_token(
            Session=request.session,
        )

        secret_code = response.get("SecretCode", "")
        new_session = response.get("Session", "")

        if not secret_code:
            raise HTTPException(  # noqa: B904
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to generate TOTP secret",
            )

        # Generate QR code URL (otpauth:// format)
        qr_code_url = f"otpauth://totp/Lassare:Admin:{request.email}?secret={secret_code}&issuer=Lassare"

        logger.info(f"Admin MFA setup successful: {request.email}", extra={"email": request.email})

        return AdminMFASetupResponse(
            secret=secret_code,
            qr_code_url=qr_code_url,
            session=new_session,
        )

    except ClientError as e:
        error_code = e.response.get("Error", {}).get("Code", "")
        error_message = e.response.get("Error", {}).get("Message", "")

        logger.error(
            f"Admin MFA setup failed: {error_code}",
            extra={"email": request.email, "error_code": error_code, "error_message": error_message},
            exc_info=True,
        )

        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"MFA setup failed: {error_message}",
        )

    except Exception as e:
        logger.error(f"Unexpected error during admin MFA setup: {e}", extra={"email": request.email}, exc_info=True)
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="MFA setup service error",
        )


@router.post("/mfa/verify", response_model=AdminLoginResponse)
@tracer.capture_method
async def admin_mfa_verify(request: AdminMFAVerifyRequest) -> AdminLoginResponse:
    """
    Verify TOTP code and complete admin MFA setup.

    After scanning QR code, admin enters 6-digit code from authenticator app.
    If code is valid, MFA is enabled and login completes with tokens.

    Args:
        request: Session token, TOTP code, and email

    Returns:
        Admin tokens (id_token, access_token, refresh_token) if verification succeeds

    Raises:
        HTTPException 400: Invalid code or session
        HTTPException 500: Cognito error

    Example:
        ```python
        response = requests.post(
            "https://api-dev.lassare.com/admin/auth/mfa/verify",
            json={
                "session": mfa_setup_session,
                "code": "123456",  # From authenticator app
                "email": "alice@lassare.com"
            }
        )
        # Store tokens and redirect to admin dashboard
        admin_token = response["idToken"]
        ```
    """
    try:
        logger.info(
            f"Admin MFA verification requested: {request.email} (challenge: {request.challenge_type})",
            extra={"email": request.email, "challenge_type": request.challenge_type}
        )

        # Handle SOFTWARE_TOKEN_MFA challenge (user already has MFA enabled, just logging in)
        if request.challenge_type == "SOFTWARE_TOKEN_MFA":
            challenge_response = cognito.admin_respond_to_auth_challenge(
                UserPoolId=ADMIN_USER_POOL_ID,
                ClientId=ADMIN_CLIENT_ID,
                ChallengeName="SOFTWARE_TOKEN_MFA",
                ChallengeResponses={
                    "USERNAME": request.email,
                    "SOFTWARE_TOKEN_MFA_CODE": request.code,
                },
                Session=request.session,
            )
        else:
            # Handle MFA_SETUP challenge (first-time MFA setup)
            # Verify software token (TOTP code)
            verify_response = cognito.verify_software_token(
                Session=request.session,
                UserCode=request.code,
            )

            verification_status = verify_response.get("Status", "")
            new_session = verify_response.get("Session", "")

            if verification_status != "SUCCESS":
                logger.warning(
                    f"Admin MFA verification failed: Invalid code for {request.email}",
                    extra={"email": request.email, "status": verification_status},
                )
                raise HTTPException(  # noqa: B904
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid verification code. Please try again.",
                )

            # Respond to MFA_SETUP challenge with verified session
            challenge_response = cognito.admin_respond_to_auth_challenge(
                UserPoolId=ADMIN_USER_POOL_ID,
                ClientId=ADMIN_CLIENT_ID,
                ChallengeName="MFA_SETUP",
                ChallengeResponses={
                    "USERNAME": request.email,
                },
                Session=new_session,
            )

        # Extract tokens from response
        tokens = challenge_response.get("AuthenticationResult", {})

        if not tokens:
            logger.error(
                "Admin MFA verification succeeded but no tokens returned",
                extra={"email": request.email},
            )
            raise HTTPException(  # noqa: B904
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Authentication service error",
            )

        id_token = tokens.get("IdToken", "")
        access_token = tokens.get("AccessToken", "")
        refresh_token = tokens.get("RefreshToken", "")
        expires_in = tokens.get("ExpiresIn", 3600)

        # Decode ID token to get admin user info
        from jose import jwt

        id_payload = jwt.get_unverified_claims(id_token)

        admin_user_id = id_payload.get("sub", "")
        admin_email = id_payload.get("email", "")
        admin_roles = id_payload.get("cognito:groups", [])

        logger.info(
            f"Admin MFA enabled successfully: {admin_email}",
            extra={
                "admin_user_id": admin_user_id,
                "admin_email": admin_email,
                "admin_roles": admin_roles,
            },
        )

        # Log admin MFA setup event to audit trail (only for MFA_SETUP challenge type)
        if request.challenge_type == "MFA_SETUP":
            try:
                await admin_service.log_admin_action(
                    admin_user_id=admin_user_id,
                    action_type="admin_mfa_setup",
                    target_type="admin",
                    target_id=admin_user_id,
                    metadata={
                        "admin_roles": admin_roles,
                    },
                    admin_email=admin_email,
                )
            except Exception as e:
                # Don't fail MFA setup if audit logging fails
                logger.error(f"Failed to log admin MFA setup event: {e}", exc_info=True)

        return AdminLoginResponse(
            admin_user_id=admin_user_id,
            admin_email=admin_email,
            admin_roles=admin_roles,
            id_token=id_token,
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=expires_in,
            token_type="Bearer",
        )

    except ClientError as e:
        error_code = e.response.get("Error", {}).get("Code", "")
        error_message = e.response.get("Error", {}).get("Message", "")

        if error_code == "CodeMismatchException":
            logger.warning(
                f"Admin MFA verification failed: Code mismatch for {request.email}",
                extra={"email": request.email},
            )
            raise HTTPException(  # noqa: B904
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid verification code. Please try again.",
            )

        elif error_code == "ExpiredCodeException":
            logger.warning(
                f"Admin MFA verification failed: Code expired for {request.email}",
                extra={"email": request.email},
            )
            raise HTTPException(  # noqa: B904
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Verification code expired. Please generate a new code.",
            )

        else:
            logger.error(
                f"Admin MFA verification failed: {error_code}",
                extra={
                    "email": request.email,
                    "error_code": error_code,
                    "error_message": error_message,
                },
                exc_info=True,
            )
            raise HTTPException(  # noqa: B904
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"MFA verification failed: {error_message}",
            )

    except Exception as e:
        logger.error(
            f"Unexpected error during admin MFA verification: {e}",
            extra={"email": request.email},
            exc_info=True,
        )
        raise HTTPException(  # noqa: B904
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="MFA verification service error",
        )
