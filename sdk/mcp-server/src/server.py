"""FastAPI MCP Server for Lassare.

Architecture (2026-01):
- MCP provides `ask` tool only (15 min max wait)
- `pause_for_human` removed - use SDK directly with callback_url for long waits

This server implements the MCP Streamable HTTP transport protocol,
exposing the ask tool that calls the Lassare SDK.
"""

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from .config import Config

logger = logging.getLogger(__name__)


class MCPError(Exception):
    """MCP protocol error."""

    def __init__(self, code: int, message: str, data: Any = None):
        self.code = code
        self.message = message
        self.data = data
        super().__init__(message)


class MCPServer:
    """MCP Server with ask tool.

    Implements JSON-RPC 2.0 over HTTP for MCP protocol.

    Note: pause_for_human removed from MCP due to HTTP timeout limitations.
    For approval workflows, use the SDK directly with callback_url.
    """

    def __init__(self, config: Config):
        self.config = config
        self._tools: dict[str, dict] = {}
        self._setup_tools()

    def _setup_tools(self) -> None:
        """Register MCP tools."""
        self._tools["ask"] = {
            "name": "ask",
            "description": (
                "Ask a freeform question to a human and wait for their response. "
                "The question is sent to the user's Slack DM. Use this for "
                "architecture decisions, clarifications, or any question that "
                "needs human input. The tool blocks until answered or timeout. "
                "Maximum wait time: 15 minutes."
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
                    "timeout_seconds": {
                        "type": "integer",
                        "description": "How long to wait for an answer (default: 900, max: 900)",
                        "default": 900,
                        "minimum": 60,
                        "maximum": 900,  # 15 min practical limit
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

    async def handle_message(self, message: dict) -> dict | None:
        """Handle a JSON-RPC message."""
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
        """Handle a single JSON-RPC message."""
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
            return {"jsonrpc": "2.0", "id": msg_id, "result": result}

        except MCPError as e:
            if is_notification:
                return None
            return self._error_result(id=msg_id, code=e.code, message=e.message, data=e.data)

        except Exception as e:
            logger.exception(f"Error handling method {method}")
            if is_notification:
                return None
            return self._error_result(id=msg_id, code=-32603, message=f"Internal error: {str(e)}")

    async def _route_method(self, method: str, params: dict) -> Any:
        """Route method calls."""
        if method == "initialize":
            return await self._handle_initialize(params)
        elif method == "ping":
            return {}
        elif method == "tools/list":
            return {"tools": list(self._tools.values())}
        elif method == "tools/call":
            return await self._handle_tools_call(params)
        else:
            raise MCPError(-32601, f"Method not found: {method}")

    async def _handle_initialize(self, params: dict) -> dict:
        """Handle MCP initialize request."""
        protocol_version = params.get("protocolVersion", "")
        if not protocol_version.startswith("2"):
            raise MCPError(-32602, f"Unsupported protocol version: {protocol_version}")

        return {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {
                "name": "lassare-mcp",
                "version": "1.0.0",
                "tools": ["ask"],
            },
        }

    async def _handle_tools_call(self, params: dict) -> dict:
        """Handle tools/call request."""
        name = params.get("name")
        arguments = params.get("arguments", {})

        if not name:
            raise MCPError(-32602, "Missing required parameter: name")

        if name not in self._tools:
            raise MCPError(-32602, f"Unknown tool: {name}")

        try:
            if name == "ask":
                result = await self._execute_ask(arguments)
            else:
                raise MCPError(-32602, f"Unknown tool: {name}")

            if isinstance(result, str):
                return {"content": [{"type": "text", "text": result}]}
            elif isinstance(result, dict):
                is_error = result.get("isError", False)
                text = result.get("answer") or result.get("error") or json.dumps(result)
                return {"content": [{"type": "text", "text": text}], "isError": is_error}
            else:
                return {"content": [{"type": "text", "text": str(result)}]}

        except Exception as e:
            logger.exception(f"Error executing tool {name}")
            return {"content": [{"type": "text", "text": f"Error: {str(e)}"}], "isError": True}

    async def _execute_ask(self, arguments: dict) -> dict:
        """Execute the ask tool."""
        question = arguments.get("question")
        if not question:
            return {"isError": True, "error": "question is required"}

        if len(question) > 3000:
            return {"isError": True, "error": "question must be <= 3000 characters (Slack limit)"}

        context = arguments.get("context")
        if context and len(context) > 3000:
            return {"isError": True, "error": "context must be <= 3000 characters (Slack limit)"}

        timeout_seconds = min(max(arguments.get("timeout_seconds", 900), 60), 900)  # Max 15 min
        metadata = arguments.get("metadata", {})

        try:
            from lassare import LassareWebSocketClient

            client = LassareWebSocketClient(
                ws_url=self.config.ws_url,
                api_key=self.config.api_key,
            )

            response = await asyncio.to_thread(
                client.ask,
                question=question,
                context=context,
                timeout=timeout_seconds,
                metadata=metadata,
            )
            await asyncio.to_thread(client.disconnect)

            return {
                "status": response.status.value if hasattr(response.status, "value") else response.status,
                "request_id": response.request_id,
                "answer": response.comment,
                "answered_by": response.decided_by,
                "answered_at": response.decided_at,
            }

        except ImportError:
            return {"isError": True, "error": "Lassare SDK not installed"}
        except Exception as e:
            if "timeout" in str(e).lower():
                return {"isError": True, "error": "Question timed out without a response"}
            return {"isError": True, "error": f"Failed to get answer: {str(e)}"}

    def _error_result(self, id: Any, code: int, message: str, data: Any = None) -> dict:
        """Create JSON-RPC error result."""
        error = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        return {"jsonrpc": "2.0", "id": id, "error": error}


def create_app(config: Config | None = None) -> FastAPI:
    """Create FastAPI application.

    Args:
        config: Server configuration. If None, loads from environment.

    Returns:
        Configured FastAPI application
    """
    from .config import load_config

    if config is None:
        config = load_config()

    # Configure logging
    log_level = getattr(logging, config.log_level.upper(), logging.INFO)
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
        if config.log_format == "text"
        else '{"time": "%(asctime)s", "name": "%(name)s", "level": "%(levelname)s", "message": "%(message)s"}',
    )

    mcp_server = MCPServer(config)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        logger.info(f"Starting Lassare MCP server on {config.host}:{config.port}")
        yield
        logger.info("Shutting down Lassare MCP server")

    app = FastAPI(
        title="Lassare MCP Server",
        description="Self-hosted MCP server for ask tool (pause_for_human removed - use SDK with callback_url)",
        version="1.0.0",
        lifespan=lifespan,
    )

    @app.get("/health")
    async def health():
        """Health check endpoint."""
        return {"status": "healthy", "service": "lassare-mcp", "tools": ["ask"]}

    @app.post("/mcp")
    async def mcp_endpoint(request: Request) -> Response:
        """MCP Streamable HTTP endpoint."""
        try:
            body = await request.json()
        except json.JSONDecodeError:
            return JSONResponse(
                status_code=400,
                content={"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
            )

        result = await mcp_server.handle_message(body)

        if result is None:
            return Response(status_code=204)

        return JSONResponse(content=result)

    @app.get("/")
    async def root():
        """Root endpoint with server info."""
        return {
            "name": "lassare-mcp",
            "version": "1.0.0",
            "description": "Lassare MCP Server (ask tool only)",
            "endpoints": {
                "mcp": "/mcp",
                "health": "/health",
            },
            "tools": ["ask"],
            "note": "pause_for_human removed from MCP - use SDK directly with callback_url for approval workflows",
        }

    @app.get("/.well-known/oauth-authorization-server")
    async def oauth_discovery():
        """OAuth discovery endpoint - returns 404 to indicate OAuth not supported.

        Claude Code checks this endpoint when reconnecting to MCP servers.
        Returning 404 tells it to use Bearer token auth from headers instead.
        """
        return JSONResponse(
            status_code=404,
            content={"error": "not_found", "error_description": "OAuth not supported. Use Bearer token authentication."},
        )

    @app.get("/.well-known/{path:path}")
    async def well_known_catchall(path: str):
        """Catch-all for .well-known endpoints."""
        return JSONResponse(
            status_code=404,
            content={"error": "not_found", "error_description": f"Endpoint /.well-known/{path} not found"},
        )

    return app
