"""MCP server with ask and approve tools for Lambda.

Architecture (2026-01):
- Lambda MCP provides `ask` and `approve` tools (15 min max wait)
- `pause_for_human` removed from MCP due to Lambda timeout limits
- For complex approval workflows, use SDK directly (blocks via WebSocket, no timeout limit)
- Optional: SDK supports callback_url for non-blocking webhook delivery

Tools:
- `ask`: Freeform Q&A via Slack text input (user types answer)
- `approve`: Binary decisions via Slack Approve/Deny buttons (user clicks button)
"""

import json
from collections.abc import Callable
from typing import Any

from .handlers import handle_approve_tool, handle_ask_tool
from .transport import MCPError, MCPTransport


class MCPServer(MCPTransport):
    """MCP server with ask and approve tools.

    Provides:
    - `ask` tool for freeform Q&A via Slack text input
    - `approve` tool for binary decisions via Slack Approve/Deny buttons

    Both tools are limited to 15 minutes (Lambda timeout).

    For complex approval workflows (pause_for_human), use the Lassare SDK
    directly - it blocks via WebSocket with no timeout limit.
    Optionally, use callback_url for non-blocking webhook delivery.
    """

    def __init__(self, api_context: dict):
        """Initialize the MCP server.

        Args:
            api_context: API key context with org, user, Slack config
        """
        super().__init__()
        self.api_context = api_context
        self._tools: dict[str, dict] = {}
        self._handlers: dict[str, Callable] = {}

        # Register tools
        self._register_ask_tool()
        self._register_approve_tool()

    def _register_ask_tool(self) -> None:
        """Register the ask tool."""
        self._tools["ask"] = {
            "name": "ask",
            "description": (
                "Ask a freeform question to a human and wait for their response. "
                "The question is sent to the user's Slack DM. Use this for "
                "architecture decisions, clarifications, or any question that "
                "needs human input. The tool blocks until answered or timeout."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "question": {
                        "type": "string",
                        "description": "The question to ask the human",
                        "maxLength": 3000,
                    },
                    "context": {
                        "type": "string",
                        "description": "Additional context to help the human understand",
                        "maxLength": 3000,
                    },
                    "metadata": {
                        "type": "object",
                        "description": "Optional metadata (project, file, etc.)",
                        "additionalProperties": {"type": "string"},
                    },
                },
                "required": ["question"],
            },
        }
        self._handlers["ask"] = handle_ask_tool

    def _register_approve_tool(self) -> None:
        """Register the approve tool for binary decisions via Slack buttons."""
        self._tools["approve"] = {
            "name": "approve",
            "description": (
                "Request binary approval (yes/no) from a human via Slack buttons. "
                "Returns immediately when user clicks Approve or Deny. Use this for "
                "permission requests where only a yes/no decision is needed."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "description": "The action requiring approval",
                        "maxLength": 500,
                    },
                    "context": {
                        "type": "string",
                        "description": "Additional context about the action",
                        "maxLength": 3000,
                    },
                },
                "required": ["action"],
            },
        }
        self._handlers["approve"] = handle_approve_tool

    async def _route_method(self, method: str, params: dict) -> Any:
        """Route method calls including tool methods."""
        if method == "tools/list":
            return await self._handle_tools_list(params)
        elif method == "tools/call":
            return await self._handle_tools_call(params)

        return await super()._route_method(method, params)

    async def _handle_tools_list(self, params: dict) -> dict:
        """Handle tools/list request."""
        return {"tools": list(self._tools.values())}

    async def _handle_tools_call(self, params: dict) -> dict:
        """Handle tools/call request."""
        name = params.get("name")
        arguments = params.get("arguments", {})

        if not name:
            raise MCPError(-32602, "Missing required parameter: name")

        if name not in self._handlers:
            raise MCPError(-32602, f"Unknown tool: {name}")

        handler = self._handlers[name]

        try:
            result = await handler(arguments, self.api_context)

            if isinstance(result, str):
                return {"content": [{"type": "text", "text": result}]}
            elif isinstance(result, dict):
                is_error = result.get("isError", False)
                # For ask tool, return just the answer text
                # For approve/other tools, return JSON so clients can parse structured data
                text = result.get("answer") or result.get("error") or json.dumps(result)
                return {
                    "content": [{"type": "text", "text": text}],
                    "isError": is_error,
                }
            else:
                return {"content": [{"type": "text", "text": str(result)}]}

        except Exception as e:
            return {
                "content": [{"type": "text", "text": f"Error: {str(e)}"}],
                "isError": True,
            }

    async def _handle_initialize(self, params: dict) -> dict:
        """Handle initialize with tool capabilities."""
        result = await super()._handle_initialize(params)
        result["capabilities"]["tools"] = {"listChanged": False}
        result["serverInfo"]["tools"] = ["ask", "approve"]
        return result
