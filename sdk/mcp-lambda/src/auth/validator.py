"""API key validation for Lambda MCP.

Remove bot token fetching, use user token from Portal
"""

import os

import boto3
import httpx
from aws_lambda_powertools import Logger

logger = Logger(child=True)

# Portal API URL for key validation
PORTAL_API_URL = os.environ.get("PORTAL_API_URL", "https://portal-api.lassare.com")

# Cache the internal secret (fetched once per Lambda instance)
_internal_secret_cache: str | None = None

# Secrets Manager client (reused)
_secrets_client = None


def _get_secrets_client():
    """Get or create Secrets Manager client."""
    global _secrets_client
    if _secrets_client is None:
        _secrets_client = boto3.client("secretsmanager")
    return _secrets_client


def get_internal_secret() -> str:
    """Get the internal secret from Secrets Manager (cached)."""
    global _internal_secret_cache
    if _internal_secret_cache is not None:
        return _internal_secret_cache

    secret_id = os.environ.get("INTERNAL_SECRET_NAME") or os.environ.get("INTERNAL_SECRET_ARN")
    if not secret_id:
        # Derive from ENVIRONMENT as last resort
        env = os.environ.get("ENVIRONMENT", "dev")
        secret_id = f"lassare/{env}/internal-secret"

    try:
        client = _get_secrets_client()
        response = client.get_secret_value(SecretId=secret_id)
        _internal_secret_cache = response["SecretString"]
        return _internal_secret_cache
    except Exception as e:
        logger.error(f"Failed to get internal secret: {e}")
        return "dev-internal-secret"


async def validate_api_key(api_key: str) -> dict | None:
    """Validate API key and return context.

    Args:
        api_key: The API key to validate

    Returns:
        API context dict if valid, None if invalid
    """
    if not api_key:
        return None

    # Validate with Portal API
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"{PORTAL_API_URL}/internal/validate-key",
                json={"api_key": api_key},
                headers={
                    "Content-Type": "application/json",
                    "X-Internal-Secret": get_internal_secret(),
                },
            )

            if response.status_code != 200:
                logger.warning(f"Key validation failed: {response.status_code}")
                return None

            data = response.json()

            # Check if key was valid
            if not data.get("valid", False):
                logger.warning("API key validation returned invalid")
                return None

    except Exception as e:
        logger.error(f"Key validation error: {e}")
        return None

    # Use user's encrypted slack_access_token from Portal (not bot token)
    # The token is encrypted and will be passed to Questions API which decrypts it
    slack_access_token = data.get("slack_access_token")

    # Build context
    return {
        "api_key": api_key,
        "organization_id": data.get("organization_id"),
        "user_id": data.get("user_id"),
        "scopes": data.get("scopes", []),
        "slack_user_id": data.get("slack_user_id"),
        "slack_access_token": slack_access_token,  # Encrypted user token
    }


def check_tool_access(api_context: dict, tool_name: str) -> bool:
    """Check if API context allows access to a tool.

    Args:
        api_context: The API context
        tool_name: The tool name

    Returns:
        True if access allowed
    """
    scopes = api_context.get("scopes", [])

    if tool_name == "ask":
        # ask requires questions:write scope, Slack user ID, and access token
        return (
            "questions:write" in scopes and
            bool(api_context.get("slack_user_id")) and
            bool(api_context.get("slack_access_token"))
        )

    elif tool_name == "pause_for_human":
        return "approvals:write" in scopes

    return False
