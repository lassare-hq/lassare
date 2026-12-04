"""
Developer Quick Setup API Endpoints

Developer Quick Setup for MCP ask tool.

This provides a simplified onboarding flow for developers/coders to:
1. Create a personal API key (user-scoped)
2. Connect Slack (reuses notification slack_user_id)
3. Get MCP configuration snippet

Endpoints:
- GET /developer-setup: Get current setup status
- POST /developer-setup/api-key: Create personal API key
- POST /developer-setup/slack: Connect Slack
- GET /developer-setup/config: Get MCP config snippet
"""

import logging
import os
from datetime import UTC, datetime

import boto3
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from portal.backend.src.api.dependencies import get_current_user
from portal.backend.src.config import get_portal_settings
from portal.backend.src.repositories.api_key_repo import APIKeyRepository
from portal.backend.src.repositories.company_repo import CompanyRepository
from portal.backend.src.repositories.user_repo import UserRepository
from portal.backend.src.services.agent_config_service import get_supported_agents
from portal.backend.src.services.activity_service import activity_service
from portal.backend.src.services.api_key_service import APIKeyService
from portal.backend.src.utils.exceptions import BadRequestError, InternalServerError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/developer-setup", tags=["Developer Quick Setup"])

# Repositories and services
api_key_repo = APIKeyRepository()
api_key_service = APIKeyService(api_key_repo)
user_repo = UserRepository()
company_repo = CompanyRepository()


# ============================================================================
# Response Models
# ============================================================================


class SetupStatusResponse(BaseModel):
    """Current setup status for developer."""

    model_config = {"populate_by_name": True}

    has_personal_api_key: bool = Field(..., alias="hasPersonalApiKey")
    api_key_prefix: str | None = Field(None, alias="apiKeyPrefix", description="First 8 chars of API key (e.g., lsk_abc1)")
    has_company_slack: bool = Field(..., alias="hasCompanySlack", description="Whether company has Slack workspace connected")
    has_slack_connected: bool = Field(..., alias="hasSlackConnected", description="Whether user has personal Slack connected")
    slack_user_id: str | None = Field(None, alias="slackUserId")
    slack_display_name: str | None = Field(None, alias="slackDisplayName", description="Slack display name")
    mcp_url: str = Field(..., alias="mcpUrl", description="MCP server URL")
    setup_complete: bool = Field(..., alias="setupComplete")
    company_id: str = Field(..., alias="companyId", description="Company ID for inline Slack setup")
    ask_message_cleanup: str = Field("daily", alias="askMessageCleanup", description="When to delete answered questions: never, immediate, daily")


class CreateAPIKeyResponse(BaseModel):
    """Response for personal API key creation."""

    model_config = {"populate_by_name": True}

    api_key_id: str = Field(..., alias="apiKeyId")
    api_key: str = Field(..., alias="apiKey", description="The actual API key (only shown once)")
    created_at: str = Field(..., alias="createdAt")


class MCPConfigResponse(BaseModel):
    """MCP configuration snippet for Claude Code."""

    model_config = {"populate_by_name": True}

    config_snippet: str = Field(..., alias="configSnippet", description="JSON config for MCP")
    mcp_url: str = Field(..., alias="mcpUrl")
    instructions: str = Field(..., description="Setup instructions")


# ============================================================================
# GET /developer-setup - Get Setup Status
# ============================================================================


@router.get("", response_model=SetupStatusResponse)
async def get_setup_status(
    current_user: dict = Depends(get_current_user),
) -> SetupStatusResponse:
    """
    Get current setup status for developer.

    Shows what steps are complete and what's remaining.

    Args:
        current_user: Current authenticated user

    Returns:
        Current setup status
    """
    try:
        company_id = current_user["company_id"]
        # Use portal_user_id for DynamoDB lookups (not Cognito user_id)
        user_id = current_user.get("portal_user_id") or current_user["user_id"]

        # Get user record for slack_user_id and display name
        user = user_repo.get(company_id, user_id)
        slack_user_id = user.slack_user_id if user else None
        slack_display_name = user.slack_display_name if user else None
        ask_message_cleanup = user.ask_message_cleanup if user else "1h"

        # Check for personal API key and get its prefix
        personal_api_key_id = user.personal_api_key_id if user else None
        has_personal_api_key = personal_api_key_id is not None
        api_key_prefix = None
        if personal_api_key_id:
            api_key = api_key_repo.get_by_id(company_id, personal_api_key_id)
            if api_key:
                api_key_prefix = api_key.key_prefix

        company = company_repo.get(company_id)
        # Check if company has Slack AND Gateway workspace auth is active with a token
        has_company_slack = False
        if company and company.slack_workspace_id:
            try:
                settings = get_portal_settings()
                dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
                gateway_table = dynamodb.Table(settings.gateway_table_name)
                gw_response = gateway_table.get_item(
                    Key={"PK": f"SLACK#{company.slack_workspace_id}", "SK": "AUTH"}
                )
                workspace_auth = gw_response.get("Item")
                has_company_slack = bool(
                    workspace_auth
                    and workspace_auth.get("auth_status") == "active"
                    and workspace_auth.get("bot_token_arn")
                )
            except Exception as e:
                logger.warning(f"Failed to check Gateway workspace auth: {e}")
                # Fall back to trusting the Portal record
                has_company_slack = True

        # MCP server URL
        mcp_url = os.getenv("MCP_URL", "https://mcp.lassare.com")

        # Setup is complete when both API key and Slack are configured
        setup_complete = has_personal_api_key and slack_user_id is not None

        logger.info(
            "Developer setup status checked",
            extra={
                "user_id": user_id,
                "has_api_key": has_personal_api_key,
                "has_company_slack": has_company_slack,
                "has_slack": slack_user_id is not None,
            },
        )

        return SetupStatusResponse(
            has_personal_api_key=has_personal_api_key,
            api_key_prefix=api_key_prefix,
            has_company_slack=has_company_slack,
            has_slack_connected=slack_user_id is not None,
            slack_user_id=slack_user_id,
            slack_display_name=slack_display_name,
            mcp_url=mcp_url,
            setup_complete=setup_complete,
            company_id=company_id,
            ask_message_cleanup=ask_message_cleanup,
        )

    except Exception as e:
        logger.error(f"Failed to get setup status: {e}", exc_info=True)
        raise InternalServerError(
            message="Failed to get setup status",
            details={"error": str(e)},
        )


# ============================================================================
# POST /developer-setup/api-key - Create Personal API Key
# ============================================================================


@router.post("/api-key", response_model=CreateAPIKeyResponse, status_code=status.HTTP_201_CREATED)
async def create_personal_api_key(
    current_user: dict = Depends(get_current_user),
) -> CreateAPIKeyResponse:
    """
    Create a personal API key for MCP ask tool.

    This creates a user-scoped API key with limited permissions:
    - questions:write scope only
    - Tied to user's slack_user_id

    If user already has a personal API key, returns error.
    Use DELETE first to revoke and create new.

    Args:
        current_user: Current authenticated user

    Returns:
        The created API key (shown only once)
    """
    try:
        company_id = current_user["company_id"]
        # Use portal_user_id for DynamoDB lookups (not Cognito user_id)
        user_id = current_user.get("portal_user_id") or current_user["user_id"]

        # Get user to check for existing key
        user = user_repo.get(company_id, user_id)
        if not user:
            raise BadRequestError(
                message="User not found",
                details={"user_id": user_id},
            )

        # Auto-revoke existing key if present (for regeneration)
        if user.personal_api_key_id:
            logger.info(
                "Auto-revoking existing personal API key",
                extra={
                    "user_id": user_id,
                    "old_key_id": user.personal_api_key_id,
                },
            )
            api_key_repo.delete(company_id, user.personal_api_key_id)
            user_repo.update_personal_api_key(company_id, user_id, None)

        # Generate API key using the service (handles bcrypt hashing)
        api_key, api_key_secret = api_key_service.generate_key(
            company_id=company_id,
            name=f"Personal MCP Key - {user.email}",
            description="Personal API key for MCP ask tool",
            environment="all",  # Personal keys work in all environments
            created_by=user_id,
        )

        api_key_id = api_key.key_id
        now = datetime.now(UTC).isoformat()

        # Update the key with personal-specific fields
        api_key_repo.update_personal_fields(
            company_id=company_id,
            key_id=api_key_id,
            user_id=user_id,
            is_personal=True,
            scopes=["questions:write"],
        )

        # Update user with personal_api_key_id
        user_repo.update_personal_api_key(company_id, user_id, api_key_id)

        logger.info(
            "Personal API key created",
            extra={
                "user_id": user_id,
                "key_id": api_key_id,
            },
        )

        # Log activity
        activity_service.log_api_key_created(
            company_id=company_id,
            user_id=user_id,
            user_email=user.email,
            key_name=f"Personal MCP Key - {user.email}",
        )

        return CreateAPIKeyResponse(
            api_key_id=api_key_id,
            api_key=api_key_secret,  # Only shown once
            created_at=now,
        )

    except (BadRequestError, HTTPException):
        raise
    except Exception as e:
        logger.error(f"Failed to create personal API key: {e}", exc_info=True)
        raise InternalServerError(
            message="Failed to create API key",
            details={"error": str(e)},
        )


# ============================================================================
# DELETE /developer-setup/api-key - Revoke Personal API Key
# ============================================================================


@router.delete("/api-key", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_personal_api_key(
    current_user: dict = Depends(get_current_user),
):
    """
    Revoke personal API key.

    Args:
        current_user: Current authenticated user
    """
    try:
        company_id = current_user["company_id"]
        # Use portal_user_id for DynamoDB lookups (not Cognito user_id)
        user_id = current_user.get("portal_user_id") or current_user["user_id"]

        user = user_repo.get(company_id, user_id)
        if not user or not user.personal_api_key_id:
            raise BadRequestError(
                message="No personal API key to revoke",
                details={"user_id": user_id},
            )

        # Delete the API key
        api_key_repo.delete(company_id, user.personal_api_key_id)

        # Clear user's personal_api_key_id
        user_repo.update_personal_api_key(company_id, user_id, None)

        logger.info(
            "Personal API key revoked",
            extra={
                "user_id": user_id,
                "key_id": user.personal_api_key_id,
            },
        )

        # Log activity
        activity_service.log_api_key_revoked(
            company_id=company_id,
            user_id=user_id,
            user_email=user.email,
            key_name=f"Personal MCP Key - {user.email}",
        )

    except (BadRequestError, HTTPException):
        raise
    except Exception as e:
        logger.error(f"Failed to revoke personal API key: {e}", exc_info=True)
        raise InternalServerError(
            message="Failed to revoke API key",
            details={"error": str(e)},
        )


# ============================================================================
# PUT /developer-setup/preferences - Update Preferences
# ============================================================================


class UpdatePreferencesRequest(BaseModel):
    """Request body for updating developer preferences."""

    model_config = {"populate_by_name": True}

    ask_message_cleanup: str = Field(..., alias="askMessageCleanup", description="When to delete answered questions: never, immediate, 1h, 24h")


@router.put("/preferences")
async def update_preferences(
    request: UpdatePreferencesRequest,
    current_user: dict = Depends(get_current_user),
) -> dict:
    """
    Update developer setup preferences.

    Args:
        request: Preferences to update
        current_user: Current authenticated user

    Returns:
        Success status
    """
    try:
        company_id = current_user["company_id"]
        user_id = current_user.get("portal_user_id") or current_user["user_id"]

        # Validate cleanup option
        valid_options = ("never", "immediate", "hourly", "daily")
        if request.ask_message_cleanup not in valid_options:
            raise BadRequestError(
                message="Invalid cleanup option",
                details={"valid_options": list(valid_options)},
            )

        # Update user preferences
        user_repo.update(company_id, user_id, {"askMessageCleanup": request.ask_message_cleanup})

        logger.info(
            "Developer preferences updated",
            extra={
                "user_id": user_id,
                "ask_message_cleanup": request.ask_message_cleanup,
            },
        )

        return {"success": True}

    except BadRequestError:
        raise
    except Exception as e:
        logger.error(f"Failed to update preferences: {e}", exc_info=True)
        raise InternalServerError(
            message="Failed to update preferences",
            details={"error": str(e)},
        )


# ============================================================================
# GET /developer-setup/config - Get MCP Config Snippet
# ============================================================================


@router.get("/config", response_model=MCPConfigResponse)
async def get_mcp_config(
    agent: str | None = None,
    current_user: dict = Depends(get_current_user),
) -> MCPConfigResponse:
    """
    Get MCP configuration snippet for specified agent.

    Returns a ready-to-use config snippet that can be copied
    to the appropriate config file for the agent.

    Args:
        agent: Agent identifier (claude-code, cursor, copilot, gemini, other)
               If not specified, returns Claude Code format for backwards compatibility.
        current_user: Current authenticated user

    Returns:
        MCP config snippet and instructions
    """
    try:
        company_id = current_user["company_id"]

        # MCP server URL
        mcp_url = os.getenv("MCP_URL", "https://mcp.lassare.com")

        # Agent-specific config snippets
        agent_configs = {
            "claude-code": {
                "file": ".mcp.json",
                "snippet": f'''{{
  "mcpServers": {{
    "lassare": {{
      "type": "http",
      "url": "{mcp_url}/mcp",
      "timeout": 900000,
      "headers": {{
        "Authorization": "Bearer YOUR_API_KEY"
      }}
    }}
  }}
}}''',
            },
            "cursor": {
                "file": ".cursor/mcp.json",
                "snippet": f'''{{
  "mcpServers": {{
    "lassare": {{
      "type": "http",
      "url": "{mcp_url}/mcp",
      "timeout": 900000,
      "headers": {{
        "Authorization": "Bearer YOUR_API_KEY"
      }}
    }}
  }}
}}''',
            },
            "copilot": {
                "file": ".vscode/mcp.json",
                "snippet": f'''{{
  "inputs": [
    {{
      "type": "promptString",
      "id": "lassare-api-key",
      "description": "Lassare API key (from portal.lassare.com → Agent Setup)",
      "password": true
    }}
  ],
  "servers": {{
    "lassare": {{
      "type": "sse",
      "url": "{mcp_url}/mcp",
      "headers": {{
        "Authorization": "Bearer ${{input:lassare-api-key}}"
      }}
    }}
  }}
}}''',
            },
            "gemini": {
                "file": ".gemini/settings.json",
                "snippet": f'''{{
  "mcpServers": {{
    "lassare": {{
      "type": "http",
      "url": "{mcp_url}/mcp",
      "timeout": 900000,
      "headers": {{
        "Authorization": "Bearer YOUR_API_KEY"
      }}
    }}
  }}
}}''',
            },
            "other": {
                "file": "Your agent's MCP config file",
                "snippet": f'''{{
  "mcpServers": {{
    "lassare": {{
      "type": "http",
      "url": "{mcp_url}/mcp",
      "timeout": 900000,
      "headers": {{
        "Authorization": "Bearer YOUR_API_KEY"
      }}
    }}
  }}
}}''',
            },
        }

        # Default to claude-code for backwards compatibility
        agent_key = agent if agent in agent_configs else "claude-code"
        config = agent_configs[agent_key]

        instructions = f"""## MCP Setup Instructions

1. Copy the config to `{config['file']}`
2. Replace `YOUR_API_KEY` with your personal API key
3. Restart your agent to load the new server

**Available tool:**
- `ask`: Ask a freeform question and get answers via Slack DM

**For approvals**: Use the Lassare SDK (`pip install lassare` or `npm install lassare`) with `pause_for_human()`.

**Need help?** See https://docs.lassare.com/mcp/quick-setup
"""

        return MCPConfigResponse(
            config_snippet=config["snippet"],
            mcp_url=mcp_url,
            instructions=instructions,
        )

    except Exception as e:
        logger.error(f"Failed to get MCP config: {e}", exc_info=True)
        raise InternalServerError(
            message="Failed to get MCP config",
            details={"error": str(e)},
        )


# ============================================================================
# GET /developer-setup/agents - List Supported Agents
# ============================================================================


class AgentInfo(BaseModel):
    """Information about a supported agent."""

    id: str = Field(..., description="Agent identifier (e.g., 'claude-code')")
    name: str = Field(..., description="Display name (e.g., 'Claude Code')")
    icon: str = Field(..., description="Icon identifier for frontend")


class AgentsListResponse(BaseModel):
    """List of supported agents."""

    agents: list[AgentInfo] = Field(..., description="List of supported agents")


@router.get("/agents", response_model=AgentsListResponse)
async def list_supported_agents(
    current_user: dict = Depends(get_current_user),
) -> AgentsListResponse:
    """
    List supported AI coding agents for configuration download.

    Returns list of agents with their display names and icons.
    """
    agents = get_supported_agents()
    return AgentsListResponse(agents=[AgentInfo(**a) for a in agents])
