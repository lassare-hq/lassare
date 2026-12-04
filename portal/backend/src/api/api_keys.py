"""
API Key Management Endpoints

REST API for API key CRUD operations.

Endpoints:
- POST /api-keys: Create new API key (all users, environment-scoped)
- GET /api-keys: List keys for company (filtered by user access)
- GET /api-keys/:id: Get specific key
- DELETE /api-keys/:id: Revoke (deactivate) key
- POST /api-keys/:id/rotate: Rotate key (create new, revoke old)

Authorization:
- Admins: Can create/manage keys for any environment
- Developers: Can only create/manage keys for their assigned environments
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from portal.backend.src.api.dependencies import get_current_user
from portal.backend.src.api.middleware.rbac import RBACMiddleware
from portal.backend.src.services.activity_service import ActivityService
from portal.backend.src.services.api_key_service import APIKeyService
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api-keys", tags=["API Keys"])

# Initialize services
api_key_service = APIKeyService()
activity_service = ActivityService()

# Valid environments
VALID_ENVIRONMENTS = {"staging", "production", "all"}


# ============================================================================
# Request/Response Models
# ============================================================================


class CreateAPIKeyRequest(BaseModel):
    """Request to create new API key"""

    model_config = {"populate_by_name": True}

    name: str = Field(..., min_length=1, max_length=100, description="Key name")
    description: str | None = Field(None, max_length=500, description="Key description")
    environment: str = Field(..., description="Environment access (staging/production/all)")
    expires_in_days: int | None = Field(
        None, alias="expiresInDays", gt=0, le=365, description="Expiration in days (optional, max 365)"
    )


class CreateAPIKeyResponse(BaseModel):
    """Response after creating API key"""

    model_config = {"populate_by_name": True}

    key_id: str = Field(..., alias="keyId", description="Unique key ID")
    key: str = Field(..., description="API key (ONLY shown once)")
    name: str = Field(..., description="Key name")
    environment: str = Field(..., description="Environment access")
    created_at: str = Field(..., alias="createdAt", description="Creation timestamp")
    expires_at: str | None = Field(None, alias="expiresAt", description="Expiration timestamp")
    message: str = Field(
        default="API key created successfully. Save this key securely - it won't be shown again.",
        description="Warning message",
    )


class APIKeyListItem(BaseModel):
    """API key list item (without plaintext key)"""

    model_config = {"populate_by_name": True}

    key_id: str = Field(..., alias="keyId", description="Unique key ID")
    name: str = Field(..., description="Key name")
    description: str | None = Field(None, description="Key description")
    environment: str = Field(..., description="Environment access")
    key_prefix: str = Field(..., alias="keyPrefix", description="Key prefix (first 8 chars)")
    created_at: str = Field(..., alias="createdAt", description="Creation timestamp")
    created_by: str = Field(..., alias="createdBy", description="User who created key")
    last_used_at: str | None = Field(None, alias="lastUsedAt", description="Last usage timestamp")
    expires_at: str | None = Field(None, alias="expiresAt", description="Expiration timestamp")
    active: bool = Field(..., description="Whether key is active")


class APIKeyListResponse(BaseModel):
    """Response with list of API keys"""

    model_config = {"populate_by_name": True}

    api_keys: list[APIKeyListItem] = Field(..., alias="apiKeys", description="List of API keys")
    total: int = Field(..., description="Total count")


class APIKeyDetailResponse(BaseModel):
    """Response with single API key details"""

    model_config = {"populate_by_name": True}

    key_id: str = Field(..., alias="keyId", description="Unique key ID")
    name: str = Field(..., description="Key name")
    description: str | None = Field(None, description="Key description")
    environment: str = Field(..., description="Environment access")
    key_prefix: str = Field(..., alias="keyPrefix", description="Key prefix (first 8 chars)")
    created_at: str = Field(..., alias="createdAt", description="Creation timestamp")
    created_by: str = Field(..., alias="createdBy", description="User who created key")
    last_used_at: str | None = Field(None, alias="lastUsedAt", description="Last usage timestamp")
    expires_at: str | None = Field(None, alias="expiresAt", description="Expiration timestamp")
    active: bool = Field(..., description="Whether key is active")


class RevokeAPIKeyResponse(BaseModel):
    """Response after revoking API key"""

    message: str = Field(..., description="Success message")


# ============================================================================
# Helper: Environment Access Validation
# ============================================================================


def validate_environment_access(user: dict, environment: str) -> None:
    """
    Validate user has access to the requested environment.

    Admins can access any environment. Developers can only access
    environments in their environment_access list.

    Args:
        user: Current user dict with role and environment_access
        environment: Requested environment (staging/production/all)

    Raises:
        HTTPException 400: Invalid environment
        HTTPException 403: User doesn't have access to environment
    """
    # Validate environment value
    if environment not in VALID_ENVIRONMENTS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid environment: {environment}. Must be one of: {', '.join(VALID_ENVIRONMENTS)}",
        )

    # Admins can access any environment
    if user.get("role") == "admin":
        return

    # Developers can only access their assigned environments
    user_envs = set(user.get("environment_access", []))

    if environment == "all":
        # Developers cannot create "all" environment keys
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admins can create keys with 'all' environment access",
        )

    if environment not in user_envs:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"You don't have access to the '{environment}' environment",
        )


def can_user_access_key(user: dict, key_environment: str, key_created_by: str | None) -> bool:
    """
    Check if user can access/manage a specific key.

    Admins can access all keys. Developers can access keys they created
    or keys for environments they have access to.

    Args:
        user: Current user dict
        key_environment: Key's environment scope
        key_created_by: User ID who created the key

    Returns:
        True if user can access the key
    """
    # Admins can access all keys
    if user.get("role") == "admin":
        return True

    # Developers can access keys they created
    if key_created_by and key_created_by == user.get("portal_user_id"):
        return True

    # Developers can access keys for their environments
    user_envs = set(user.get("environment_access", []))

    if key_environment == "all":
        return False  # Developers can't access "all" keys

    return key_environment in user_envs


# ============================================================================
# POST /api-keys (Create) - All users with environment validation
# ============================================================================


@router.post("", response_model=CreateAPIKeyResponse, status_code=status.HTTP_201_CREATED)
async def create_api_key(
    request: CreateAPIKeyRequest,
    http_request: Request,
    current_user: dict = Depends(get_current_user),
) -> CreateAPIKeyResponse:
    """
    Create new API key.

    Generates cryptographically secure API key with format:
    lsk_{64 random alphanumeric characters}

    Key is hashed with SHA-256 before storage. Plaintext key is ONLY
    returned in this response and cannot be retrieved later.

    Authorization:
    - Admins: Can create keys for any environment (staging/production/all)
    - Developers: Can only create keys for their assigned environments

    Args:
        request: API key creation request
        current_user: Current user from JWT

    Returns:
        Created API key with plaintext key (shown once)

    Raises:
        400 Bad Request: Invalid environment
        403 Forbidden: User doesn't have access to environment or coder role
    """
    # Block coders from API key endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        # Validate environment access
        validate_environment_access(current_user, request.environment)

        # Generate key with all metadata
        api_key, plaintext_key = api_key_service.generate_key(
            company_id=current_user["company_id"],
            name=request.name,
            description=request.description,
            environment=request.environment,
            created_by=current_user.get("portal_user_id") or current_user.get("user_id"),
            expires_in_days=request.expires_in_days,
        )

        logger.info(
            f"API key created: {api_key.key_id}",
            extra={
                "company_id": api_key.company_id,
                "key_id": api_key.key_id,
                "name": request.name,
                "environment": request.environment,
                "created_by": current_user.get("portal_user_id"),
            },
        )

        # Log activity for audit trail
        activity_service.log_api_key_created(
            company_id=current_user["company_id"],
            user_id=current_user.get("portal_user_id") or current_user.get("user_id"),
            user_email=current_user.get("email", "unknown"),
            key_name=request.name,
            environment=request.environment,
            ip_address=http_request.client.host if http_request.client else None,
        )

        return CreateAPIKeyResponse(
            key_id=api_key.key_id,
            key=plaintext_key,  # ONLY time user sees full key
            name=api_key.name or request.name,
            environment=api_key.environment,
            created_at=api_key.created_at,
            expires_at=api_key.expires_at,
        )

    except HTTPException:
        raise

    except ValueError as e:
        logger.warning(f"Invalid API key request: {e}")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    except Exception as e:
        logger.error(f"Failed to create API key: {e}", exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to create API key: {e}")


# ============================================================================
# GET /api-keys (List) - Filtered by user access
# ============================================================================


@router.get("", response_model=APIKeyListResponse)
async def list_api_keys(
    environment: str | None = None, active_only: bool = True, current_user: dict = Depends(get_current_user)
) -> APIKeyListResponse:
    """
    List API keys for company.

    Authorization:
    - Admins: See all company keys
    - Developers: See keys they created OR keys for their environments

    Args:
        environment: Optional filter by environment (staging/production/all)
        active_only: Only return active keys (default: True)
        current_user: Current user from JWT

    Returns:
        List of API keys (without plaintext keys)
    """
    # Block coders from API key endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        # Get all keys for company
        all_keys = api_key_service.list_keys(
            company_id=current_user["company_id"], active_only=active_only
        )

        # Filter keys based on user access
        # Exclude personal API keys (for MCP ask tool) - they're managed in MCP Setup
        accessible_keys = [
            key for key in all_keys
            if can_user_access_key(current_user, key.environment, key.created_by)
            and not key.is_personal
        ]

        # Additional environment filter if specified
        # When filtering by staging/production, also include "all" keys (they work in that env)
        if environment:
            if environment in ("staging", "production"):
                accessible_keys = [
                    key for key in accessible_keys
                    if key.environment == environment or key.environment == "all"
                ]
            else:
                accessible_keys = [key for key in accessible_keys if key.environment == environment]

        # Sort by created_at descending (newest first)
        accessible_keys.sort(key=lambda k: k.created_at, reverse=True)

        # Convert to response models
        items = [
            APIKeyListItem(
                key_id=key.key_id,
                name=key.name or "Unnamed Key",
                description=key.description,
                environment=key.environment,
                key_prefix=key.key_prefix,
                created_at=key.created_at,
                created_by=key.created_by or "unknown",
                last_used_at=key.last_used_at if key.last_used_at else None,
                expires_at=key.expires_at,
                active=key.status == "active",
            )
            for key in accessible_keys
        ]

        logger.info(
            f"Listed {len(items)} API keys",
            extra={
                "company_id": current_user["company_id"],
                "count": len(items),
                "user_role": current_user.get("role"),
            }
        )

        return APIKeyListResponse(api_keys=items, total=len(items))

    except Exception as e:
        logger.error(f"Failed to list API keys: {e}", exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to list API keys: {e}")


# ============================================================================
# GET /api-keys/:id (Get by ID)
# ============================================================================


@router.get("/{key_id}", response_model=APIKeyDetailResponse)
async def get_api_key(key_id: str, current_user: dict = Depends(get_current_user)) -> APIKeyDetailResponse:
    """
    Get API key details by ID.

    Args:
        key_id: API key ID
        current_user: Current user from JWT

    Returns:
        API key details (without plaintext key)

    Raises:
        404 Not Found: Key not found
        403 Forbidden: User doesn't have access to key or coder role
    """
    # Block coders from API key endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        # Get key
        api_key = api_key_service.get_key(current_user["company_id"], key_id)

        if not api_key:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"API key {key_id} not found")

        # Check access
        if not can_user_access_key(current_user, api_key.environment, api_key.created_by):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You don't have access to this API key"
            )

        return APIKeyDetailResponse(
            key_id=api_key.key_id,
            name=api_key.name or "Unnamed Key",
            description=api_key.description,
            environment=api_key.environment,
            key_prefix=api_key.key_prefix,
            created_at=api_key.created_at,
            created_by=api_key.created_by or "unknown",
            last_used_at=api_key.last_used_at if api_key.last_used_at else None,
            expires_at=api_key.expires_at,
            active=api_key.status == "active",
        )

    except HTTPException:
        raise

    except Exception as e:
        logger.error(f"Failed to get API key {key_id}: {e}", exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to get API key: {e}")


# ============================================================================
# DELETE /api-keys/:id (Revoke)
# ============================================================================


@router.delete("/{key_id}", response_model=RevokeAPIKeyResponse)
async def revoke_api_key(
    key_id: str,
    http_request: Request,
    current_user: dict = Depends(get_current_user),
) -> RevokeAPIKeyResponse:
    """
    Revoke (deactivate) API key.

    Soft delete - key is marked inactive but not deleted from database.
    This preserves audit trail and usage history.

    Args:
        key_id: API key ID
        current_user: Current user from JWT

    Returns:
        Success message

    Raises:
        404 Not Found: Key not found
        403 Forbidden: User doesn't have access to key or coder role
    """
    # Block coders from API key endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        # Get key to check access
        api_key = api_key_service.get_key(current_user["company_id"], key_id)

        if not api_key:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"API key {key_id} not found")

        # Check access
        if not can_user_access_key(current_user, api_key.environment, api_key.created_by):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You don't have access to revoke this API key"
            )

        # Revoke key (soft delete)
        api_key_service.revoke_key(current_user["company_id"], key_id)

        logger.info(
            f"API key revoked: {key_id}",
            extra={"company_id": current_user["company_id"], "key_id": key_id, "revoked_by": current_user["user_id"]},
        )

        # Log activity for audit trail
        activity_service.log_api_key_revoked(
            company_id=current_user["company_id"],
            user_id=current_user.get("portal_user_id") or current_user.get("user_id"),
            user_email=current_user.get("email", "unknown"),
            key_name=api_key.name or key_id,
            ip_address=http_request.client.host if http_request.client else None,
        )

        return RevokeAPIKeyResponse(message=f"API key {key_id} revoked successfully")

    except HTTPException:
        raise

    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))

    except Exception as e:
        logger.error(f"Failed to revoke API key {key_id}: {e}", exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to revoke API key: {e}")


# ============================================================================
# POST /api-keys/:id/rotate (Rotate key)
# ============================================================================


@router.post("/{key_id}/rotate", response_model=CreateAPIKeyResponse)
async def rotate_api_key(
    key_id: str,
    http_request: Request,
    current_user: dict = Depends(get_current_user),
) -> CreateAPIKeyResponse:
    """
    Rotate API key - create new key with same settings, revoke old key.

    This is an atomic operation: if key creation fails, old key is not revoked.
    If revocation fails after creation, the new key is still returned (user can
    manually revoke the old key).

    Args:
        key_id: API key ID to rotate
        current_user: Current user from JWT

    Returns:
        New API key with plaintext key (shown once)

    Raises:
        404 Not Found: Key not found
        403 Forbidden: User doesn't have access to key or coder role
    """
    # Block coders from API key endpoints
    RBACMiddleware.require_developer_or_admin(current_user)

    try:
        # Get existing key
        old_key = api_key_service.get_key(current_user["company_id"], key_id)

        if not old_key:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"API key {key_id} not found")

        # Check access
        if not can_user_access_key(current_user, old_key.environment, old_key.created_by):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You don't have access to rotate this API key"
            )

        # Create new key with same settings
        new_key, plaintext_key = api_key_service.generate_key(
            company_id=current_user["company_id"],
            name=old_key.name,
            description=old_key.description,
            environment=old_key.environment,
            created_by=current_user.get("portal_user_id") or current_user.get("user_id"),
            expires_in_days=None,  # New key doesn't inherit expiration
        )

        # Revoke old key
        try:
            api_key_service.revoke_key(current_user["company_id"], key_id, reason="Rotated")
        except Exception as e:
            logger.warning(f"Failed to revoke old key during rotation: {e}")
            # Continue - new key was created successfully

        logger.info(
            f"API key rotated: {key_id} -> {new_key.key_id}",
            extra={
                "company_id": current_user["company_id"],
                "old_key_id": key_id,
                "new_key_id": new_key.key_id,
                "rotated_by": current_user.get("portal_user_id"),
            },
        )

        # Log activity for audit trail - both revoke old and create new
        ip_address = http_request.client.host if http_request.client else None
        activity_service.log_api_key_revoked(
            company_id=current_user["company_id"],
            user_id=current_user.get("portal_user_id") or current_user.get("user_id"),
            user_email=current_user.get("email", "unknown"),
            key_name=f"{old_key.name or key_id} (rotated)",
            ip_address=ip_address,
        )
        activity_service.log_api_key_created(
            company_id=current_user["company_id"],
            user_id=current_user.get("portal_user_id") or current_user.get("user_id"),
            user_email=current_user.get("email", "unknown"),
            key_name=new_key.name or "Rotated Key",
            environment=new_key.environment,
            ip_address=ip_address,
        )

        return CreateAPIKeyResponse(
            key_id=new_key.key_id,
            key=plaintext_key,  # ONLY time user sees full key
            name=new_key.name or "Rotated Key",
            environment=new_key.environment,
            created_at=new_key.created_at,
            expires_at=new_key.expires_at,
            message="API key rotated successfully. Save this new key securely - it won't be shown again. The old key has been revoked.",
        )

    except HTTPException:
        raise

    except Exception as e:
        logger.error(f"Failed to rotate API key {key_id}: {e}", exc_info=True)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to rotate API key: {e}")
