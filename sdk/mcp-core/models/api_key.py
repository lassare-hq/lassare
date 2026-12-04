"""API key cache model for Cloudflare KV."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field


class APIKeyCache(BaseModel):
    """
    Cached API key data synced from Portal.
    Stored in Cloudflare KV with key: key_{hash}
    TTL: 600 seconds (10 min, refreshed by sync)
    """
    key_hash: str = Field(..., description="SHA-256 hash of API key")
    organization_id: str
    user_id: str = Field(..., description="API key owner")

    # Permissions
    scopes: list[str] = Field(..., description="e.g., ['questions:write', 'questions:read']")

    # Rate limiting
    rate_limit_remaining: int = Field(..., description="Per-minute limit")

    # Slack config (for sending DMs)
    slack_workspace_id: Optional[str] = None
    slack_user_id: Optional[str] = Field(None, description="User's Slack ID for DMs")
    slack_bot_token: Optional[str] = Field(None, description="Encrypted bot token")
    slack_channel_id: Optional[str] = Field(None, description="Cached DM channel ID")

    # Metadata
    synced_at: datetime
    expires_at: datetime

    def has_slack_configured(self) -> bool:
        """Check if Slack is configured for this user."""
        return bool(self.slack_user_id and self.slack_bot_token)

    def can_use_ask(self) -> bool:
        """Check if this API key can use the ask tool."""
        return "questions:write" in self.scopes and self.has_slack_configured()
