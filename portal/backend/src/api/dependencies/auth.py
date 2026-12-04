"""
Shared Authentication Dependencies

Provides get_current_user() dependency for all Portal API endpoints.
Validates Cognito JWT tokens and extracts user claims.
"""

import logging
import time
from typing import Annotated

from fastapi import Header, HTTPException, status
from portal.backend.src.repositories.user_repo import UserRepository
from portal.backend.src.utils.auth import (
    JWTValidationError,
    extract_company_id,
    extract_user_role,
    validate_cognito_token,
)

logger = logging.getLogger(__name__)

# Module-level singletons (reused across requests within same Lambda instance)
_user_repo: UserRepository | None = None

# In-memory auth cache: cognito_user_id -> (user_dict, timestamp)
# Avoids 2 DynamoDB reads per request for the same user within TTL
_auth_cache: dict[str, tuple[dict, float]] = {}
_AUTH_CACHE_TTL = 60  # seconds


def _get_user_repo() -> UserRepository:
    """Get or create user repository instance."""
    global _user_repo
    if _user_repo is None:
        _user_repo = UserRepository()
    return _user_repo


def _build_user_dict(claims: dict) -> dict:
    """
    Build user dict from JWT claims + DynamoDB lookups.

    Separated from get_current_user to support caching.
    """
    company_id = extract_company_id(claims)
    user_role = extract_user_role(claims)

    cognito_user_id = claims.get("sub")
    user_repo = _get_user_repo()
    db_user = user_repo.get_by_cognito_user_id(cognito_user_id)

    environment_access = []
    portal_user_id = cognito_user_id

    if db_user:
        environment_access = db_user.environment_access or []
        portal_user_id = db_user.user_id
        if db_user.role:
            user_role = db_user.role.value if hasattr(db_user.role, 'value') else db_user.role

    return {
        "user_id": cognito_user_id,
        "portal_user_id": portal_user_id,
        "company_id": company_id or claims.get("custom:company_id"),
        "role": user_role or claims.get("custom:role", "developer"),
        "email": claims.get("email"),
        "environment_access": environment_access,
        "claims": claims,
    }


async def get_current_user(authorization: Annotated[str | None, Header()] = None) -> dict[str, any]:
    """
    Get current user from JWT token.

    Extracts and validates Cognito JWT token from Authorization header.
    Results are cached per cognito_user_id for 60s to avoid repeated
    DynamoDB lookups on rapid page loads (multiple parallel API calls).

    Args:
        authorization: Authorization header (Bearer <token>)

    Returns:
        User dict with:
        - user_id: Cognito user sub
        - company_id: Company ID from custom claims
        - role: User role (admin/developer/coder)
        - email: User email
        - environment_access: List of accessible environments
        - claims: Full JWT claims

    Raises:
        HTTPException 401: If token is missing or invalid
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid authorization header",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = authorization.split(" ", 1)[1]

    try:
        claims = validate_cognito_token(token)
        cognito_user_id = claims.get("sub")

        # Check cache
        now = time.time()
        cached = _auth_cache.get(cognito_user_id)
        if cached:
            user_dict, cached_at = cached
            if now - cached_at < _AUTH_CACHE_TTL:
                # Return a copy with fresh claims (token may differ)
                result = dict(user_dict)
                result["claims"] = claims
                return result

        # Cache miss — build from DynamoDB
        user_dict = _build_user_dict(claims)
        _auth_cache[cognito_user_id] = (user_dict, now)

        return user_dict

    except JWTValidationError as e:
        logger.warning(f"JWT validation failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid token: {str(e)}",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def get_current_user_from_token(token: str) -> dict[str, any]:
    """
    Get current user from JWT token string directly.

    Same as get_current_user but takes token directly instead of header.
    Used by session management endpoints that already extracted the token.

    Args:
        token: JWT token string (without "Bearer " prefix)

    Returns:
        User dict with user_id, company_id, role, email, claims

    Raises:
        HTTPException 401: If token is invalid
    """
    try:
        claims = validate_cognito_token(token)

        # Extract custom claims and build user dict
        company_id = extract_company_id(claims)
        user_role = extract_user_role(claims)

        return {
            "user_id": claims.get("user_id") or claims.get("sub"),  # Portal user ID or Cognito sub
            "cognito_user_id": claims.get("sub"),  # Always Cognito user ID
            "company_id": company_id or claims.get("custom:company_id"),
            "role": user_role or claims.get("custom:role", "developer"),
            "email": claims.get("email"),
            "claims": claims,  # Full claims for advanced use
        }
    except JWTValidationError as e:
        logger.warning(f"JWT validation failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid token: {str(e)}",
            headers={"WWW-Authenticate": "Bearer"},
        )
