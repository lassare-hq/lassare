"""
Admin Authentication Middleware

Admin authentication using separate Cognito user pool.

Security considerations:
- Separate Cognito user pool for Lassare admin staff
- Admin users CANNOT access customer portal
- Customer users CANNOT access admin panel
- JWT tokens verified with RS256 (Cognito public keys)
- Admin user pool managed by Lassare infrastructure team

Admin token structure:
{
  "sub": "admin-user-id",
  "email": "admin@lassare.com",
  "cognito:username": "admin@lassare.com",
  "cognito:groups": ["superadmin"],  // Admin roles
  "iss": "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_ADMIN_POOL_ID",
  "token_use": "id",
  "auth_time": 1234567890,
  "exp": 1234567890
}
"""

import os
from typing import Annotated

import boto3
from aws_lambda_powertools import Logger
from botocore.exceptions import ClientError
from fastapi import Header, HTTPException, status
from jose import JWTError, jwt

logger = Logger(service="admin-auth")

# Environment
ADMIN_USER_POOL_ID = os.environ.get("ADMIN_USER_POOL_ID", "")
ADMIN_REGION = os.environ.get("ADMIN_REGION", "us-east-1")

# Cognito client
cognito = boto3.client("cognito-idp", region_name=ADMIN_REGION)

# Cache for JWKS (JSON Web Key Set) - updated hourly
_jwks_cache: dict | None = None
_jwks_cache_time: float = 0


def get_admin_cognito_public_keys() -> dict:
    """
    Get Cognito public keys for JWT verification.

    Keys are cached for 1 hour to avoid repeated requests.

    Returns:
        JWKS dict with RSA public keys
    """
    global _jwks_cache, _jwks_cache_time

    import time

    current_time = time.time()

    # Check cache (1 hour TTL)
    if _jwks_cache and (current_time - _jwks_cache_time) < 3600:
        return _jwks_cache

    # Fetch keys from Cognito
    try:
        import requests

        jwks_url = (
            f"https://cognito-idp.{ADMIN_REGION}.amazonaws.com/{ADMIN_USER_POOL_ID}/.well-known/jwks.json"
        )

        response = requests.get(jwks_url, timeout=5)
        response.raise_for_status()

        _jwks_cache = response.json()
        _jwks_cache_time = current_time

        logger.info("Fetched admin Cognito JWKS", extra={"keys_count": len(_jwks_cache.get("keys", []))})

        return _jwks_cache

    except Exception as e:
        logger.error(f"Failed to fetch admin Cognito JWKS: {e}", exc_info=True)
        # Return cached keys if available, otherwise raise
        if _jwks_cache:
            logger.warning("Using stale JWKS cache due to fetch failure")
            return _jwks_cache
        raise


def verify_admin_jwt_token(token: str) -> dict:
    """
    Verify admin JWT token from separate Cognito pool.

    Args:
        token: JWT token from Authorization header

    Returns:
        Decoded JWT payload with admin user info

    Raises:
        HTTPException: If token is invalid, expired, or not from admin pool
    """
    try:
        # Get Cognito public keys
        jwks = get_admin_cognito_public_keys()

        # Decode token header to get key ID
        unverified_header = jwt.get_unverified_header(token)
        kid = unverified_header.get("kid")

        if not kid:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token: missing key ID",
            )

        # Find matching public key
        key = None
        for jwk in jwks.get("keys", []):
            if jwk["kid"] == kid:
                key = jwk
                break

        if not key:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token: key not found in JWKS",
            )

        # Verify token signature and claims
        expected_issuer = f"https://cognito-idp.{ADMIN_REGION}.amazonaws.com/{ADMIN_USER_POOL_ID}"

        payload = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            audience=None,  # ID tokens don't have audience claim
            issuer=expected_issuer,
            options={
                "verify_signature": True,
                "verify_exp": True,
                "verify_iss": True,
                "verify_aud": False,  # Don't verify audience for ID tokens
                "require_exp": True,
            },
        )

        # Verify token_use is "id" (not access token)
        if payload.get("token_use") != "id":
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token: must be ID token",
            )

        logger.info(
            f"Admin JWT verified: {payload.get('email')}",
            extra={
                "admin_email": payload.get("email"),
                "admin_sub": payload.get("sub"),
                "admin_groups": payload.get("cognito:groups", []),
            },
        )

        return payload

    except JWTError as e:
        logger.warning(f"JWT verification failed: {e}", extra={"error_type": type(e).__name__})
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid token: {e}",
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Unexpected error verifying admin JWT: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Authentication service error",
        )


async def get_admin_user(
    authorization: Annotated[str, Header(description="Bearer {admin_jwt_token}")]
) -> dict:
    """
    FastAPI dependency for admin authentication.

    Extracts JWT from Authorization header, verifies it against admin Cognito pool,
    and returns admin user information.

    Args:
        authorization: Authorization header with Bearer token

    Returns:
        Dict with admin user information:
        {
            "user_id": "admin-user-id",
            "email": "admin@lassare.com",
            "username": "admin@lassare.com",
            "roles": ["superadmin"],  # From cognito:groups
            "auth_time": 1234567890,
            "token_payload": {...}  # Full JWT payload
        }

    Raises:
        HTTPException 401: If token is missing, invalid, or not from admin pool
        HTTPException 403: If token is from customer pool instead of admin pool

    Usage:
        @router.get("/admin/companies")
        async def list_companies(
            admin_user: Annotated[dict, Depends(get_admin_user)]
        ):
            # admin_user contains verified admin info
            ...
    """
    # Check Authorization header format
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Authorization header",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Extract token
    token = authorization.replace("Bearer ", "").strip()

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Verify JWT
    payload = verify_admin_jwt_token(token)

    # Check that token is from ADMIN pool (not customer pool)
    expected_issuer = f"https://cognito-idp.{ADMIN_REGION}.amazonaws.com/{ADMIN_USER_POOL_ID}"
    actual_issuer = payload.get("iss", "")

    if actual_issuer != expected_issuer:
        logger.warning(
            "Token from non-admin Cognito pool",
            extra={
                "expected_issuer": expected_issuer,
                "actual_issuer": actual_issuer,
            },
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: admin credentials required",
        )

    # Extract admin user information
    admin_user = {
        "user_id": payload.get("sub", ""),
        "email": payload.get("email", ""),
        "username": payload.get("cognito:username", ""),
        "roles": payload.get("cognito:groups", []),  # Admin roles from Cognito groups
        "auth_time": payload.get("auth_time", 0),
        "token_payload": payload,
    }

    # Verify email is authorized admin domain (additional security check)
    email = admin_user["email"]
    if not email.endswith("@lassare.com") and not email.endswith("@stooj.co"):
        logger.error(
            f"Admin token with unauthorized email domain: {email}",
            extra={"admin_email": email, "admin_sub": admin_user["user_id"]},
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: Lassare staff credentials required",
        )

    # Verify admin user has at least one role assigned (prevent role-less admins)
    if not admin_user["roles"]:
        logger.error(
            f"Admin user has no roles assigned: {email}",
            extra={
                "admin_email": email,
                "admin_sub": admin_user["user_id"],
                "error": "missing_role_assignment",
            },
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin account not fully configured. No roles assigned. Contact support to assign a role (viewer, operator, or superadmin).",
        )

    logger.info(
        f"Admin authenticated: {email}",
        extra={
            "admin_user_id": admin_user["user_id"],
            "admin_email": email,
            "admin_roles": admin_user["roles"],
        },
    )

    return admin_user


# ============================================================================
# Helper Functions
# ============================================================================


async def get_admin_user_details(admin_user_id: str) -> dict:
    """
    Get admin user details from Cognito.

    Args:
        admin_user_id: Admin user sub (UUID)

    Returns:
        Dict with admin user attributes

    Raises:
        HTTPException: If user not found or Cognito error
    """
    try:
        response = cognito.admin_get_user(
            UserPoolId=ADMIN_USER_POOL_ID,
            Username=admin_user_id,
        )

        # Convert attributes to dict
        attributes = {}
        for attr in response.get("UserAttributes", []):
            attributes[attr["Name"]] = attr["Value"]

        return {
            "user_id": admin_user_id,
            "username": response.get("Username", ""),
            "email": attributes.get("email", ""),
            "email_verified": attributes.get("email_verified", "") == "true",
            "enabled": response.get("Enabled", True),
            "user_status": response.get("UserStatus", ""),
            "created_at": response.get("UserCreateDate", "").isoformat() if response.get("UserCreateDate") else "",
            "updated_at": response.get("UserLastModifiedDate", "").isoformat()
            if response.get("UserLastModifiedDate")
            else "",
        }

    except ClientError as e:
        error_code = e.response.get("Error", {}).get("Code", "")

        if error_code == "UserNotFoundException":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Admin user {admin_user_id} not found",
            )

        logger.error(f"Failed to get admin user details: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve admin user details",
        )


async def list_admin_users() -> list[dict]:
    """
    List all admin users in admin Cognito pool.

    Returns:
        List of admin user dicts

    Raises:
        HTTPException: If Cognito error
    """
    try:
        users = []
        pagination_token = None

        while True:
            params = {
                "UserPoolId": ADMIN_USER_POOL_ID,
                "Limit": 60,
            }

            if pagination_token:
                params["PaginationToken"] = pagination_token

            response = cognito.list_users(**params)

            for user in response.get("Users", []):
                # Convert attributes to dict
                attributes = {}
                for attr in user.get("Attributes", []):
                    attributes[attr["Name"]] = attr["Value"]

                users.append(
                    {
                        "user_id": attributes.get("sub", ""),
                        "username": user.get("Username", ""),
                        "email": attributes.get("email", ""),
                        "enabled": user.get("Enabled", True),
                        "user_status": user.get("UserStatus", ""),
                        "created_at": user.get("UserCreateDate", "").isoformat()
                        if user.get("UserCreateDate")
                        else "",
                    }
                )

            # Check for more pages
            pagination_token = response.get("PaginationToken")
            if not pagination_token:
                break

        return users

    except ClientError as e:
        logger.error(f"Failed to list admin users: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to list admin users",
        )


# ============================================================================
# Testing and Local Development
# ============================================================================


def create_test_admin_token(
    email: str = "admin@lassare.com",
    roles: list[str] | None = None,
) -> str:
    """
    Create test admin JWT token for local development.

    WARNING: Only use in development/testing. Production uses real Cognito tokens.

    Args:
        email: Admin email address
        roles: List of admin roles (default: ["superadmin"])

    Returns:
        Unsigned JWT token string

    Usage:
        token = create_test_admin_token("test-admin@lassare.com", ["operator"])
        headers = {"Authorization": f"Bearer {token}"}
    """
    import time
    import uuid

    if roles is None:
        roles = ["superadmin"]

    # Create test payload
    now = int(time.time())
    payload = {
        "sub": str(uuid.uuid4()),
        "email": email,
        "cognito:username": email,
        "cognito:groups": roles,
        "iss": f"https://cognito-idp.{ADMIN_REGION}.amazonaws.com/{ADMIN_USER_POOL_ID or 'TEST_ADMIN_POOL'}",
        "token_use": "id",
        "auth_time": now,
        "iat": now,
        "exp": now + 3600,  # 1 hour expiry
    }

    # Note: This creates an UNSIGNED token for testing
    # Real production tokens are signed by Cognito with RS256
    logger.warning(
        "Creating test admin token (development only)",
        extra={"email": email, "roles": roles},
    )

    # For testing, we return the payload as-is
    # In real usage, this would be rejected by verify_admin_jwt_token
    # because it lacks a valid signature
    import json

    return json.dumps(payload)
