"""
Cloudflare KV API Client

Push sync from Portal to Cloudflare Worker.

Portal pushes API key and Slack config updates to the Cloudflare Worker's
/internal/sync endpoint. This keeps the Worker's KV cache in sync with
Portal's source of truth.

Sync events:
- API key created/updated/revoked
- Slack config changed
"""

import hashlib
import logging
import os
from datetime import datetime, UTC

import httpx

logger = logging.getLogger(__name__)

# Cloudflare Worker URL from environment
CLOUDFLARE_WORKER_URL = os.getenv("MCP_URL", "https://mcp.lassare.com")
PORTAL_SYNC_SECRET = os.getenv("PORTAL_SYNC_SECRET", "")


class CloudflareKVClient:
    """
    Client for syncing data to Cloudflare Worker KV.

    Create Cloudflare KV API client

    The Worker exposes /internal/sync endpoint that accepts:
    - API key updates
    - API key deletions
    - Slack config updates
    """

    def __init__(self, worker_url: str = None, sync_secret: str = None):
        """Initialize the client.

        Args:
            worker_url: Cloudflare Worker URL (defaults to env var)
            sync_secret: Secret for authenticating sync requests
        """
        self.worker_url = worker_url or CLOUDFLARE_WORKER_URL
        self.sync_secret = sync_secret or PORTAL_SYNC_SECRET

    async def sync_api_key(
        self,
        api_key: str,
        organization_id: str,
        user_id: str,
        scopes: list[str],
        slack_user_id: str | None = None,
        slack_bot_token: str | None = None,
        slack_channel_id: str | None = None,
        rate_limit_remaining: int = 100,
        ask_message_cleanup: str | None = None,
    ) -> bool:
        """
        Sync API key data to Cloudflare Worker.

        Implement push on API key create/revoke

        Args:
            api_key: The raw API key (will be hashed)
            organization_id: Organization ID
            user_id: User ID
            scopes: List of permission scopes
            slack_user_id: Optional Slack user ID for ask tool
            slack_bot_token: Optional Slack bot token
            slack_channel_id: Optional Slack channel ID
            rate_limit_remaining: Remaining rate limit
            ask_message_cleanup: When to delete answered questions (never, immediate, 1h, 24h)

        Returns:
            True if sync succeeded
        """
        key_hash = self._hash_key(api_key)

        # Build cache data
        now = datetime.now(UTC)
        expires_at = datetime.fromtimestamp(
            now.timestamp() + 600, tz=UTC  # 10 minute TTL
        )

        data = {
            "key_hash": key_hash,
            "organization_id": organization_id,
            "user_id": user_id,
            "scopes": scopes,
            "rate_limit_remaining": rate_limit_remaining,
            "synced_at": now.isoformat(),
            "expires_at": expires_at.isoformat(),
        }

        # Add Slack config if available
        if slack_user_id:
            data["slack_user_id"] = slack_user_id
        if slack_bot_token:
            data["slack_bot_token"] = slack_bot_token
        if slack_channel_id:
            data["slack_channel_id"] = slack_channel_id

        # Add message cleanup preference
        if ask_message_cleanup:
            data["ask_message_cleanup"] = ask_message_cleanup

        return await self._push_sync(
            sync_type="api_key_update",
            key_hash=key_hash,
            data=data,
        )

    async def delete_api_key(self, api_key: str) -> bool:
        """
        Delete API key from Cloudflare Worker KV.

        Implement push on API key revoke

        Args:
            api_key: The raw API key (will be hashed)

        Returns:
            True if sync succeeded
        """
        key_hash = self._hash_key(api_key)

        return await self._push_sync(
            sync_type="api_key_delete",
            key_hash=key_hash,
        )

    async def sync_slack_config(
        self,
        api_key: str,
        slack_user_id: str,
        slack_bot_token: str,
        slack_channel_id: str | None = None,
    ) -> bool:
        """
        Sync Slack configuration to Cloudflare Worker.

        Implement push on Slack config change

        This updates an existing API key's Slack configuration.

        Args:
            api_key: The raw API key
            slack_user_id: Slack user ID
            slack_bot_token: Slack bot token
            slack_channel_id: Optional channel ID

        Returns:
            True if sync succeeded
        """
        key_hash = self._hash_key(api_key)

        data = {
            "slack_user_id": slack_user_id,
            "slack_bot_token": slack_bot_token,
        }
        if slack_channel_id:
            data["slack_channel_id"] = slack_channel_id

        return await self._push_sync(
            sync_type="slack_config_update",
            key_hash=key_hash,
            data=data,
        )

    async def _push_sync(
        self,
        sync_type: str,
        key_hash: str,
        data: dict = None,
    ) -> bool:
        """
        Push sync event to Cloudflare Worker.

        Args:
            sync_type: Type of sync (api_key_update, api_key_delete, slack_config_update)
            key_hash: Hashed API key
            data: Data to sync (for updates)

        Returns:
            True if sync succeeded
        """
        payload = {
            "type": sync_type,
            "key_hash": key_hash,
        }
        if data:
            payload["data"] = data

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.post(
                    f"{self.worker_url}/internal/sync",
                    json=payload,
                    headers={
                        "Authorization": f"Bearer {self.sync_secret}",
                        "Content-Type": "application/json",
                    },
                )

                if response.status_code == 200:
                    logger.info(
                        "Cloudflare sync succeeded",
                        extra={
                            "sync_type": sync_type,
                            "key_hash": key_hash[:16] + "...",
                        },
                    )
                    return True
                else:
                    logger.warning(
                        f"Cloudflare sync failed: {response.status_code}",
                        extra={
                            "sync_type": sync_type,
                            "response": response.text[:200],
                        },
                    )
                    return False

        except httpx.TimeoutException:
            logger.warning(f"Cloudflare sync timed out for {sync_type}")
            return False
        except Exception as e:
            logger.error(f"Cloudflare sync error: {e}", exc_info=True)
            return False

    def _hash_key(self, api_key: str) -> str:
        """Hash an API key."""
        return hashlib.sha256(api_key.encode()).hexdigest()


# Singleton instance for convenience
_cloudflare_client: CloudflareKVClient | None = None


def get_cloudflare_client() -> CloudflareKVClient:
    """Get or create the Cloudflare KV client singleton."""
    global _cloudflare_client
    if _cloudflare_client is None:
        _cloudflare_client = CloudflareKVClient()
    return _cloudflare_client
