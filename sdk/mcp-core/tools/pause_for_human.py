"""Pause for human tool definition for approval workflows.

Updated to use SDK directly instead of custom polling.
Fixed parameter mismatch - use api_key (not api_token), ws_url only for WebSocket.
"""

from typing import Any, Optional

from .base import BaseTool


class PauseForHumanTool(BaseTool):
    """
    Tool for requesting human approval before proceeding.

    Creates an approval request via the Gateway API and blocks
    until approved, rejected, or timeout occurs.

    Now uses the Lassare SDK (WebSocket or REST) directly.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        ws_url: str = "wss://ws.lassare.com",
        api_url: str = "https://api.lassare.com",
        use_websocket: bool = True,
        project_id: Optional[str] = None,
        policy_id: Optional[str] = None,
    ):
        """
        Initialize the pause_for_human tool.

        Args:
            api_key: Lassare API key (lsk_xxx format)
            ws_url: Gateway WebSocket URL (for WebSocket mode)
            api_url: Gateway REST API URL (for REST fallback mode)
            use_websocket: Whether to use WebSocket (True) or REST polling (False)
            project_id: Default project ID for requests
            policy_id: Default policy ID for requests
        """
        self._api_key = api_key
        self._ws_url = ws_url
        self._api_url = api_url
        self._use_websocket = use_websocket
        self._project_id = project_id
        self._policy_id = policy_id
        self._client = None

    @property
    def name(self) -> str:
        return "pause_for_human"

    @property
    def description(self) -> str:
        return (
            "Pause execution and request human approval before proceeding. "
            "Use this for risky actions like deployments, deletions, or "
            "sending emails. The approver can approve or reject the action. "
            "The tool blocks until a decision is made or timeout occurs."
        )

    @property
    def input_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "description": "Description of the action requiring approval",
                    "maxLength": 3000,
                },
                "context": {
                    "type": "string",
                    "description": "Additional context about why approval is needed",
                    "maxLength": 3000,
                },
                "timeout_seconds": {
                    "type": "integer",
                    "description": "How long to wait for approval (default: 3600, max: 86400)",
                    "default": 3600,
                    "minimum": 60,
                    "maximum": 86400,
                },
                "metadata": {
                    "type": "object",
                    "description": "Optional metadata (project, environment, etc.)",
                    "additionalProperties": {"type": "string"},
                },
                "project_id": {
                    "type": "string",
                    "description": "Project ID (overrides default)",
                },
                "policy_id": {
                    "type": "string",
                    "description": "Policy ID (overrides default)",
                },
            },
            "required": ["action"],
        }

    def _get_client(self):
        """Get or create SDK client (lazy initialization).

        Fixed to use correct SDK parameters:
        - WebSocketClient: ws_url, api_key
        - LassareClient: api_url, api_token (for REST fallback)
        """
        if self._client is not None:
            return self._client

        if self._use_websocket:
            try:
                from lassare import LassareWebSocketClient
                self._client = LassareWebSocketClient(
                    ws_url=self._ws_url,
                    api_key=self._api_key,
                )
            except ImportError:
                # Fall back to REST if websockets not installed
                from lassare import LassareClient
                self._client = LassareClient(
                    api_url=self._api_url,
                    api_token=self._api_key,  # REST client uses api_token param
                )
        else:
            from lassare import LassareClient
            self._client = LassareClient(
                api_url=self._api_url,
                api_token=self._api_key,  # REST client uses api_token param
            )

        return self._client

    async def execute(
        self,
        action: str,
        context: Optional[str] = None,
        timeout_seconds: int = 3600,
        metadata: Optional[dict] = None,
        project_id: Optional[str] = None,
        policy_id: Optional[str] = None,
        **kwargs,
    ) -> Any:
        """
        Execute the pause_for_human tool.

        Uses the Lassare SDK (WebSocket or REST) to create an approval
        request and block until a decision is made.

        Returns:
            dict with status ('approved', 'rejected', 'expired'),
            request_id, and decision details
        """
        from lassare import PauseRequest, Urgency

        client = self._get_client()

        # Build the pause request
        request = PauseRequest(
            project_id=project_id or self._project_id or "",
            policy_id=policy_id or self._policy_id or "",
            payload=metadata or {},
            title=action,
            description=context,
            urgency=Urgency.NORMAL,
        )

        # Use WebSocket client's async method if available
        if hasattr(client, 'pause_for_human_async'):
            response = await client.pause_for_human_async(request, timeout=timeout_seconds)
        else:
            # REST client is synchronous - run in thread pool
            import asyncio
            loop = asyncio.get_event_loop()
            response = await loop.run_in_executor(
                None,
                lambda: client.pause_for_human(request, timeout=timeout_seconds)
            )

        return {
            "status": response.status.value,
            "request_id": response.request_id,
            "decision": response.decision,
            "decided_by": response.decided_by,
            "comment": response.comment,
            "decided_at": response.decided_at,
        }

    async def close(self):
        """Close the SDK client connection."""
        if self._client and hasattr(self._client, 'close'):
            if hasattr(self._client.close, '__await__'):
                await self._client.close()
            else:
                self._client.close()
        self._client = None
