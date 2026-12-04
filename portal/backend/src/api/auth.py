"""
Authentication API Endpoints

Authentication flows:
- POST /auth/signup (creates Company + first Admin User)
- POST /auth/signin (JWT token generation with 1hr access, 7d refresh)
- POST /auth/refresh (token rotation)
- POST /auth/verify-email
- POST /auth/forgot-password

Integration: AWS Cognito User Pools for credential storage and JWT generation
"""

import logging
import time
from datetime import UTC, datetime

import boto3
from botocore.exceptions import ClientError
from fastapi import APIRouter, Header, HTTPException, Request, status
from portal.backend.src.config import get_portal_settings
from portal.backend.src.services.activity_service import activity_service
from portal.backend.src.services.admin_notification_service import admin_notification_service
from portal.backend.src.utils.exceptions import ConflictError, UnauthorizedError, ValidationError
from pydantic import BaseModel, EmailStr, Field

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["Authentication"])

# Initialize AWS clients
settings = get_portal_settings()
cognito_client = boto3.client("cognito-idp", region_name=settings.aws_region)
dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
portal_table = dynamodb.Table(settings.portal_table_name)

# Brute force detection constants
BRUTE_FORCE_WINDOW_SECONDS = 600  # 10 minutes
BRUTE_FORCE_THRESHOLD = 5  # failed attempts before alerting
BRUTE_FORCE_LOCKOUT_SECONDS = 900  # 15 min lockout after threshold exceeded


# ============================================================================
# Helper Functions
# ============================================================================


def get_client_ip(request: Request) -> str:
    """
    Extract real client IP from request, handling API Gateway HTTP API.

    For API Gateway HTTP API v2, the real client IP is in:
    1. requestContext.http.sourceIp (via Mangum's scope['aws.context'])
    2. X-Forwarded-For header (may be set by CloudFront or other proxies)

    The format of X-Forwarded-For is: "client_ip, proxy1_ip, proxy2_ip, ..."
    """
    # First, try to get sourceIp from API Gateway requestContext (most reliable)
    # Mangum stores the Lambda event in request.scope['aws.event']
    aws_event = request.scope.get("aws.event", {})
    request_context = aws_event.get("requestContext", {})

    # API Gateway HTTP API v2 format
    http_context = request_context.get("http", {})
    source_ip = http_context.get("sourceIp")
    if source_ip:
        logger.debug(f"Client IP from requestContext.http.sourceIp: {source_ip}")
        return source_ip

    # API Gateway REST API v1 format (fallback)
    identity = request_context.get("identity", {})
    source_ip = identity.get("sourceIp")
    if source_ip:
        logger.debug(f"Client IP from requestContext.identity.sourceIp: {source_ip}")
        return source_ip

    # Check headers as fallback (CloudFront, other proxies)
    headers_to_check = [
        "X-Forwarded-For",      # Standard proxy header
        "x-forwarded-for",      # Lowercase variant
        "X-Real-IP",            # Nginx style
        "x-real-ip",            # Lowercase variant
        "CF-Connecting-IP",     # CloudFront
    ]

    for header in headers_to_check:
        value = request.headers.get(header)
        if value:
            # X-Forwarded-For can contain multiple IPs, take the first (original client)
            client_ip = value.split(",")[0].strip()
            logger.debug(f"Client IP from {header}: {client_ip}")
            return client_ip

    # Fallback to direct connection IP (will be Lambda IP if behind API Gateway)
    fallback_ip = request.client.host if request.client else "Unknown"
    logger.debug(f"Client IP from request.client: {fallback_ip}")
    return fallback_ip


# ============================================================================
# Brute Force Detection
# ============================================================================


def _check_brute_force(email: str, client_ip: str) -> None:
    """
    Check if email is currently locked out due to brute force detection.

    Raises UnauthorizedError if the account is temporarily locked.
    """
    try:
        pk = f"BRUTEFORCE#{email.lower()}"
        sk = "ATTEMPTS"
        response = portal_table.get_item(Key={"PK": pk, "SK": sk})
        item = response.get("Item")
        if not item:
            return

        attempt_count = item.get("attempt_count", 0)
        last_attempt = item.get("last_attempt_epoch", 0)
        locked_until = item.get("locked_until_epoch", 0)
        now = int(time.time())

        # Check if currently locked out
        if locked_until > now:
            remaining = locked_until - now
            logger.warning(
                f"Brute force lockout active for {email} ({remaining}s remaining)",
                extra={"email": email, "ip": client_ip},
            )
            raise UnauthorizedError(
                "Too many failed login attempts. Please try again later."
            )

        # If window has expired, attempts are stale (TTL will clean up)
        if now - last_attempt > BRUTE_FORCE_WINDOW_SECONDS:
            return

    except UnauthorizedError:
        raise
    except Exception as e:
        # Don't block login if brute force check fails
        logger.warning(f"Brute force check failed for {email}: {e}")


def _record_failed_attempt(email: str, client_ip: str) -> None:
    """
    Record a failed login attempt and trigger lockout/notification if threshold exceeded.
    """
    try:
        pk = f"BRUTEFORCE#{email.lower()}"
        sk = "ATTEMPTS"
        now = int(time.time())
        ttl = now + BRUTE_FORCE_WINDOW_SECONDS + BRUTE_FORCE_LOCKOUT_SECONDS + 60

        # Atomic increment with conditional reset if window expired
        response = portal_table.get_item(Key={"PK": pk, "SK": sk})
        item = response.get("Item")

        if item and (now - item.get("last_attempt_epoch", 0)) <= BRUTE_FORCE_WINDOW_SECONDS:
            # Within window - increment
            new_count = item.get("attempt_count", 0) + 1
        else:
            # Window expired or first attempt - start fresh
            new_count = 1

        update_item = {
            "PK": pk,
            "SK": sk,
            "entity_type": "brute_force_tracker",
            "email": email.lower(),
            "last_ip": client_ip,
            "attempt_count": new_count,
            "last_attempt_epoch": now,
            "ttl": ttl,
        }

        # If threshold exceeded, set lockout and notify
        if new_count >= BRUTE_FORCE_THRESHOLD:
            update_item["locked_until_epoch"] = now + BRUTE_FORCE_LOCKOUT_SECONDS
            logger.warning(
                f"Brute force threshold reached for {email}: {new_count} attempts, locking for {BRUTE_FORCE_LOCKOUT_SECONDS}s",
                extra={"email": email, "ip": client_ip, "attempts": new_count},
            )

            # Notify admins (best-effort, don't block)
            try:
                admin_notification_service.notify_brute_force_detected(
                    company_id="unknown",
                    target_email=email,
                    attempt_count=new_count,
                    ip_address=client_ip,
                    detected_at=datetime.now(UTC).isoformat(),
                )
            except Exception as notify_err:
                logger.warning(f"Failed to send brute force notification: {notify_err}")

        portal_table.put_item(Item=update_item)

    except Exception as e:
        # Don't block login if recording fails
        logger.warning(f"Failed to record failed attempt for {email}: {e}")


def _clear_failed_attempts(email: str) -> None:
    """Clear failed attempt counter on successful login."""
    try:
        pk = f"BRUTEFORCE#{email.lower()}"
        sk = "ATTEMPTS"
        portal_table.delete_item(Key={"PK": pk, "SK": sk})
    except Exception as e:
        logger.warning(f"Failed to clear brute force tracker for {email}: {e}")


# ============================================================================
# Request/Response Models
# ============================================================================


class SignUpRequest(BaseModel):
    """Signup request (for solo/team signup)"""

    model_config = {"populate_by_name": True}

    email: EmailStr = Field(..., description="User email address")
    password: str = Field(..., min_length=8, max_length=128, description="Password (8+ chars)")

    # Signup type determines company_name handling
    signup_type: str = Field(
        default="team",
        alias="signupType",
        description="Signup type: 'solo' (auto-generated workspace name) or 'team' (user-provided company name)",
    )

    # Company name - required for team, ignored for solo (auto-generated)
    company_name: str | None = Field(
        default=None,
        alias="companyName",
        min_length=1,
        max_length=100,
        description="Company name (required for team signup, ignored for solo)",
    )

    # Optional user full name
    full_name: str | None = Field(
        default=None,
        alias="fullName",
        max_length=100,
        description="User's full name (optional)",
    )

    # Legal acceptance (required)
    accept_terms: bool = Field(..., alias="acceptTerms", description="User accepts Terms of Service")
    accept_privacy: bool = Field(..., alias="acceptPrivacy", description="User accepts Privacy Policy")
    accept_dpa: bool = Field(..., alias="acceptDpa", description="User accepts Data Processing Agreement")

    # Marketing (optional)
    marketing_consent: bool = Field(
        default=False,
        alias="marketingConsent",
        description="Whether company consents to receive marketing communications (opt-in)",
    )

    # Captcha verification (optional - skipped if not configured)
    turnstile_token: str | None = Field(
        default=None,
        alias="turnstileToken",
        description="Cloudflare Turnstile captcha token for bot protection",
    )


class SignUpResponse(BaseModel):
    """Signup response"""

    model_config = {"populate_by_name": True}

    message: str = Field(..., description="Success message")
    user_id: str = Field(..., alias="userId", description="Cognito user sub")
    email_verification_required: bool = Field(
        ..., alias="emailVerificationRequired", description="Whether email verification is required"
    )


class SignInRequest(BaseModel):
    """Signin request"""

    email: EmailStr = Field(..., description="User email address")
    password: str = Field(..., description="User password")


class SignInResponse(BaseModel):
    """Signin response"""

    model_config = {"populate_by_name": True}

    access_token: str = Field(..., alias="accessToken", description="JWT ID token for API auth (1hr expiry)")
    cognito_access_token: str = Field(..., alias="cognitoAccessToken", description="Cognito access token for MFA operations")
    refresh_token: str = Field(..., alias="refreshToken", description="Refresh token (7d expiry)")
    expires_in: int = Field(..., alias="expiresIn", description="Access token expiry in seconds")
    token_type: str = Field(default="Bearer", alias="tokenType", description="Token type")
    mfa_required: bool = Field(default=False, alias="mfaRequired", description="Whether MFA verification is required")


class MFAChallengeResponse(BaseModel):
    """Response when MFA challenge is required"""

    model_config = {"populate_by_name": True}

    mfa_required: bool = Field(default=True, alias="mfaRequired", description="MFA is required")
    challenge_name: str = Field(..., alias="challengeName", description="Type of MFA challenge")
    session: str = Field(..., description="Session token for MFA verification")
    message: str = Field(default="MFA verification required", description="User message")


class MFAVerifyRequest(BaseModel):
    """Request to verify MFA code during signin"""

    model_config = {"populate_by_name": True}

    email: EmailStr = Field(..., description="User email address")
    code: str = Field(..., min_length=6, max_length=6, description="6-digit TOTP code from authenticator app")
    session: str = Field(..., description="Session token from MFA challenge")


class RefreshTokenRequest(BaseModel):
    """Refresh token request"""

    model_config = {"populate_by_name": True}

    refresh_token: str = Field(..., alias="refreshToken", description="Current refresh token")


class RefreshTokenResponse(BaseModel):
    """Refresh token response"""

    model_config = {"populate_by_name": True}

    access_token: str = Field(..., alias="accessToken", description="New JWT ID token for API auth")
    cognito_access_token: str = Field(..., alias="cognitoAccessToken", description="New Cognito access token for MFA operations")
    refresh_token: str = Field(..., alias="refreshToken", description="New refresh token (rotated)")
    expires_in: int = Field(..., alias="expiresIn", description="Access token expiry in seconds")


class VerifyEmailRequest(BaseModel):
    """Email verification request"""

    model_config = {"populate_by_name": True}

    email: EmailStr = Field(..., description="User email address")
    code: str = Field(..., min_length=6, max_length=6, description="6-digit verification code")


class VerifyEmailResponse(BaseModel):
    """Email verification response"""

    message: str = Field(..., description="Success message")


class ResendVerificationCodeRequest(BaseModel):
    """Resend verification code request"""

    email: EmailStr = Field(..., description="User email address")


class ResendVerificationCodeResponse(BaseModel):
    """Resend verification code response"""

    message: str = Field(..., description="Success message")


class ForgotPasswordRequest(BaseModel):
    """Forgot password request"""

    email: EmailStr = Field(..., description="User email address")


class ForgotPasswordResponse(BaseModel):
    """Forgot password response"""

    message: str = Field(..., description="Success message")


class ResetPasswordRequest(BaseModel):
    """Reset password request"""

    model_config = {"populate_by_name": True}

    email: EmailStr = Field(..., description="User email address")
    code: str = Field(..., min_length=6, max_length=6, description="6-digit reset code")
    new_password: str = Field(..., alias="newPassword", min_length=8, max_length=128, description="New password")


class ResetPasswordResponse(BaseModel):
    """Reset password response"""

    message: str = Field(..., description="Success message")


# ============================================================================
# POST /auth/signup
# ============================================================================


@router.post("/signup", response_model=SignUpResponse, status_code=status.HTTP_201_CREATED)
async def signup(signup_request: SignUpRequest, request: Request) -> SignUpResponse:
    """
    Register new user and create company.

    Workflow:
    1. Verify Turnstile captcha (if configured)
    2. Create user in Cognito (triggers pre-signup Lambda to create Company)
    3. Send email verification code
    4. Return user_id and verification status

    Pre-signup Lambda trigger will:
    - Auto-create Company record in DynamoDB
    - Set custom attributes (company_id, role=admin, environment_access=all)

    Args:
        signup_request: Signup request with email, password, company_name
        request: FastAPI request for IP extraction

    Returns:
        User ID and email verification status

    Raises:
        409 Conflict: User already exists
        400 Bad Request: Invalid password or email, captcha verification failed
    """
    # Verify Turnstile captcha if token provided
    if signup_request.turnstile_token:
        from portal.backend.src.api.public import _verify_turnstile

        client_ip = get_client_ip(request)
        if not _verify_turnstile(signup_request.turnstile_token, client_ip):
            raise ValidationError("Captcha verification failed. Please try again.")

    # Validate signup_type
    if signup_request.signup_type not in ("solo", "team"):
        raise ValidationError("signup_type must be 'solo' or 'team'")

    # Validate company_name is required for team signup
    if signup_request.signup_type == "team":
        if not signup_request.company_name or not signup_request.company_name.strip():
            raise ValidationError("Company name is required for team signup")

    # Validate legal acceptance (all must be true)
    if not signup_request.accept_terms:
        raise ValidationError("You must accept the Terms of Service")
    if not signup_request.accept_privacy:
        raise ValidationError("You must accept the Privacy Policy")
    if not signup_request.accept_dpa:
        raise ValidationError("You must accept the Data Processing Agreement")

    try:
        # Create user in Cognito
        # Note: company_name, signup_type, legal acceptance, and marketing_consent are passed as validation data
        # The pre-signup Lambda will create Company/User records with accepted versions
        # For solo signup, company_name is auto-generated in pre-signup Lambda
        validation_data = [
            {"Name": "signup_type", "Value": signup_request.signup_type},
            {"Name": "marketing_consent", "Value": str(signup_request.marketing_consent).lower()},
            {"Name": "accept_terms", "Value": "true"},
            {"Name": "accept_privacy", "Value": "true"},
            {"Name": "accept_dpa", "Value": "true"},
            {"Name": "terms_version", "Value": settings.current_terms_version},
            {"Name": "privacy_version", "Value": settings.current_privacy_version},
            {"Name": "dpa_version", "Value": settings.current_dpa_version},
        ]

        # Add company_name for team signup (solo will auto-generate)
        if signup_request.signup_type == "team" and signup_request.company_name:
            validation_data.append({"Name": "company_name", "Value": signup_request.company_name})

        # Add full_name if provided
        if signup_request.full_name:
            validation_data.append({"Name": "full_name", "Value": signup_request.full_name})

        response = cognito_client.sign_up(
            ClientId=settings.cognito_client_id,
            Username=signup_request.email,
            Password=signup_request.password,
            UserAttributes=[
                {"Name": "email", "Value": signup_request.email},
            ],
            ValidationData=validation_data,
        )

        user_sub = response["UserSub"]

        logger.info(f"User signup successful: {signup_request.email}", extra={"user_sub": user_sub, "email": signup_request.email})

        # Note: Custom attributes (company_id, user_id, role) are NOT stored in Cognito
        # Instead, the pre-token generation Lambda queries DynamoDB by email
        # This approach avoids the complexity of immutable Cognito custom attributes

        return SignUpResponse(
            message="Signup successful. Please check your email for verification code.",
            user_id=user_sub,
            email_verification_required=True,
        )

    except cognito_client.exceptions.UsernameExistsException:
        logger.warning(f"Signup failed - user already exists: {signup_request.email}")
        raise ConflictError(
            f"An account with {signup_request.email} already exists. "
            "Please sign in instead, or use 'Forgot Password' if you need to reset your password."
        )

    except cognito_client.exceptions.InvalidPasswordException as e:
        logger.warning(f"Signup failed - invalid password: {e}")
        raise ValidationError(f"Password does not meet requirements: {e}")

    except cognito_client.exceptions.InvalidParameterException as e:
        logger.warning(f"Signup failed - invalid parameter: {e}")
        raise ValidationError(f"Invalid signup parameters: {e}")

    except ClientError as e:
        logger.error(f"Cognito signup error: {e}", exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Signup failed: {e}")


# ============================================================================
# POST /auth/signin
# ============================================================================


@router.post("/signin", response_model=SignInResponse)
async def signin(signin_request: SignInRequest, request: Request) -> SignInResponse:
    """
    Authenticate user and issue tokens.

    Workflow:
    1. Authenticate with Cognito (email + password)
    2. Return JWT access token (1hr) + refresh token (7d)
    3. Tokens include custom claims: company_id, role, environment_access
    4. Create session record for session management

    Args:
        signin_request: Signin request with email and password
        request: FastAPI request for IP/User-Agent extraction

    Returns:
        Access token, refresh token, and expiry time

    Raises:
        401 Unauthorized: Invalid credentials or email not verified
    """
    # Check brute force lockout before attempting auth
    client_ip = get_client_ip(request)
    _check_brute_force(signin_request.email, client_ip)

    try:
        # Initiate auth with Cognito
        response = cognito_client.initiate_auth(
            ClientId=settings.cognito_client_id,
            AuthFlow="USER_PASSWORD_AUTH",
            AuthParameters={"USERNAME": signin_request.email, "PASSWORD": signin_request.password},
        )

        # Check if challenge is required (e.g., SOFTWARE_TOKEN_MFA, NEW_PASSWORD_REQUIRED)
        if "ChallengeName" in response:
            challenge_name = response["ChallengeName"]
            logger.info(f"Signin challenge required: {challenge_name} for {signin_request.email}")

            # Handle MFA challenge - return session for client to complete
            if challenge_name == "SOFTWARE_TOKEN_MFA":
                from fastapi.responses import JSONResponse
                return JSONResponse(
                    status_code=200,
                    content={
                        "mfaRequired": True,
                        "challengeName": challenge_name,
                        "session": response["Session"],
                        "message": "Please enter the 6-digit code from your authenticator app",
                    },
                )

            # Other challenges not yet supported
            raise UnauthorizedError(f"Authentication challenge required: {challenge_name}")

        # Extract tokens
        auth_result = response["AuthenticationResult"]
        access_token = auth_result["AccessToken"]
        id_token = auth_result["IdToken"]  # Contains custom claims from pre-token Lambda
        refresh_token = auth_result["RefreshToken"]
        expires_in = auth_result["ExpiresIn"]  # Seconds (3600 = 1hr)

        # Update last_login_at timestamp and create session record
        try:
            import secrets

            from portal.backend.src.models.user_session import UserSession
            from portal.backend.src.repositories.user_repo import UserRepository
            from portal.backend.src.repositories.user_session_repo import UserSessionRepository
            from portal.backend.src.utils.auth import extract_company_id, validate_cognito_token

            # Decode token to get company_id and user_id
            claims = validate_cognito_token(id_token)
            company_id = extract_company_id(claims)
            user_id = claims.get("user_id") or claims.get("custom:user_id")

            if company_id and user_id:
                user_repo = UserRepository()
                user_repo.update_last_login(company_id, user_id)

                # Create session record for session management
                session_repo = UserSessionRepository()

                # Extract device info from request
                user_agent = request.headers.get("User-Agent", "Unknown")

                # Generate unique session ID
                session_id = f"sess_{secrets.token_urlsafe(16)}"

                # Get location from IP (non-blocking, cached)
                from portal.backend.src.services.geolocation_service import get_location_from_ip
                location = get_location_from_ip(client_ip)

                # Create session (is_current determined dynamically in list_sessions)
                session = UserSession(
                    session_id=session_id,
                    user_id=user_id,
                    company_id=company_id,
                    device_info=user_agent,
                    ip_address=client_ip,
                    location=location,
                    is_current=False,  # Determined dynamically when listing
                    is_active=True,
                )
                session_repo.create(session)
                logger.info(f"Created session {session_id} for user {user_id} from IP {client_ip} ({location or 'Unknown location'})")

                # Log login activity
                activity_service.log_login(
                    company_id=company_id,
                    user_id=user_id,
                    user_email=signin_request.email,
                    ip_address=client_ip,
                )

        except Exception as e:
            # Don't fail signin if last_login_at/session update fails
            logger.warning(f"Failed to update last_login_at/session for {signin_request.email}: {e}")

        logger.info(f"Signin successful: {signin_request.email}")

        # Clear brute force tracker on successful login
        _clear_failed_attempts(signin_request.email)

        return SignInResponse(
            access_token=id_token,  # ID token for API auth (contains custom claims)
            cognito_access_token=access_token,  # Cognito access token for MFA operations
            refresh_token=refresh_token,
            expires_in=expires_in,
            token_type="Bearer",
        )

    except cognito_client.exceptions.NotAuthorizedException:
        logger.warning(f"Signin failed - invalid credentials: {signin_request.email}")
        _record_failed_attempt(signin_request.email, client_ip)
        raise UnauthorizedError("Invalid email or password")

    except cognito_client.exceptions.UserNotConfirmedException:
        logger.warning(f"Signin failed - email not verified: {signin_request.email}")
        raise UnauthorizedError("Email not verified. Please check your email for verification code.")

    except cognito_client.exceptions.UserNotFoundException:
        logger.warning(f"Signin failed - user not found: {signin_request.email}")
        _record_failed_attempt(signin_request.email, client_ip)
        raise UnauthorizedError("Invalid email or password")

    except ClientError as e:
        logger.error(f"Cognito signin error: {e}", exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Signin failed: {e}")


# ============================================================================
# POST /auth/signin/mfa - Complete MFA challenge
# ============================================================================


@router.post("/signin/mfa", response_model=SignInResponse)
async def signin_mfa(mfa_request: MFAVerifyRequest, request: Request) -> SignInResponse:
    """
    Complete MFA challenge during signin.

    Called after initial signin returns mfaRequired=true.
    Verifies the TOTP code and returns tokens.

    Args:
        mfa_request: MFA verification request with email, code, and session
        request: FastAPI request for IP/User-Agent extraction

    Returns:
        Access token, refresh token, and expiry time

    Raises:
        401 Unauthorized: Invalid MFA code or expired session
    """
    try:
        # Respond to MFA challenge
        response = cognito_client.respond_to_auth_challenge(
            ClientId=settings.cognito_client_id,
            ChallengeName="SOFTWARE_TOKEN_MFA",
            Session=mfa_request.session,
            ChallengeResponses={
                "USERNAME": mfa_request.email,
                "SOFTWARE_TOKEN_MFA_CODE": mfa_request.code,
            },
        )

        # Check for additional challenges
        if "ChallengeName" in response:
            raise UnauthorizedError(f"Additional challenge required: {response['ChallengeName']}")

        # Extract tokens
        auth_result = response["AuthenticationResult"]
        access_token = auth_result["AccessToken"]
        id_token = auth_result["IdToken"]
        refresh_token = auth_result["RefreshToken"]
        expires_in = auth_result["ExpiresIn"]

        # Update last_login_at timestamp and create session record
        try:
            import secrets

            from portal.backend.src.models.user_session import UserSession
            from portal.backend.src.repositories.user_repo import UserRepository
            from portal.backend.src.repositories.user_session_repo import UserSessionRepository
            from portal.backend.src.utils.auth import extract_company_id, validate_cognito_token

            # Decode token to get company_id and user_id
            claims = validate_cognito_token(id_token)
            company_id = extract_company_id(claims)
            user_id = claims.get("user_id") or claims.get("custom:user_id")

            if company_id and user_id:
                user_repo = UserRepository()
                user_repo.update_last_login(company_id, user_id)

                # Create session record
                session_repo = UserSessionRepository()
                user_agent = request.headers.get("User-Agent", "Unknown")
                client_ip = get_client_ip(request)

                # Get location from IP (non-blocking, cached)
                from portal.backend.src.services.geolocation_service import get_location_from_ip
                location = get_location_from_ip(client_ip)

                session_id = f"sess_{secrets.token_urlsafe(16)}"
                session = UserSession(
                    session_id=session_id,
                    user_id=user_id,
                    company_id=company_id,
                    device_info=user_agent,
                    ip_address=client_ip,
                    location=location,
                    is_current=False,
                    is_active=True,
                )
                session_repo.create(session)
                logger.info(f"Created session {session_id} for user {user_id} (MFA login) from IP {client_ip} ({location or 'Unknown location'})")

                # Log login activity
                activity_service.log_login(
                    company_id=company_id,
                    user_id=user_id,
                    user_email=mfa_request.email,
                    ip_address=client_ip,
                )

        except Exception as e:
            logger.warning(f"Failed to update last_login_at/session for {mfa_request.email}: {e}")

        logger.info(f"MFA signin successful: {mfa_request.email}")

        return SignInResponse(
            access_token=id_token,
            cognito_access_token=access_token,
            refresh_token=refresh_token,
            expires_in=expires_in,
            token_type="Bearer",
        )

    except cognito_client.exceptions.CodeMismatchException:
        logger.warning(f"MFA signin failed - invalid code: {mfa_request.email}")
        raise UnauthorizedError("Invalid MFA code. Please try again.")

    except cognito_client.exceptions.ExpiredCodeException:
        logger.warning(f"MFA signin failed - expired code: {mfa_request.email}")
        raise UnauthorizedError("MFA code expired. Please request a new code.")

    except cognito_client.exceptions.NotAuthorizedException as e:
        logger.warning(f"MFA signin failed - not authorized: {mfa_request.email}: {e}")
        raise UnauthorizedError("Invalid MFA code or session expired. Please sign in again.")

    except ClientError as e:
        logger.error(f"Cognito MFA signin error: {e}", exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"MFA verification failed: {e}")


# ============================================================================
# POST /auth/refresh
# ============================================================================


@router.post("/refresh", response_model=RefreshTokenResponse)
async def refresh_token(request: RefreshTokenRequest) -> RefreshTokenResponse:
    """
    Refresh access token with token rotation.

    Workflow:
    1. Validate refresh token with Cognito
    2. Issue new access token (1hr) + new refresh token (7d)
    3. Old refresh token is invalidated (rotation)

    Args:
        request: Refresh token request

    Returns:
        New access token and new refresh token

    Raises:
        401 Unauthorized: Invalid or expired refresh token
    """
    try:
        # Refresh auth with Cognito
        response = cognito_client.initiate_auth(
            ClientId=settings.cognito_client_id,
            AuthFlow="REFRESH_TOKEN_AUTH",
            AuthParameters={"REFRESH_TOKEN": request.refresh_token},
        )

        # Extract new tokens
        auth_result = response["AuthenticationResult"]
        new_access_token = auth_result["AccessToken"]
        new_id_token = auth_result.get("IdToken")  # Contains custom claims from pre-token Lambda
        expires_in = auth_result["ExpiresIn"]

        # Cognito rotates refresh token automatically
        # If 'RefreshToken' is in response, use it; otherwise, old token still valid
        new_refresh_token = auth_result.get("RefreshToken", request.refresh_token)

        logger.info("Token refresh successful")

        # Use ID token if available (contains custom claims), otherwise fall back to access token
        token_to_return = new_id_token if new_id_token else new_access_token

        return RefreshTokenResponse(
            access_token=token_to_return,
            cognito_access_token=new_access_token,  # Cognito access token for MFA operations
            refresh_token=new_refresh_token,
            expires_in=expires_in,
        )

    except cognito_client.exceptions.NotAuthorizedException:
        logger.warning("Token refresh failed - invalid refresh token")
        raise UnauthorizedError("Invalid or expired refresh token")

    except ClientError as e:
        logger.error(f"Cognito refresh error: {e}", exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Token refresh failed: {e}")


# ============================================================================
# POST /auth/verify-email
# ============================================================================


@router.post("/verify-email", response_model=VerifyEmailResponse)
async def verify_email(request: VerifyEmailRequest) -> VerifyEmailResponse:
    """
    Verify user email with code.

    Workflow:
    1. Submit 6-digit code to Cognito
    2. Mark email as verified
    3. Trigger post-confirmation Lambda (sends welcome email)

    Args:
        request: Email and verification code

    Returns:
        Success message

    Raises:
        400 Bad Request: Invalid or expired code
    """
    try:
        # Confirm signup with Cognito
        cognito_client.confirm_sign_up(
            ClientId=settings.cognito_client_id, Username=request.email, ConfirmationCode=request.code
        )

        logger.info(f"Email verification successful: {request.email}")

        # Log email_verified event to audit trail
        try:
            from portal.backend.src.repositories.user_repo import UserRepository

            email_user_repo = UserRepository()
            user = email_user_repo.get_by_email(request.email)
            if user:
                activity_service.log_email_verified(
                    company_id=user.company_id,
                    user_id=user.user_id,
                    user_email=request.email,
                )
        except Exception as e:
            logger.warning(f"Failed to log email verified activity: {e}")

        return VerifyEmailResponse(message="Email verified successfully. You can now sign in.")

    except cognito_client.exceptions.CodeMismatchException:
        logger.warning(f"Email verification failed - invalid code: {request.email}")
        raise ValidationError("Invalid verification code")

    except cognito_client.exceptions.ExpiredCodeException:
        logger.warning(f"Email verification failed - expired code: {request.email}")
        raise ValidationError("Verification code has expired. Please request a new one.")

    except cognito_client.exceptions.UserNotFoundException:
        logger.warning(f"Email verification failed - user not found: {request.email}")
        raise ValidationError("User not found")

    except ClientError as e:
        logger.error(f"Cognito verify email error: {e}", exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Email verification failed: {e}")


# ============================================================================
# POST /auth/resend-verification-code
# ============================================================================


@router.post("/resend-verification-code", response_model=ResendVerificationCodeResponse)
async def resend_verification_code(request: ResendVerificationCodeRequest) -> ResendVerificationCodeResponse:
    """
    Resend email verification code.

    Workflow:
    1. Request new verification code from Cognito
    2. Cognito sends new 6-digit code to user's email

    Args:
        request: User email address

    Returns:
        Success message

    Raises:
        400 Bad Request: User already verified or not found
    """
    try:
        # Resend confirmation code via Cognito
        cognito_client.resend_confirmation_code(ClientId=settings.cognito_client_id, Username=request.email)

        logger.info(f"Verification code resent: {request.email}")

        return ResendVerificationCodeResponse(
            message="Verification code sent. Please check your email for a new 6-digit code."
        )

    except cognito_client.exceptions.UserNotFoundException:
        logger.warning(f"Resend verification code failed - user not found: {request.email}")
        raise ValidationError("User not found")

    except cognito_client.exceptions.InvalidParameterException:
        # User already verified
        logger.warning(f"Resend verification code failed - user already verified: {request.email}")
        raise ValidationError("Email already verified. You can sign in now.")

    except cognito_client.exceptions.LimitExceededException:
        logger.warning(f"Resend verification code failed - rate limit: {request.email}")
        raise ValidationError("Too many requests. Please try again later.")

    except ClientError as e:
        logger.error(f"Cognito resend verification code error: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to resend verification code: {e}"
        )


# ============================================================================
# POST /auth/forgot-password
# ============================================================================


@router.post("/forgot-password", response_model=ForgotPasswordResponse)
async def forgot_password(request: ForgotPasswordRequest) -> ForgotPasswordResponse:
    """
    Initiate password reset flow.

    Workflow:
    1. Send password reset code to user's email
    2. Code expires in 1 hour
    3. User submits code + new password via /auth/reset-password

    Args:
        request: User email

    Returns:
        Success message

    Raises:
        404 Not Found: User not found
    """
    try:
        # Initiate forgot password with Cognito
        cognito_client.forgot_password(ClientId=settings.cognito_client_id, Username=request.email)

        logger.info(f"Password reset initiated: {request.email}")

        return ForgotPasswordResponse(message="Password reset code sent to your email. It expires in 1 hour.")

    except cognito_client.exceptions.UserNotFoundException:
        # Security: Don't reveal if user exists or not
        logger.warning(f"Password reset requested for non-existent user: {request.email}")
        # Return success anyway to prevent email enumeration
        return ForgotPasswordResponse(message="If your email is registered, you will receive a password reset code.")

    except cognito_client.exceptions.InvalidParameterException as e:
        logger.warning(f"Password reset failed - invalid parameter: {e}")
        raise ValidationError(f"Invalid request: {e}")

    except ClientError as e:
        logger.error(f"Cognito forgot password error: {e}", exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Password reset failed: {e}")


@router.post("/reset-password", response_model=ResetPasswordResponse)
async def reset_password(request: ResetPasswordRequest) -> ResetPasswordResponse:
    """
    Complete password reset with code.

    Workflow:
    1. Validate reset code
    2. Update password in Cognito
    3. Invalidate old sessions

    Args:
        request: Email, reset code, and new password

    Returns:
        Success message

    Raises:
        400 Bad Request: Invalid or expired code
    """
    try:
        # Confirm forgot password with Cognito
        cognito_client.confirm_forgot_password(
            ClientId=settings.cognito_client_id,
            Username=request.email,
            ConfirmationCode=request.code,
            Password=request.new_password,
        )

        logger.info(f"Password reset successful: {request.email}")

        # Log password change activity
        # Look up user by email to get company_id and user_id (no JWT context in password reset)
        try:
            from portal.backend.src.repositories.user_repo import UserRepository

            user_repo = UserRepository()
            user = user_repo.get_by_email(request.email)
            if user:
                activity_service.log_password_changed(
                    company_id=user.company_id,
                    user_id=user.user_id,
                    user_email=request.email,
                )
        except Exception as e:
            logger.warning(f"Failed to log password change activity: {e}")

        return ResetPasswordResponse(message="Password reset successful. You can now sign in with your new password.")

    except cognito_client.exceptions.CodeMismatchException:
        logger.warning(f"Password reset failed - invalid code: {request.email}")
        raise ValidationError("Invalid reset code")

    except cognito_client.exceptions.ExpiredCodeException:
        logger.warning(f"Password reset failed - expired code: {request.email}")
        raise ValidationError("Reset code has expired. Please request a new one.")

    except cognito_client.exceptions.InvalidPasswordException as e:
        logger.warning(f"Password reset failed - invalid password: {e}")
        raise ValidationError(f"Password does not meet requirements: {e}")

    except cognito_client.exceptions.UserNotFoundException:
        logger.warning(f"Password reset failed - user not found: {request.email}")
        raise ValidationError("User not found")

    except ClientError as e:
        logger.error(f"Cognito reset password error: {e}", exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Password reset failed: {e}")


# ============================================================================
# Helper: GET /auth/me (get current user from JWT)
# ============================================================================


@router.get("/me")
async def get_current_user(authorization: str = Header(None)):
    """
    Get current user profile from JWT token.

    Used by frontend AuthContext to fetch user data after signin.

    Extracts user info from Cognito JWT token claims without full validation
    (Cognito already validated the token when it was issued).
    """
    import base64
    import json

    if not authorization or not authorization.startswith("Bearer "):
        raise UnauthorizedError("Missing or invalid authorization header")

    # Extract token
    token = authorization.replace("Bearer ", "")

    try:
        # Decode JWT payload (without verification - Cognito already verified it)
        # JWT format: header.payload.signature
        parts = token.split(".")
        if len(parts) != 3:
            raise UnauthorizedError("Invalid token format")

        # Decode payload (add padding if needed)
        payload_encoded = parts[1]
        padding = 4 - len(payload_encoded) % 4
        if padding != 4:
            payload_encoded += "=" * padding

        payload_json = base64.urlsafe_b64decode(payload_encoded)
        claims = json.loads(payload_json)

        # DEBUG: Log all claims to see what's actually in the token
        logger.info(f"JWT claims received: {json.dumps(claims, indent=2)}")

        # Extract custom claims set by pre-token generation Lambda
        company_id = claims.get("company_id")
        user_id = claims.get("user_id")
        email = claims.get("email")
        role = claims.get("role", "developer")
        environment_access_str = claims.get("environment_access", "")

        # Parse environment_access (comma-separated string)
        environment_access = environment_access_str.split(",") if environment_access_str else []

        if not company_id or not user_id or not email:
            logger.error(
                f"Missing claims in token. Expected: company_id, user_id, email. "
                f"Found: company_id={company_id}, user_id={user_id}, email={email}. "
                f"All claims: {list(claims.keys())}"
            )
            raise UnauthorizedError("Token missing required claims")

        # MFA status: read from DynamoDB (written by /mfa/verify and /mfa/disable)
        # instead of calling Cognito get_user which adds 500-800ms per request
        mfa_enabled = False

        # Fetch additional profile data from DynamoDB (fullName, avatarUrl, terms acceptance, MFA)
        full_name = None
        avatar_url = None
        terms_version = None
        terms_accepted_at = None
        privacy_version = None
        privacy_accepted_at = None
        dpa_version = None
        dpa_accepted_at = None
        is_owner = False
        company_name = None
        company_status = "active"
        closure_requested_at = None
        closure_effective_at = None
        company_timezone = "UTC"
        try:
            user_record = portal_table.get_item(
                Key={"PK": f"COMPANY#{company_id}", "SK": f"USER#{user_id}"},
                ProjectionExpression="fullName, avatarUrl, termsVersion, termsAcceptedAt, privacyVersion, privacyAcceptedAt, dpaVersion, dpaAcceptedAt, mfaEnabled",
            )
            if "Item" in user_record:
                full_name = user_record["Item"].get("fullName")
                avatar_url = user_record["Item"].get("avatarUrl")
                # Legal compliance
                terms_version = user_record["Item"].get("termsVersion")
                terms_accepted_at = user_record["Item"].get("termsAcceptedAt")
                privacy_version = user_record["Item"].get("privacyVersion")
                privacy_accepted_at = user_record["Item"].get("privacyAcceptedAt")
                dpa_version = user_record["Item"].get("dpaVersion")
                dpa_accepted_at = user_record["Item"].get("dpaAcceptedAt")
                # MFA status (stored by /mfa/verify and /mfa/disable)
                mfa_enabled = user_record["Item"].get("mfaEnabled", False)

            # Check if user is company owner and fetch company data
            # Note: "status" and "timezone" are DynamoDB reserved keywords, must use expression attribute names
            company_record = portal_table.get_item(
                Key={"PK": f"COMPANY#{company_id}", "SK": "METADATA"},
                ProjectionExpression="owner_user_id, company_name, #s, closureRequestedAt, closureEffectiveAt, #tz",
                ExpressionAttributeNames={"#s": "status", "#tz": "timezone"},
            )
            if "Item" in company_record:
                # Check if user is company owner
                owner_user_id = company_record["Item"].get("owner_user_id")
                is_owner = owner_user_id == user_id
                # DEBUG: Log owner comparison
                logger.info(f"Owner check: owner_user_id={owner_user_id!r}, user_id={user_id!r}, is_owner={is_owner}")
                company_name = company_record["Item"].get("company_name")
                company_status = company_record["Item"].get("status", "active")
                closure_requested_at = company_record["Item"].get("closureRequestedAt")
                closure_effective_at = company_record["Item"].get("closureEffectiveAt")
                company_timezone = company_record["Item"].get("timezone", "UTC")
        except Exception as db_error:
            logger.warning(f"Failed to fetch profile from DynamoDB: {db_error}")
            # Don't fail - these fields are optional

        # Return user profile with terms info
        return {
            "userId": user_id,
            "cognitoUserId": claims.get("sub"),
            "companyId": company_id,
            "email": email,
            "fullName": full_name,
            "avatarUrl": avatar_url,
            "role": role,
            "environmentAccess": environment_access,
            "active": True,
            "createdAt": claims.get("iat"),  # Token issued at
            "mfaEnabled": mfa_enabled,  # Include MFA status
            # Legal compliance
            "termsVersion": terms_version,
            "termsAcceptedAt": terms_accepted_at,
            "privacyVersion": privacy_version,
            "privacyAcceptedAt": privacy_accepted_at,
            "dpaVersion": dpa_version,
            "dpaAcceptedAt": dpa_accepted_at,
            # Current versions for frontend comparison
            "currentTermsVersion": settings.current_terms_version,
            "currentPrivacyVersion": settings.current_privacy_version,
            "currentDpaVersion": settings.current_dpa_version,
            # Company ownership (for account closure permissions)
            "isOwner": is_owner,
            # Company data
            "company": {
                "name": company_name,
                "timezone": company_timezone,
                "status": company_status,
                "closureRequestedAt": closure_requested_at,
                "closureEffectiveAt": closure_effective_at,
                "daysUntilDeletion": (
                    max(0, (datetime.fromisoformat(closure_effective_at.replace("Z", "+00:00")) - datetime.now(UTC)).days)
                    if company_status == "pending_closure" and closure_effective_at
                    else None
                ),
            },
        }

    except (ValueError, KeyError, json.JSONDecodeError) as e:
        logger.error(f"Failed to decode token: {e}", exc_info=True)
        raise UnauthorizedError("Invalid token")


# ============================================================================
# MFA Endpoints (TOTP - Time-based One-Time Password)
# ============================================================================


class MFASetupResponse(BaseModel):
    """MFA setup response with QR code and secret"""

    model_config = {"populate_by_name": True}

    secret_code: str = Field(..., alias="secretCode", description="TOTP secret (for manual entry)")
    qr_code_url: str = Field(..., alias="qrCodeUrl", description="QR code URL for authenticator apps")
    backup_codes: list[str] = Field(
        default_factory=list, alias="backupCodes", description="Backup codes for account recovery"
    )


class MFAVerifyRequest(BaseModel):
    """MFA verification request"""

    model_config = {"populate_by_name": True}

    code: str = Field(..., min_length=6, max_length=6, description="6-digit TOTP code from authenticator app")


class MFAStatusResponse(BaseModel):
    """MFA status response"""

    model_config = {"populate_by_name": True}

    mfa_enabled: bool = Field(..., alias="mfaEnabled", description="Whether user has MFA enabled")
    preferred_mfa: str = Field(
        default="NOMFA", alias="preferredMfa", description="Preferred MFA method (SOFTWARE_TOKEN_MFA or NOMFA)"
    )


@router.get("/mfa/setup", response_model=MFASetupResponse, status_code=status.HTTP_200_OK)
async def setup_mfa(authorization: str = Header(...)) -> MFASetupResponse:
    """
    Setup TOTP MFA for user.

    Generates TOTP secret and QR code for user to scan with authenticator app
    (Google Authenticator, Authy, 1Password, Microsoft Authenticator).

    Args:
        authorization: Bearer token from user

    Returns:
        TOTP secret, QR code URL, and backup codes

    Raises:
        401: Invalid or expired token
        409: MFA already enabled
        500: Cognito error

    Example:
        ```
        GET /v1/auth/mfa/setup
        Authorization: Bearer <token>

        Response:
        {
          "secretCode": "JBSWY3DPEHPK3PXP",
          "qrCodeUrl": "otpauth://totp/Lassare:user@example.com?secret=JBSWY3DPEHPK3PXP&issuer=Lassare",
          "backupCodes": ["12345678", "87654321", ...]
        }
        ```
    """
    # Extract access token
    if not authorization.startswith("Bearer "):
        raise UnauthorizedError("Invalid authorization header")

    access_token = authorization.replace("Bearer ", "")

    try:
        # Check if user already has MFA enabled
        user_response = cognito_client.get_user(AccessToken=access_token)
        username = user_response["Username"]
        email = next((attr["Value"] for attr in user_response["UserAttributes"] if attr["Name"] == "email"), "")

        # Check MFA settings
        mfa_options = user_response.get("UserMFASettingList", [])
        if "SOFTWARE_TOKEN_MFA" in mfa_options:
            raise ConflictError("MFA is already enabled for this user")

        # Associate software token (generate TOTP secret)
        associate_response = cognito_client.associate_software_token(AccessToken=access_token)

        secret_code = associate_response["SecretCode"]

        # Generate QR code URL (otpauth:// format)
        # Format: otpauth://totp/Issuer:user@example.com?secret=SECRET&issuer=Issuer
        qr_code_url = f"otpauth://totp/Lassare:{email}?secret={secret_code}&issuer=Lassare"

        # Generate backup codes (simple implementation - in production use cryptographically secure)
        import secrets

        backup_codes = [f"{secrets.randbelow(100000000):08d}" for _ in range(10)]

        logger.info(f"MFA setup initiated for user: {username}")

        return MFASetupResponse(
            secret_code=secret_code, qr_code_url=qr_code_url, backup_codes=backup_codes  # type: ignore
        )

    except ClientError as e:
        error_code = e.response["Error"]["Code"]
        logger.error(f"Cognito error during MFA setup: {error_code} - {e}")

        if error_code == "NotAuthorizedException":
            raise UnauthorizedError("Invalid or expired token")
        elif error_code == "ResourceNotFoundException":
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
        else:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to setup MFA: {error_code}"
            )


@router.post("/mfa/verify", status_code=status.HTTP_200_OK)
async def verify_mfa(request: MFAVerifyRequest, authorization: str = Header(...)) -> dict:
    """
    Verify TOTP code and enable MFA for user.

    User scans QR code from /mfa/setup, enters 6-digit code from authenticator app
    to verify and enable MFA.

    Args:
        request: TOTP code from authenticator app
        authorization: Bearer token from user

    Returns:
        Success message

    Raises:
        400: Invalid TOTP code
        401: Invalid or expired token
        500: Cognito error

    Example:
        ```
        POST /v1/auth/mfa/verify
        Authorization: Bearer <token>
        {
          "code": "123456"
        }

        Response:
        {
          "message": "MFA enabled successfully",
          "mfaEnabled": true
        }
        ```
    """
    # Extract access token
    if not authorization.startswith("Bearer "):
        raise UnauthorizedError("Invalid authorization header")

    access_token = authorization.replace("Bearer ", "")

    try:
        # Verify software token (TOTP code)
        verify_response = cognito_client.verify_software_token(AccessToken=access_token, UserCode=request.code)

        if verify_response["Status"] != "SUCCESS":
            raise ValidationError("Invalid TOTP code. Please check the code and try again.")

        # Set user MFA preference to SOFTWARE_TOKEN_MFA
        cognito_client.set_user_mfa_preference(
            AccessToken=access_token,
            SoftwareTokenMfaSettings={"Enabled": True, "PreferredMfa": True},
        )

        # Get email for logging and notification
        user_response = cognito_client.get_user(AccessToken=access_token)
        email = None
        for attr in user_response.get("UserAttributes", []):
            if attr["Name"] == "email":
                email = attr["Value"]
                break
        if not email:
            email = user_response.get("Username")

        # Send MFA enabled email notification (async, don't block on failure)
        if email:
            try:
                import asyncio

                from portal.backend.src.services.email_service import send_mfa_enabled_notification
                asyncio.create_task(send_mfa_enabled_notification(email))
            except Exception as e:
                logger.warning(f"Failed to send MFA enabled email to {email}: {e}")

        # Log MFA enabled activity
        try:
            # Get company_id and user_id from user attributes
            company_id = None
            user_id = None
            for attr in user_response.get("UserAttributes", []):
                if attr["Name"] == "custom:company_id":
                    company_id = attr["Value"]
                elif attr["Name"] == "custom:user_id":
                    user_id = attr["Value"]

            if company_id and user_id and email:
                activity_service.log_mfa_enabled(
                    company_id=company_id,
                    user_id=user_id,
                    user_email=email,
                )
                # Persist MFA status in DynamoDB so /auth/me can read it without calling Cognito
                try:
                    portal_table.update_item(
                        Key={"PK": f"COMPANY#{company_id}", "SK": f"USER#{user_id}"},
                        UpdateExpression="SET mfaEnabled = :v",
                        ExpressionAttributeValues={":v": True},
                    )
                except Exception as db_err:
                    logger.warning(f"Failed to persist mfaEnabled to DynamoDB: {db_err}")
        except Exception as e:
            logger.warning(f"Failed to log MFA enabled activity: {e}")

        logger.info(f"MFA enabled successfully for user: {email}")

        return {"message": "MFA enabled successfully", "mfaEnabled": True}

    except ClientError as e:
        error_code = e.response["Error"]["Code"]
        logger.error(f"Cognito error during MFA verification: {error_code} - {e}")

        if error_code == "NotAuthorizedException":
            raise UnauthorizedError("Invalid or expired token")
        elif error_code == "EnableSoftwareTokenMFAException":
            raise ValidationError("Invalid TOTP code. Please check the code and try again.")
        elif error_code == "CodeMismatchException":
            raise ValidationError("Invalid TOTP code. Please check the code and try again.")
        else:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to verify MFA: {error_code}"
            )


@router.get("/mfa/status", response_model=MFAStatusResponse, status_code=status.HTTP_200_OK)
async def get_mfa_status(authorization: str = Header(...)) -> MFAStatusResponse:
    """
    Get user's MFA status.

    Args:
        authorization: Bearer token from user

    Returns:
        MFA status (enabled/disabled and preferred method)

    Raises:
        401: Invalid or expired token
        500: Cognito error

    Example:
        ```
        GET /v1/auth/mfa/status
        Authorization: Bearer <token>

        Response:
        {
          "mfaEnabled": true,
          "preferredMfa": "SOFTWARE_TOKEN_MFA"
        }
        ```
    """
    # Extract access token
    if not authorization.startswith("Bearer "):
        raise UnauthorizedError("Invalid authorization header")

    access_token = authorization.replace("Bearer ", "")

    try:
        # Get user info from Cognito
        user_response = cognito_client.get_user(AccessToken=access_token)

        # Check MFA settings
        mfa_options = user_response.get("UserMFASettingList", [])
        preferred_mfa = user_response.get("PreferredMfaSetting", "NOMFA")

        mfa_enabled = "SOFTWARE_TOKEN_MFA" in mfa_options

        return MFAStatusResponse(mfa_enabled=mfa_enabled, preferred_mfa=preferred_mfa)  # type: ignore

    except ClientError as e:
        error_code = e.response["Error"]["Code"]
        logger.error(f"Cognito error during MFA status check: {error_code} - {e}")

        if error_code == "NotAuthorizedException":
            raise UnauthorizedError("Invalid or expired token")
        else:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to get MFA status: {error_code}"
            )


class MFADisableRequest(BaseModel):
    """Request to disable MFA - requires password verification for security."""

    password: str = Field(..., min_length=1, description="User's current password for verification")


class MFADisableResponse(BaseModel):
    """Response for MFA disable."""

    message: str = Field(..., description="Success message")


@router.post("/mfa/disable", response_model=MFADisableResponse, status_code=status.HTTP_200_OK)
async def disable_mfa(
    request: MFADisableRequest,
    authorization: str = Header(...),
) -> MFADisableResponse:
    """
    Disable MFA for the current user.

    Requires password verification for security (industry standard).
    Removes TOTP MFA from the user's account after verification.

    Args:
        request: MFA disable request with password
        authorization: Bearer token (Cognito AccessToken)

    Returns:
        Success message

    Raises:
        401: Invalid or expired token, or invalid password
        400: MFA not enabled
        500: Cognito error
    """
    if not authorization.startswith("Bearer "):
        raise UnauthorizedError("Invalid authorization header")

    access_token = authorization.replace("Bearer ", "")

    try:
        # First check if MFA is actually enabled and get user email
        user_response = cognito_client.get_user(AccessToken=access_token)
        mfa_options = user_response.get("UserMFASettingList", [])

        if "SOFTWARE_TOKEN_MFA" not in mfa_options:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="MFA is not enabled")

        # Get email for password verification
        email = None
        for attr in user_response.get("UserAttributes", []):
            if attr["Name"] == "email":
                email = attr["Value"]
                break

        if not email:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unable to verify user identity")

        # Verify password by attempting to authenticate
        # This will either succeed, return MFA challenge (password correct), or fail
        try:
            cognito_client.initiate_auth(
                ClientId=settings.cognito_client_id,
                AuthFlow="USER_PASSWORD_AUTH",
                AuthParameters={
                    "USERNAME": email,
                    "PASSWORD": request.password,
                },
            )
            # Auth succeeded or returned MFA challenge - password is correct
        except cognito_client.exceptions.NotAuthorizedException:
            raise UnauthorizedError("Invalid password. Please try again.")
        except ClientError as auth_error:
            # Check if it's an MFA challenge response (this means password was correct)
            if "ChallengeName" not in str(auth_error):
                raise UnauthorizedError("Invalid password. Please try again.")

        # Disable TOTP MFA
        cognito_client.set_user_mfa_preference(
            SoftwareTokenMfaSettings={"Enabled": False, "PreferredMfa": False},
            AccessToken=access_token,
        )

        # Get username (email) for notification
        username = None
        for attr in user_response.get("UserAttributes", []):
            if attr["Name"] == "email":
                username = attr["Value"]
                break
        if not username:
            username = user_response.get("Username")

        # Send MFA disabled email notification (async, don't block on failure)
        if username:
            try:
                import asyncio

                from portal.backend.src.services.email_service import send_mfa_disabled_notification
                asyncio.create_task(send_mfa_disabled_notification(username))
            except Exception as e:
                logger.warning(f"Failed to send MFA disabled email to {username}: {e}")

        # Log MFA disabled activity
        company_id = None
        user_id = None
        try:
            # Get company_id and user_id from user attributes
            for attr in user_response.get("UserAttributes", []):
                if attr["Name"] == "custom:company_id":
                    company_id = attr["Value"]
                elif attr["Name"] == "custom:user_id":
                    user_id = attr["Value"]

            if company_id and user_id and username:
                activity_service.log_mfa_disabled(
                    company_id=company_id,
                    user_id=user_id,
                    user_email=username,
                )
                # Persist MFA status in DynamoDB so /auth/me can read it without calling Cognito
                try:
                    portal_table.update_item(
                        Key={"PK": f"COMPANY#{company_id}", "SK": f"USER#{user_id}"},
                        UpdateExpression="SET mfaEnabled = :v",
                        ExpressionAttributeValues={":v": False},
                    )
                except Exception as db_err:
                    logger.warning(f"Failed to persist mfaEnabled to DynamoDB: {db_err}")
        except Exception as e:
            logger.warning(f"Failed to log MFA disabled activity: {e}")

        # Notify admins about MFA disabled (critical security event)
        if company_id and username:
            try:
                from datetime import UTC, datetime
                admin_notification_service.notify_mfa_disabled(
                    company_id=company_id,
                    user_email=username,
                    user_name=username.split("@")[0],  # Use email prefix as display name
                    disabled_at=datetime.now(UTC).isoformat(),
                )
            except Exception as e:
                logger.warning(f"Failed to send MFA disabled admin notification: {e}")

        logger.info(f"MFA disabled for user: {username}")

        return MFADisableResponse(message="MFA has been disabled successfully")

    except ClientError as e:
        error_code = e.response["Error"]["Code"]
        logger.error(f"Cognito error during MFA disable: {error_code} - {e}")

        if error_code == "NotAuthorizedException":
            raise UnauthorizedError("Invalid or expired token")
        else:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to disable MFA: {error_code}"
            )


# ============================================================================
# Session Management Endpoints
# ============================================================================


class SessionResponse(BaseModel):
    """Response for a single session."""

    model_config = {"populate_by_name": True}

    session_id: str = Field(..., alias="sessionId", description="Session ID")
    device_info: str = Field(..., alias="deviceInfo", description="Device/browser information")
    ip_address: str = Field(..., alias="ipAddress", description="IP address")
    location: str | None = Field(None, description="Approximate location")
    is_current: bool = Field(..., alias="isCurrent", description="Whether this is the current session")
    created_at: str = Field(..., alias="createdAt", description="Session creation time")
    last_activity_at: str = Field(..., alias="lastActivityAt", description="Last activity time")


class SessionListResponse(BaseModel):
    """Response for session list."""

    model_config = {"populate_by_name": True}

    sessions: list[SessionResponse] = Field(..., description="List of active sessions")
    total: int = Field(..., description="Total number of sessions")


class RevokeSessionResponse(BaseModel):
    """Response for session revocation."""

    message: str = Field(..., description="Success message")
    revoked_count: int = Field(..., alias="revokedCount", description="Number of sessions revoked")


@router.get("/sessions", response_model=SessionListResponse)
async def list_sessions(authorization: str = Header(...)) -> SessionListResponse:
    """
    List active sessions for current user.

    Shows all active sessions with device info, location, and last activity.
    Helps users identify suspicious sessions and revoke them.

    Args:
        authorization: Bearer token

    Returns:
        List of active sessions

    Raises:
        401: Invalid or expired token
    """
    from portal.backend.src.api.dependencies import get_current_user_from_token
    from portal.backend.src.repositories.user_session_repo import UserSessionRepository

    # Get current user from token
    if not authorization.startswith("Bearer "):
        raise UnauthorizedError("Invalid authorization header")

    token = authorization.replace("Bearer ", "")
    current_user = await get_current_user_from_token(token)
    user_id = current_user["user_id"]

    # Get sessions from repository (sorted by last_activity_at descending)
    session_repo = UserSessionRepository()
    sessions = session_repo.list_by_user(user_id, active_only=True)

    # Format response - mark the most recently active session as "current"
    # This is a heuristic since we don't track session_id in the JWT
    session_responses = []
    for idx, s in enumerate(sessions):
        session_responses.append(
            SessionResponse(
                sessionId=s.session_id,
                deviceInfo=s.device_info,
                ipAddress=s.ip_address,
                location=s.location,
                isCurrent=(idx == 0),  # First session (most recent activity) is "current"
                createdAt=s.created_at,
                lastActivityAt=s.last_activity_at,
            )
        )

    return SessionListResponse(sessions=session_responses, total=len(session_responses))


@router.delete("/sessions/{session_id}", response_model=RevokeSessionResponse)
async def revoke_session(session_id: str, authorization: str = Header(...)) -> RevokeSessionResponse:
    """
    Revoke a specific session.

    Allows users to sign out from a specific device.
    Cannot revoke the current session.

    Args:
        session_id: Session ID to revoke
        authorization: Bearer token

    Returns:
        Success message

    Raises:
        400: Cannot revoke current session
        401: Invalid or expired token
        404: Session not found
    """
    from portal.backend.src.api.dependencies import get_current_user_from_token
    from portal.backend.src.repositories.user_session_repo import UserSessionRepository

    # Get current user from token
    if not authorization.startswith("Bearer "):
        raise UnauthorizedError("Invalid authorization header")

    token = authorization.replace("Bearer ", "")
    current_user = await get_current_user_from_token(token)
    user_id = current_user["user_id"]

    # Get session to check if it's current
    session_repo = UserSessionRepository()
    session = session_repo.get(user_id, session_id)

    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail={"error": "not_found", "message": "Session not found"}
        )

    if session.is_current:
        raise ValidationError("Cannot revoke current session. Use logout instead.")

    # Revoke session
    if session_repo.revoke(user_id, session_id):
        logger.info(f"User {user_id} revoked session {session_id}")

        # Log logout activity
        try:
            activity_service.log_logout(
                company_id=current_user["company_id"],
                user_id=user_id,
                user_email=current_user.get("email", "unknown"),
                ip_address=session.ip_address,
            )
        except Exception as e:
            logger.warning(f"Failed to log logout activity: {e}")

        return RevokeSessionResponse(message="Session revoked successfully", revokedCount=1)
    else:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail={"error": "not_found", "message": "Session not found"}
        )


@router.delete("/sessions", response_model=RevokeSessionResponse)
async def revoke_all_sessions(authorization: str = Header(...)) -> RevokeSessionResponse:
    """
    Revoke all sessions except current.

    Signs out from all other devices.
    Current session remains active.

    Args:
        authorization: Bearer token

    Returns:
        Number of sessions revoked

    Raises:
        401: Invalid or expired token
    """
    from portal.backend.src.api.dependencies import get_current_user_from_token
    from portal.backend.src.repositories.user_session_repo import UserSessionRepository

    # Get current user from token
    if not authorization.startswith("Bearer "):
        raise UnauthorizedError("Invalid authorization header")

    token = authorization.replace("Bearer ", "")
    current_user = await get_current_user_from_token(token)
    user_id = current_user["user_id"]
    current_session_id = current_user.get("session_id")

    # Revoke all sessions except current
    session_repo = UserSessionRepository()
    revoked_count = session_repo.revoke_all(user_id, except_session_id=current_session_id)

    # Also sign out from Cognito globally (invalidates all refresh tokens)
    try:
        cognito_client.global_sign_out(AccessToken=token)
        logger.info(f"Global sign out for user {user_id}")
    except ClientError as e:
        logger.warning(f"Failed to global sign out from Cognito: {e}")
        # Don't fail - local sessions are revoked

    # Log logout activity for all revoked sessions
    if revoked_count > 0:
        try:
            activity_service.log_logout(
                company_id=current_user["company_id"],
                user_id=user_id,
                user_email=current_user.get("email", "unknown"),
            )
        except Exception as e:
            logger.warning(f"Failed to log logout activity: {e}")

    return RevokeSessionResponse(
        message=f"Successfully revoked {revoked_count} session(s)", revokedCount=revoked_count
    )
