"""FastAPI application for Lassare MCP Server with SSE streaming.

Architecture (2026-01):
- Lambda Web Adapter + FastAPI for true response streaming
- SSE streaming sends progress events every 30s
- Keeps Claude Code connection alive during long waits

Routes:
- POST /mcp - MCP Streamable HTTP transport (SSE)
- GET /health - Health check
"""

import hmac
import json
import logging
import os
from collections.abc import AsyncIterator
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

from auth.validator import validate_api_key
from mcp.handlers import handle_approve_tool_streaming, handle_ask_tool_streaming
from mcp.server import MCPServer

# Configure SDK logging
logging.getLogger("lassare").setLevel(logging.INFO)
logging.getLogger("lassare").addHandler(logging.StreamHandler())

# Configure application logger
logger = logging.getLogger("lassare-mcp-lambda")
logger.setLevel(logging.INFO)

app = FastAPI(
    title="Lassare MCP Server",
    description="MCP Server with ask tool for Lassare",
    version="1.0.0",
)


@app.middleware("http")
async def verify_origin(request: Request, call_next):
    """Reject requests not coming through Cloudflare Worker (H4 fix)."""
    if request.url.path != "/health":
        origin_secret = request.headers.get("x-origin-verify", "")
        expected = os.environ.get("ORIGIN_VERIFY_SECRET", "")
        if not expected or not hmac.compare_digest(origin_secret, expected):
            logger.warning("Request rejected: invalid or missing X-Origin-Verify header")
            return JSONResponse({"error": "Forbidden"}, status_code=403)
    return await call_next(request)


@app.get("/health")
async def health():
    """Health check endpoint."""
    return {
        "status": "healthy",
        "service": "lassare-mcp-lambda",
        "tools": ["ask"],
    }


@app.post("/mcp")
async def mcp_endpoint(request: Request):
    """MCP Streamable HTTP transport endpoint with SSE streaming.

    Handles JSON-RPC 2.0 messages. For ask tool, uses SSE streaming
    to send progress events every 30 seconds.
    """
    # Extract authorization header
    auth_header = request.headers.get("authorization", "")
    if not auth_header.startswith("Bearer "):
        return _sse_error_response(
            "Missing or invalid Authorization header",
            "unauthorized",
            401
        )

    api_key = auth_header[7:]

    api_context = await validate_api_key(api_key)

    if not api_context:
        return _sse_error_response("Invalid API key", "unauthorized", 401)

    # Parse request body
    try:
        body = await request.json()
    except json.JSONDecodeError:
        return _sse_error_response("Invalid JSON body", "invalid_request", 400)

    # Check if ask tool - use streaming handler
    method = body.get("method", "")
    params = body.get("params", {})

    if method == "tools/call" and params.get("name") == "ask":
        return await handle_ask_streaming(body, api_context)

    if method == "tools/call" and params.get("name") == "approve":
        return await handle_approve_streaming(body, api_context)

    # Other MCP methods - regular response
    server = MCPServer(api_context)
    result = await server.handle_message(body)
    return _sse_response(result)


async def handle_ask_streaming(body: dict, api_context: dict) -> StreamingResponse:
    """Handle ask tool with true SSE streaming.

    Uses FastAPI's StreamingResponse to yield events incrementally,
    keeping the connection alive during long waits.
    """
    params = body.get("params", {})
    arguments = params.get("arguments", {})
    request_id = body.get("id")

    async def generate() -> AsyncIterator[str]:
        """Generate SSE events."""
        result = None
        is_error = False

        async for event in handle_ask_tool_streaming(arguments, api_context):
            if event.get("type") == "progress":
                # Send progress notification
                progress_event = {
                    "jsonrpc": "2.0",
                    "method": "notifications/progress",
                    "params": {
                        "message": event.get("message", "Waiting for response..."),
                        "elapsed_seconds": event.get("elapsed_seconds", 0),
                    }
                }
                logger.info(f"Progress event: {event.get('elapsed_seconds')}s")
                yield f"data: {json.dumps(progress_event)}\n\n"

            elif event.get("type") == "result":
                result = event.get("result")

            elif event.get("type") == "error":
                result = {
                    "isError": True,
                    "content": [{"type": "text", "text": event.get("error", "Unknown error")}]
                }
                is_error = True

        # Build final MCP response
        if result is None:
            result = {"error": "No response"}
            is_error = True

        # Format result content
        if isinstance(result, dict):
            text = result.get("answer") or result.get("error") or json.dumps(result)
            content = [{"type": "text", "text": text}]
            is_error = result.get("isError", is_error)
        else:
            content = [{"type": "text", "text": str(result)}]

        mcp_response = {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "content": content,
                "isError": is_error,
            }
        }
        yield f"data: {json.dumps(mcp_response)}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        }
    )


async def handle_approve_streaming(body: dict, api_context: dict) -> StreamingResponse:
    """Handle approve tool with true SSE streaming.

    Uses FastAPI's StreamingResponse to yield events incrementally,
    keeping the connection alive during long waits.
    """
    params = body.get("params", {})
    arguments = params.get("arguments", {})
    request_id = body.get("id")

    async def generate() -> AsyncIterator[str]:
        """Generate SSE events."""
        result = None
        is_error = False

        async for event in handle_approve_tool_streaming(arguments, api_context):
            if event.get("type") == "progress":
                progress_event = {
                    "jsonrpc": "2.0",
                    "method": "notifications/progress",
                    "params": {
                        "message": event.get("message", "Waiting for decision..."),
                        "elapsed_seconds": event.get("elapsed_seconds", 0),
                    }
                }
                logger.info(f"Approve progress event: {event.get('elapsed_seconds')}s")
                yield f"data: {json.dumps(progress_event)}\n\n"

            elif event.get("type") == "result":
                result = event.get("result")

            elif event.get("type") == "error":
                result = {
                    "isError": True,
                    "content": [{"type": "text", "text": event.get("error", "Unknown error")}]
                }
                is_error = True

        # Build final MCP response
        if result is None:
            result = {"error": "No response"}
            is_error = True

        # Format result content
        if isinstance(result, dict):
            text = json.dumps(result)
            content = [{"type": "text", "text": text}]
            is_error = result.get("isError", is_error)
        else:
            content = [{"type": "text", "text": str(result)}]

        mcp_response = {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "content": content,
                "isError": is_error,
            }
        }
        yield f"data: {json.dumps(mcp_response)}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        }
    )


def _sse_response(body: Any, status_code: int = 200) -> StreamingResponse:
    """Create an SSE response for non-streaming MCP methods."""
    async def generate():
        if body:
            yield f"data: {json.dumps(body)}\n\n"

    return StreamingResponse(
        generate(),
        status_code=status_code,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        }
    )


def _sse_error_response(message: str, code: str, status_code: int) -> StreamingResponse:
    """Create an SSE error response."""
    error_body = {
        "jsonrpc": "2.0",
        "error": {"code": -32000, "message": message, "data": {"code": code}}
    }
    return _sse_response(error_body, status_code)


# Handle well-known and OAuth paths (not supported)
@app.api_route("/.well-known/{path:path}", methods=["GET", "POST"])
@app.api_route("/oauth/{path:path}", methods=["GET", "POST"])
async def oauth_not_supported(path: str):
    """OAuth is not supported."""
    return JSONResponse(
        {"error": "not_found", "error_description": "OAuth not supported."},
        status_code=404
    )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8080)
