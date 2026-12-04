"""Lambda handler for Lassare MCP Server with SSE streaming.

Architecture (2026-01):
- Lambda Function URL with RESPONSE_STREAM mode
- SSE streaming to send progress events every 30s
- Keeps Claude Code connection alive during long waits

Routes:
- POST /mcp - MCP Streamable HTTP transport (SSE)
- GET /health - Health check
"""

import asyncio
import hmac
import json
import logging
import os
from typing import Any

from auth.validator import validate_api_key
from aws_lambda_powertools import Logger, Tracer
from aws_lambda_powertools.utilities.typing import LambdaContext
from mcp.server import MCPServer

# Configure SDK logging to output to CloudWatch
logging.getLogger("lassare").setLevel(logging.INFO)
logging.getLogger("lassare").addHandler(logging.StreamHandler())

logger = Logger(service="lassare-mcp-lambda")
tracer = Tracer(service="lassare-mcp-lambda")


def lambda_handler(event: dict, context: LambdaContext) -> dict:
    """Main Lambda handler for MCP Server."""
    # HTTP API (2.0) uses requestContext.http
    if "requestContext" in event and "http" in event.get("requestContext", {}):
        http_context = event["requestContext"]["http"]
        path = event.get("rawPath", "")
        method = http_context.get("method", "")

        stage = event.get("requestContext", {}).get("stage", "")
        if stage and path.startswith(f"/{stage}"):
            path = path[len(f"/{stage}"):]
            if not path:
                path = "/"
    else:
        path = event.get("path", "")
        method = event.get("httpMethod", "")

    logger.info(f"Received request: {method} {path}")

    # Origin verification: reject direct Lambda URL access (must come via Cloudflare Worker)
    if path != "/health":
        origin_secret = event.get("headers", {}).get("x-origin-verify", "")
        expected = os.environ.get("ORIGIN_VERIFY_SECRET", "")
        if not expected or not hmac.compare_digest(origin_secret, expected):
            logger.warning("Request rejected: invalid or missing X-Origin-Verify header")
            return _response({"error": "Forbidden"}, status_code=403)

    try:
        if path == "/health" and method == "GET":
            return _response({
                "status": "healthy",
                "service": "lassare-mcp-lambda",
                "tools": ["ask"],
            })

        if path == "/mcp" and method == "POST":
            return asyncio.get_event_loop().run_until_complete(
                handle_mcp_request(event)
            )

        if path.startswith("/.well-known/") or path.startswith("/oauth"):
            return _response(
                {"error": "not_found", "error_description": "OAuth not supported."},
                status_code=404
            )

        return _response(
            {"error": "not_found", "error_description": f"Path {path} not found"},
            status_code=404
        )

    except Exception as e:
        logger.exception(f"Unhandled error: {e}")
        return _response(
            {"error": "Internal server error", "code": "internal_error"},
            status_code=500
        )


async def handle_mcp_request(event: dict) -> dict:
    """Handle MCP request with SSE response."""
    headers = event.get("headers", {})
    auth_header = None
    for key, value in headers.items():
        if key.lower() == "authorization":
            auth_header = value
            break

    if not auth_header or not auth_header.startswith("Bearer "):
        return _sse_error("Missing or invalid Authorization header", "unauthorized", 401)

    api_key = auth_header[7:]
    api_context = await validate_api_key(api_key)

    if not api_context:
        return _sse_error("Invalid API key", "unauthorized", 401)

    server = MCPServer(api_context)

    try:
        body = json.loads(event.get("body", "{}"))
    except json.JSONDecodeError:
        return _sse_error("Invalid JSON body", "invalid_request", 400)

    # Check if ask or approve tool - use streaming handler
    method = body.get("method", "")
    params = body.get("params", {})
    tool_name = params.get("name", "")

    if method == "tools/call" and tool_name == "ask":
        response = await handle_ask_with_streaming(body, api_context)
        return response

    if method == "tools/call" and tool_name == "approve":
        response = await handle_approve_with_streaming(body, api_context)
        return response

    # Other MCP methods - regular response
    result = await server.handle_message(body)
    return _sse_response(result)


async def handle_ask_with_streaming(body: dict, api_context: dict) -> dict:
    """Handle ask tool with SSE streaming progress events."""
    from mcp.handlers import handle_ask_tool_streaming

    params = body.get("params", {})
    arguments = params.get("arguments", {})

    sse_body = ""
    result = None

    async for event in handle_ask_tool_streaming(arguments, api_context):
        if event.get("type") == "progress":
            progress_event = format_sse_event({
                "jsonrpc": "2.0",
                "method": "notifications/progress",
                "params": {
                    "message": event.get("message", "Waiting for response..."),
                    "elapsed_seconds": event.get("elapsed_seconds", 0),
                }
            })
            logger.info(f"Progress event: {event.get('elapsed_seconds')}s")
            sse_body += progress_event

        elif event.get("type") == "result":
            result = event.get("result")

        elif event.get("type") == "error":
            result = {
                "isError": True,
                "content": [{"type": "text", "text": event.get("error", "Unknown error")}]
            }

    # Build final MCP response
    mcp_response = {
        "jsonrpc": "2.0",
        "id": body.get("id"),
        "result": {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(result) if result else '{"error": "No response"}'
                }
            ],
            "isError": result.get("isError", False) if result else True
        }
    }
    sse_body += format_sse_event(mcp_response)

    return {
        "statusCode": 200,
        "headers": {
            "Content-Type": "text/event-stream",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
        "body": sse_body,
    }


async def handle_approve_with_streaming(body: dict, api_context: dict) -> dict:
    """Handle approve tool with SSE streaming progress events."""
    from mcp.handlers import handle_approve_tool_streaming

    params = body.get("params", {})
    arguments = params.get("arguments", {})

    sse_body = ""
    result = None

    async for event in handle_approve_tool_streaming(arguments, api_context):
        if event.get("type") == "progress":
            progress_event = format_sse_event({
                "jsonrpc": "2.0",
                "method": "notifications/progress",
                "params": {
                    "message": event.get("message", "Waiting for approval decision..."),
                    "elapsed_seconds": event.get("elapsed_seconds", 0),
                }
            })
            logger.info(f"Approve progress event: {event.get('elapsed_seconds')}s")
            sse_body += progress_event

        elif event.get("type") == "result":
            result = event.get("result")

        elif event.get("type") == "error":
            result = {
                "isError": True,
                "content": [{"type": "text", "text": event.get("error", "Unknown error")}]
            }

    # Build final MCP response - result is already a dict with approved/decided_by/etc
    mcp_response = {
        "jsonrpc": "2.0",
        "id": body.get("id"),
        "result": {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(result) if result else '{"error": "No response"}'
                }
            ],
            "isError": result.get("isError", False) if result else True
        }
    }
    sse_body += format_sse_event(mcp_response)

    return {
        "statusCode": 200,
        "headers": {
            "Content-Type": "text/event-stream",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
        "body": sse_body,
    }


def format_sse_event(data: dict) -> str:
    """Format data as SSE event."""
    return f"data: {json.dumps(data)}\n\n"


def _sse_response(body: Any, status_code: int = 200) -> dict:
    """Create an SSE response."""
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "text/event-stream",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
        "body": format_sse_event(body) if body else "",
    }


def _sse_error(message: str, code: str, status_code: int) -> dict:
    """Create an SSE error response."""
    return _sse_response({
        "jsonrpc": "2.0",
        "error": {"code": -32000, "message": message, "data": {"code": code}}
    }, status_code)


def _response(body: Any, status_code: int = 200) -> dict:
    """Create a regular JSON response."""
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body) if body else "",
    }
