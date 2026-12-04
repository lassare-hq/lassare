"""
JWT Authentication Utilities for Portal

Validates Cognito RS256 JWT tokens (different from Feature 001's HS256 tokens).
Cognito uses RS256 with public key verification via JWKS endpoint.

Portal-specific: Custom claims (company_id, role, environment_access)
Gateway uses: HS256 with shared secret (internal tokens only)
"""

import logging
from functools import lru_cache
from typing import Any

import requests
from jose import JWTError, jwt
from portal.backend.src.config import get_portal_settings

logger = logging.getLogger(__name__)


class JWTValidationError(Exception):
    """Raised when JWT validation fails."""

    pass


@lru_cache(maxsize=1)
def get_cognito_public_keys() -> dict[str, Any]:
    """
    Fetch Cognito public keys from JWKS endpoint.

    Cached to avoid repeated network calls (keys rotate infrequently).
    Cache is invalidated when process restarts.

    Returns:
        Dict mapping key IDs (kid) to public keys

    Raises:
        JWTValidationError: If JWKS endpoint is unreachable
    """
    settings = get_portal_settings()
    jwks_url = f"{settings.cognito_issuer_url}/.well-known/jwks.json"

    try:
        response = requests.get(jwks_url, timeout=5)
        response.raise_for_status()
        jwks = response.json()

        # Build key_id -> public_key mapping
        keys = {}
        for key in jwks.get("keys", []):
            kid = key.get("kid")
            if kid:
                keys[kid] = key

        logger.info(f"Fetched {len(keys)} public keys from Cognito JWKS")
        return keys

    except requests.RequestException as e:
        logger.error(f"Failed to fetch Cognito JWKS: {e}")
        raise JWTValidationError(f"Cannot fetch Cognito public keys: {e}")


def validate_cognito_token(token: str) -> dict[str, Any]:
    """
    Validate Cognito JWT token (RS256 signature verification).

    Validates:
    - Signature using Cognito public key (RS256)
    - Issuer matches Cognito User Pool
    - Token not expired
    - Audience matches Cognito Client ID (if configured)

    Args:
        token: JWT access token or ID token from Cognito

    Returns:
        Decoded token claims including:
        - sub: User ID (Cognito user_id)
        - email: User email
        - custom:company_id: Company ID (multi-tenancy)
        - custom:role: User role (admin/developer)
        - custom:environment_access: JSON array of allowed environments
        - exp: Expiration timestamp
        - iat: Issued at timestamp

    Raises:
        JWTValidationError: If token validation fails
    """
    settings = get_portal_settings()

    try:
        # Decode header to get key ID (kid)
        headers = jwt.get_unverified_headers(token)
        kid = headers.get("kid")

        if not kid:
            raise JWTValidationError("Token missing 'kid' header")

        # Get public keys from Cognito JWKS
        public_keys = get_cognito_public_keys()

        if kid not in public_keys:
            raise JWTValidationError(f"Public key not found for kid: {kid}")

        public_key = public_keys[kid]

        # Verify signature and decode claims
        claims = jwt.decode(
            token,
            public_key,
            algorithms=["RS256"],
            audience=settings.jwt_audience or settings.cognito_client_id,
            issuer=settings.cognito_issuer_url,
            options={
                "verify_signature": True,
                "verify_aud": bool(settings.jwt_audience),  # Only verify if configured
                "verify_iat": True,
                "verify_exp": True,
                "verify_nbf": False,
                "verify_iss": True,
                "verify_sub": True,
                "require_aud": bool(settings.jwt_audience),
                "require_iat": True,
                "require_exp": True,
            },
        )

        logger.debug(f"Token validated for user: {claims.get('sub')}")
        return claims

    except JWTError as e:
        logger.warning(f"JWT validation failed: {e}")
        raise JWTValidationError(f"Invalid token: {e}")
    except Exception as e:
        logger.error(f"Unexpected error validating token: {e}")
        raise JWTValidationError(f"Token validation error: {e}")


def extract_company_id(claims: dict[str, Any]) -> str | None:
    """
    Extract company_id from Cognito custom claims.

    Args:
        claims: Decoded JWT claims

    Returns:
        Company ID or None if not present
    """
    # Pre-token Lambda adds claims without "custom:" prefix via claimsToAddOrOverride
    # Fallback to "custom:" prefix for backward compatibility
    return claims.get("company_id") or claims.get("custom:company_id")


def extract_user_role(claims: dict[str, Any]) -> str | None:
    """
    Extract user role from Cognito custom claims.

    Args:
        claims: Decoded JWT claims

    Returns:
        User role (admin/developer) or None if not present
    """
    # Pre-token Lambda adds claims without "custom:" prefix via claimsToAddOrOverride
    # Fallback to "custom:" prefix for backward compatibility
    return claims.get("role") or claims.get("custom:role")


def extract_environment_access(claims: dict[str, Any]) -> list[str]:
    """
    Extract environment access list from Cognito custom claims.

    Args:
        claims: Decoded JWT claims

    Returns:
        List of allowed environments (e.g., ["staging", "production"])
        Empty list if not present
    """
    import json

    env_access_str = claims.get("custom:environment_access")
    if not env_access_str:
        return []

    try:
        # Parse JSON array stored in custom attribute
        return json.loads(env_access_str)
    except (json.JSONDecodeError, TypeError):
        logger.warning(f"Invalid environment_access format: {env_access_str}")
        return []


def require_company_id(claims: dict[str, Any]) -> str:
    """
    Require company_id to be present in claims.

    Args:
        claims: Decoded JWT claims

    Returns:
        Company ID

    Raises:
        JWTValidationError: If company_id is missing
    """
    company_id = extract_company_id(claims)
    if not company_id:
        raise JWTValidationError("Token missing required claim: company_id")
    return company_id


def require_role(claims: dict[str, Any], allowed_roles: list[str]) -> str:
    """
    Require user to have one of the allowed roles.

    Args:
        claims: Decoded JWT claims
        allowed_roles: List of allowed roles (e.g., ["admin"])

    Returns:
        User's role

    Raises:
        JWTValidationError: If role is missing or not allowed
    """
    role = extract_user_role(claims)
    if not role:
        raise JWTValidationError("Token missing required claim: role")

    if role not in allowed_roles:
        raise JWTValidationError(f"Insufficient permissions. Required role: {allowed_roles}")

    return role


def require_environment_access(claims: dict[str, Any], environment: str) -> None:
    """
    Require user to have access to specified environment.

    Args:
        claims: Decoded JWT claims
        environment: Environment to check (e.g., "production")

    Raises:
        JWTValidationError: If user doesn't have access to environment
    """
    allowed_envs = extract_environment_access(claims)

    if environment not in allowed_envs:
        raise JWTValidationError(f"Access denied to environment: {environment}. Allowed environments: {allowed_envs}")


# Example usage in FastAPI dependency:
"""
from fastapi import Depends, HTTPException, Header
from typing import Annotated

async def get_current_user(
    authorization: Annotated[str, Header()] = None
) -> Dict[str, Any]:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid authorization header")

    token = authorization.split(" ", 1)[1]

    try:
        claims = validate_cognito_token(token)
        return claims
    except JWTValidationError as e:
        raise HTTPException(status_code=401, detail=str(e))

async def require_admin(
    claims: Annotated[Dict[str, Any], Depends(get_current_user)]
) -> Dict[str, Any]:
    require_role(claims, ["admin"])
    return claims

# In route:
@app.get("/admin/users")
async def list_users(claims: Annotated[Dict[str, Any], Depends(require_admin)]):
    company_id = require_company_id(claims)
    # ... query users for company
"""
