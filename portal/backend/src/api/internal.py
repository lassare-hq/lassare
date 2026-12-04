"""
Internal API endpoints for service-to-service communication.

These endpoints are protected by X-Internal-Secret header and are not
exposed to end users. Used by MCP Lambda, Gateway, and other internal services.
"""

import os

import bcrypt
import boto3
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from portal.backend.src.repositories.api_key_repo import APIKeyRepository
from portal.backend.src.repositories.company_repo import CompanyRepository
from portal.backend.src.repositories.user_repo import UserRepository
from portal.backend.src.utils.logging_config import setup_lambda_logging

logger = setup_lambda_logging()

router = APIRouter(prefix="/internal", tags=["Internal"])

# Cache the internal secret (fetched once per Lambda instance)
_internal_secret_cache: str | None = None


def get_internal_secret() -> str:
    """Get the internal secret from Secrets Manager (cached)."""
    global _internal_secret_cache
    if _internal_secret_cache is not None:
        return _internal_secret_cache

    # Check for direct env var first (for local dev)
    direct_secret = os.environ.get("INTERNAL_SECRET")
    if direct_secret:
        _internal_secret_cache = direct_secret
        return direct_secret

    # Then try Secrets Manager (by name or ARN)
    secret_id = os.environ.get("INTERNAL_SECRET_NAME") or os.environ.get("INTERNAL_SECRET_ARN")
    if not secret_id:
        # Derive from ENVIRONMENT as last resort
        env = os.environ.get("ENVIRONMENT", "dev")
        secret_id = f"lassare/{env}/internal-secret"

    try:
        client = boto3.client("secretsmanager")
        response = client.get_secret_value(SecretId=secret_id)
        _internal_secret_cache = response["SecretString"]
        return _internal_secret_cache
    except Exception as e:
        logger.error(f"Failed to get internal secret: {e}")
        return "dev-internal-secret"


class ValidateKeyRequest(BaseModel):
    """Request to validate an API key."""
    api_key: str  # Full API key (not hash)


class ValidateKeyResponse(BaseModel):
    """Response with API key context."""
    valid: bool
    organization_id: str | None = None
    user_id: str | None = None
    scopes: list[str] = []
    slack_user_id: str | None = None
    ask_message_cleanup: str = "daily"  # When to delete answered questions: never, immediate, hourly, daily
    timezone: str = "UTC"  # Company timezone for daily cleanup (next midnight in this timezone)
    # Note: slack_access_token removed - ask tool now uses bot token looked up by company_id


def verify_internal_secret(x_internal_secret: str = Header(...)) -> None:
    """Verify the internal secret header."""
    expected_secret = get_internal_secret()
    if x_internal_secret != expected_secret:
        raise HTTPException(status_code=403, detail="Invalid internal secret")


@router.post("/validate-key", response_model=ValidateKeyResponse)
async def validate_key(
    request: ValidateKeyRequest,
    x_internal_secret: str = Header(...),
) -> ValidateKeyResponse:
    """
    Validate an API key and return context for MCP Lambda.

    This endpoint is called by the MCP Lambda to validate API keys
    and get the necessary context (scopes, Slack config).

    Args:
        request: Contains the full API key
        x_internal_secret: Internal secret for service-to-service auth

    Returns:
        ValidateKeyResponse with key context or valid=False
    """
    # Verify internal secret
    verify_internal_secret(x_internal_secret)

    api_key = request.api_key

    # Validate format
    if not api_key.startswith("lsk_") or len(api_key) != 68:
        logger.warning("Invalid API key format")
        return ValidateKeyResponse(valid=False)

    # Extract prefix for lookup
    key_prefix = api_key[:8]

    try:
        # Look up key by prefix
        api_key_repo = APIKeyRepository()
        stored_key = api_key_repo.get_by_prefix(key_prefix)

        if not stored_key:
            logger.warning(f"API key not found for prefix: {key_prefix}")
            return ValidateKeyResponse(valid=False)

        # Verify with bcrypt
        if not bcrypt.checkpw(api_key.encode("utf-8"), stored_key.hashed_key.encode("utf-8")):
            logger.warning(f"API key hash mismatch for key_id: {stored_key.key_id}")
            return ValidateKeyResponse(valid=False)

        # Check if active
        if stored_key.status != "active":
            logger.warning(f"API key not active: {stored_key.key_id}")
            return ValidateKeyResponse(valid=False)

        # Get company timezone
        company_repo = CompanyRepository()
        company = company_repo.get_by_id(stored_key.company_id)

        company_timezone = "UTC"  # Default
        if company:
            company_timezone = company.timezone or "UTC"

        # Get user who created the key for Slack config
        slack_user_id = None
        ask_message_cleanup = "daily"  # Default
        user_id = stored_key.created_by

        if user_id:
            user_repo = UserRepository()
            user = user_repo.get(stored_key.company_id, user_id)
            if user:
                slack_user_id = user.slack_user_id
                ask_message_cleanup = user.ask_message_cleanup

        # Determine scopes based on Slack setup
        # Note: Bot token availability checked at runtime when sending DM
        scopes = ["approvals:write"]
        # User needs slack_user_id for ask tool (bot token looked up by company_id at runtime)
        if slack_user_id:
            scopes.append("questions:write")

        logger.info(
            f"API key validated: {stored_key.key_id}",
            extra={
                "company_id": stored_key.company_id,
                "scopes": scopes,
                "has_slack_user_id": slack_user_id is not None,
            }
        )

        # Update last_used_at
        api_key_repo.update_last_used(stored_key.company_id, stored_key.key_id)

        return ValidateKeyResponse(
            valid=True,
            organization_id=stored_key.company_id,
            user_id=user_id,
            scopes=scopes,
            slack_user_id=slack_user_id,
            ask_message_cleanup=ask_message_cleanup,
            timezone=company_timezone,
        )

    except Exception as e:
        logger.error(f"Error validating API key: {e}", exc_info=True)
        return ValidateKeyResponse(valid=False)
