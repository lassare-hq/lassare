"""MCP Streamable HTTP transport for Lambda.

Implement MCP transport for Lambda

Reuses the transport logic from mcp-core but adapted for Lambda.
"""

from typing import Any


class MCPError(Exception):
    """MCP protocol error."""

    def __init__(self, code: int, message: str, data: Any = None):
        self.code = code
        self.message = message
        self.data = data
        super().__init__(message)


class MCPTransport:
    """MCP Streamable HTTP transport handler for Lambda.

    Implement MCP transport for Lambda

    Handles JSON-RPC 2.0 messages.
    """

    async def handle_message(self, message: dict) -> dict | None:
        """Handle a JSON-RPC message.

        Args:
            message: The JSON-RPC message

        Returns:
            Response dict or None for notifications
        """
        # Handle batch requests
        if isinstance(message, list):
            responses = []
            for msg in message:
                response = await self._handle_single(msg)
                if response:
                    responses.append(response)
            return responses if responses else None

        return await self._handle_single(message)

    async def _handle_single(self, message: dict) -> dict | None:
        """Handle a single JSON-RPC message.

        Args:
            message: The JSON-RPC message

        Returns:
            Response dict or None for notifications
        """
        # Validate JSON-RPC format
        if message.get("jsonrpc") != "2.0":
            return self._error_result(
                id=message.get("id"),
                code=-32600,
                message="Invalid Request: jsonrpc must be '2.0'",
            )

        method = message.get("method")
        params = message.get("params", {})
        msg_id = message.get("id")

        is_notification = msg_id is None

        try:
            result = await self._route_method(method, params)

            if is_notification:
                return None

            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "result": result,
            }

        except MCPError as e:
            if is_notification:
                return None

            return self._error_result(
                id=msg_id,
                code=e.code,
                message=e.message,
                data=e.data,
            )

        except Exception as e:
            if is_notification:
                return None

            return self._error_result(
                id=msg_id,
                code=-32603,
                message=f"Internal error: {str(e)}",
            )

    async def _route_method(self, method: str, params: dict) -> Any:
        """Route a method call to handler.

        Override in MCPServer to add tool handlers.
        """
        if method == "initialize":
            return await self._handle_initialize(params)
        elif method == "ping":
            return {}
        else:
            raise MCPError(-32601, f"Method not found: {method}")

    async def _handle_initialize(self, params: dict) -> dict:
        """Handle MCP initialize request."""
        protocol_version = params.get("protocolVersion", "")
        if not protocol_version.startswith("2"):
            raise MCPError(-32602, f"Unsupported protocol version: {protocol_version}")

        return {
            "protocolVersion": "2024-11-05",
            "capabilities": {
                "tools": {},
            },
            "serverInfo": {
                "name": "lassare",
                "version": "1.0.0",
            },
        }

    def _error_result(
        self,
        id: Any,
        code: int,
        message: str,
        data: Any = None,
    ) -> dict:
        """Create an error result object."""
        error = {"code": code, "message": message}
        if data is not None:
            error["data"] = data

        return {
            "jsonrpc": "2.0",
            "id": id,
            "error": error,
        }
