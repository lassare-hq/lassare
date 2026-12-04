"""MCP tool handlers for Lambda.

Migrated to use WebSocket SDK instead of REST+polling.
Added SSE streaming for ask tool to keep Claude Code connection alive.

Both pause_for_human and ask tools now use LassareWebSocketClient which:
- Connects to Gateway WebSocket (wss://ws.lassare.com)
- Sends request and blocks until decision/answer
- No polling needed - instant push via WebSocket

SSE Streaming:
- handle_ask_tool_streaming() yields progress events every 30s
- Prevents Claude Code HTTP timeout (~60s hardcoded)
- Progress events sent as SSE: data: {...}\n\n
"""

import asyncio
import concurrent.futures
import os
import time
from collections.abc import AsyncIterator

from aws_lambda_powertools import Logger

logger = Logger(child=True)

# WebSocket URL from environment (GATEWAY_WS_URL set by Terraform)
WS_URL = os.environ.get("GATEWAY_WS_URL", os.environ.get("WS_URL", "wss://ws.lassare.com"))

# Progress event interval (seconds) - must be < 60s to beat Claude Code timeout
PROGRESS_INTERVAL = 30


async def handle_ask_tool(arguments: dict, api_context: dict) -> dict:
    """Handle ask tool invocation.

    Uses LassareWebSocketClient instead of Questions API.

    Flow:
    1. Connect to Gateway WebSocket
    2. Send ask request (uses pause_for_human with request_type: ask)
    3. Block until answer received via WebSocket push
    4. Return answer

    Args:
        arguments: Tool arguments
        api_context: API key context

    Returns:
        Result dict with answer or error
    """
    question_text = arguments.get("question")
    if not question_text:
        return {"isError": True, "error": "question is required"}

    if len(question_text) > 3000:
        return {"isError": True, "error": "question must be <= 3000 characters (Slack limit)"}

    context = arguments.get("context")
    if context and len(context) > 3000:
        return {"isError": True, "error": "context must be <= 3000 characters (Slack limit)"}

    # Default 14.5 min, cap at 14.5 min (870s) - leaves 30s buffer before Lambda timeout (900s)
    # This ensures SDK returns timeout error before Lambda is killed by AWS
    timeout_seconds = min(max(arguments.get("timeout_seconds", 870), 60), 870)
    metadata = arguments.get("metadata", {})

    # Check Slack configuration
    if not api_context.get("slack_user_id"):
        return {
            "isError": True,
            "error": "Slack not configured. Please connect Slack in the portal.",
        }

    api_key = api_context.get("api_key")
    if not api_key:
        return {"isError": True, "error": "API key not found in context"}

    # Use WebSocket SDK with dedicated ask method
    try:
        from lassare import LassareWebSocketClient

        # Create WebSocket client with longer connect timeout for cold starts
        client = LassareWebSocketClient(
            ws_url=WS_URL,
            api_key=api_key,
            connect_timeout=60.0,  # 60s to handle double cold start (MCP + Gateway)
        )

        # Run sync WebSocket ask call in thread pool
        # Uses dedicated "ask" message type - doesn't require policy configuration
        response = await asyncio.to_thread(
            client.ask,
            question_text,
            context,
            timeout_seconds,
            metadata,
        )

        # Close connection
        await asyncio.to_thread(client.disconnect)

        # For ask requests, the "comment" field contains the answer
        answer = response.comment

        return {
            "status": response.status.value if hasattr(response.status, 'value') else response.status,
            "request_id": response.request_id,
            "answer": answer,
            "answered_by": response.decided_by,
            "answered_at": response.decided_at,
        }

    except ImportError as e:
        logger.error(f"Failed to import lassare SDK: {e}")
        return {"isError": True, "error": "Lassare SDK not installed"}

    except Exception as e:
        error_type = type(e).__name__
        logger.error(f"Ask tool error ({error_type}): {e}")

        if "timeout" in str(e).lower() or "DecisionTimeoutError" in error_type:
            return {
                "isError": True,
                "error": "Question timed out without a response",
            }

        return {"isError": True, "error": f"Failed to get answer: {str(e)}"}


async def handle_ask_tool_streaming(arguments: dict, api_context: dict) -> AsyncIterator[dict]:
    """Handle ask tool with SSE streaming progress events.

    Yields progress events every 30 seconds while waiting for WebSocket response.
    This keeps Claude Code's HTTP connection alive (its client has ~60s hardcoded timeout).

    Yields:
        Progress events: {"type": "progress", "message": "...", "elapsed_seconds": N}
        Result event: {"type": "result", "result": {...}}
        Error event: {"type": "error", "error": "..."}

    Args:
        arguments: Tool arguments (question, context, timeout_seconds, metadata)
        api_context: API key context with slack_user_id, api_key, etc.
    """
    question_text = arguments.get("question")
    if not question_text:
        yield {"type": "error", "error": "question is required"}
        return

    if len(question_text) > 3000:
        yield {"type": "error", "error": "question must be <= 3000 characters (Slack limit)"}
        return

    context = arguments.get("context")
    if context and len(context) > 3000:
        yield {"type": "error", "error": "context must be <= 3000 characters (Slack limit)"}
        return

    # Default 14.5 min, cap at 14.5 min (870s) - leaves 30s buffer before Lambda timeout (900s)
    timeout_seconds = min(max(arguments.get("timeout_seconds", 870), 60), 870)
    metadata = arguments.get("metadata", {})

    # Check Slack configuration
    if not api_context.get("slack_user_id"):
        yield {
            "type": "error",
            "error": "Slack not configured. Please connect Slack in the portal.",
        }
        return

    api_key = api_context.get("api_key")
    if not api_key:
        yield {"type": "error", "error": "API key not found in context"}
        return

    try:
        from lassare import LassareWebSocketClient

        # Create WebSocket client with longer connect timeout for cold starts
        client = LassareWebSocketClient(
            ws_url=WS_URL,
            api_key=api_key,
            connect_timeout=60.0,  # 60s to handle double cold start (MCP + Gateway)
        )

        # Run WebSocket ask in a thread pool (it blocks synchronously)
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)

        # Submit the blocking ask call
        future = executor.submit(
            client.ask,
            question_text,
            context,
            timeout_seconds,
            metadata,
        )

        # Track elapsed time
        start_time = time.time()
        last_progress_time = start_time

        # Poll for result while yielding progress events
        while True:
            elapsed = time.time() - start_time

            # Check if result is ready (non-blocking)
            try:
                response = future.result(timeout=0.1)  # Short poll
                # Got result - clean up and yield
                try:
                    client.disconnect()
                except Exception:
                    pass

                answer = response.comment

                yield {
                    "type": "result",
                    "result": {
                        "status": response.status.value if hasattr(response.status, 'value') else response.status,
                        "request_id": response.request_id,
                        "answer": answer,
                        "answered_by": response.decided_by,
                        "answered_at": response.decided_at,
                    }
                }
                return

            except concurrent.futures.TimeoutError:
                # Result not ready yet - check if we should yield progress
                now = time.time()
                if now - last_progress_time >= PROGRESS_INTERVAL:
                    elapsed_int = int(elapsed)
                    logger.info(f"Yielding progress event at {elapsed_int}s")
                    yield {
                        "type": "progress",
                        "message": f"Waiting for response... ({elapsed_int}s elapsed)",
                        "elapsed_seconds": elapsed_int,
                    }
                    last_progress_time = now

                # Check overall timeout - add 30s buffer for setup time (WebSocket connect, etc.)
                # MCP elapsed starts ~25s before SDK event.wait due to setup overhead
                # SDK times out at 870s from event.wait, which is MCP elapsed ~895s
                if elapsed >= timeout_seconds + 30:
                    # Cancel the future and yield timeout error
                    future.cancel()
                    try:
                        client.disconnect()
                    except Exception:
                        pass
                    yield {
                        "type": "error",
                        "error": "Question timed out without a response",
                    }
                    return

                # Small sleep to avoid busy loop
                await asyncio.sleep(0.5)

    except ImportError as e:
        logger.error(f"Failed to import lassare SDK: {e}")
        yield {"type": "error", "error": "Lassare SDK not installed"}

    except Exception as e:
        error_type = type(e).__name__
        logger.error(f"Ask tool streaming error ({error_type}): {e}")

        if "timeout" in str(e).lower() or "DecisionTimeoutError" in error_type:
            yield {
                "type": "error",
                "error": "Question timed out without a response",
            }
        else:
            yield {"type": "error", "error": f"Failed to get answer: {str(e)}"}


async def handle_approve_tool(arguments: dict, api_context: dict) -> dict:
    """Handle approve tool invocation.

    Sends a permission request with Approve/Deny buttons to Slack.
    Returns {"approved": true/false, "decided_by": "...", "decided_at": "..."}.

    Flow:
    1. Connect to Gateway WebSocket
    2. Send approve request (uses "approve" message type)
    3. Block until decision received via WebSocket push
    4. Return binary decision

    Args:
        arguments: Tool arguments (action, context)
        api_context: API key context

    Returns:
        Result dict with approved boolean or error
    """
    action = arguments.get("action")
    if not action:
        return {"isError": True, "error": "action is required"}

    if len(action) > 500:
        return {"isError": True, "error": "action must be <= 500 characters"}

    context = arguments.get("context")
    if context and len(context) > 3000:
        return {"isError": True, "error": "context must be <= 3000 characters"}

    # Default 14.5 min, cap at 14.5 min (870s) - leaves 30s buffer before Lambda timeout (900s)
    timeout_seconds = min(max(arguments.get("timeout_seconds", 870), 60), 870)

    # Check Slack configuration
    if not api_context.get("slack_user_id"):
        return {
            "isError": True,
            "error": "Slack not configured. Please connect Slack in the portal.",
        }

    api_key = api_context.get("api_key")
    if not api_key:
        return {"isError": True, "error": "API key not found in context"}

    try:
        from lassare import LassareWebSocketClient

        # Create WebSocket client with longer connect timeout for cold starts
        client = LassareWebSocketClient(
            ws_url=WS_URL,
            api_key=api_key,
            connect_timeout=60.0,  # 60s to handle double cold start (MCP + Gateway)
        )

        # Run sync WebSocket approve call in thread pool
        # Uses dedicated "approve" message type - sends Slack buttons instead of text input
        response = await asyncio.to_thread(
            client.approve,
            action,
            context,
            timeout_seconds,
        )

        # Close connection
        await asyncio.to_thread(client.disconnect)

        # Map response to approved boolean
        status = response.status.value if hasattr(response.status, 'value') else response.status

        return {
            "approved": status == "approved",
            "decided_by": response.decided_by,
            "decided_at": response.decided_at,
            "request_id": response.request_id,
        }

    except ImportError as e:
        logger.error(f"Failed to import lassare SDK: {e}")
        return {"isError": True, "error": "Lassare SDK not installed"}

    except Exception as e:
        error_type = type(e).__name__
        logger.error(f"Approve tool error ({error_type}): {e}")

        if "timeout" in str(e).lower() or "DecisionTimeoutError" in error_type:
            return {
                "isError": True,
                "error": "Approval request timed out without a decision",
            }

        return {"isError": True, "error": f"Failed to get approval: {str(e)}"}


async def handle_approve_tool_streaming(arguments: dict, api_context: dict) -> AsyncIterator[dict]:
    """Handle approve tool with SSE streaming progress events.

    Yields progress events every 30 seconds while waiting for WebSocket response.
    This keeps Claude Code's HTTP connection alive (its client has ~60s hardcoded timeout).

    Yields:
        Progress events: {"type": "progress", "message": "...", "elapsed_seconds": N}
        Result event: {"type": "result", "result": {...}}
        Error event: {"type": "error", "error": "..."}

    Args:
        arguments: Tool arguments (action, context)
        api_context: API key context with slack_user_id, api_key, etc.
    """
    action = arguments.get("action")
    if not action:
        yield {"type": "error", "error": "action is required"}
        return

    if len(action) > 500:
        yield {"type": "error", "error": "action must be <= 500 characters"}
        return

    context = arguments.get("context")
    if context and len(context) > 3000:
        yield {"type": "error", "error": "context must be <= 3000 characters"}
        return

    # Default 14.5 min, cap at 14.5 min (870s) - leaves 30s buffer before Lambda timeout (900s)
    timeout_seconds = min(max(arguments.get("timeout_seconds", 870), 60), 870)

    # Check Slack configuration
    if not api_context.get("slack_user_id"):
        yield {
            "type": "error",
            "error": "Slack not configured. Please connect Slack in the portal.",
        }
        return

    api_key = api_context.get("api_key")
    if not api_key:
        yield {"type": "error", "error": "API key not found in context"}
        return

    try:
        from lassare import LassareWebSocketClient

        # Create WebSocket client with longer connect timeout for cold starts
        client = LassareWebSocketClient(
            ws_url=WS_URL,
            api_key=api_key,
            connect_timeout=60.0,  # 60s to handle double cold start (MCP + Gateway)
        )

        # Run WebSocket approve in a thread pool (it blocks synchronously)
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)

        # Submit the blocking approve call
        future = executor.submit(
            client.approve,
            action,
            context,
            timeout_seconds,
        )

        # Track elapsed time
        start_time = time.time()
        last_progress_time = start_time

        # Poll for result while yielding progress events
        while True:
            elapsed = time.time() - start_time

            # Check if result is ready (non-blocking)
            try:
                response = future.result(timeout=0.1)  # Short poll
                # Got result - clean up and yield
                try:
                    client.disconnect()
                except Exception:
                    pass

                # Map response to approved boolean
                status = response.status.value if hasattr(response.status, 'value') else response.status

                yield {
                    "type": "result",
                    "result": {
                        "approved": status == "approved",
                        "decided_by": response.decided_by,
                        "decided_at": response.decided_at,
                        "request_id": response.request_id,
                    }
                }
                return

            except concurrent.futures.TimeoutError:
                # Result not ready yet - check if we should yield progress
                now = time.time()
                if now - last_progress_time >= PROGRESS_INTERVAL:
                    elapsed_int = int(elapsed)
                    logger.info(f"Yielding progress event at {elapsed_int}s")
                    yield {
                        "type": "progress",
                        "message": f"Waiting for approval decision... ({elapsed_int}s elapsed)",
                        "elapsed_seconds": elapsed_int,
                    }
                    last_progress_time = now

                # Check overall timeout - add 30s buffer for setup time (WebSocket connect, etc.)
                # MCP elapsed starts ~25s before SDK event.wait due to setup overhead
                # SDK times out at 870s from event.wait, which is MCP elapsed ~895s
                if elapsed >= timeout_seconds + 30:
                    # Cancel the future and yield timeout error
                    future.cancel()
                    try:
                        client.disconnect()
                    except Exception:
                        pass
                    yield {
                        "type": "error",
                        "error": "Approval request timed out without a decision",
                    }
                    return

                # Small sleep to avoid busy loop
                await asyncio.sleep(0.5)

    except ImportError as e:
        logger.error(f"Failed to import lassare SDK: {e}")
        yield {"type": "error", "error": "Lassare SDK not installed"}

    except Exception as e:
        error_type = type(e).__name__
        logger.error(f"Approve tool streaming error ({error_type}): {e}")

        if "timeout" in str(e).lower() or "DecisionTimeoutError" in error_type:
            yield {
                "type": "error",
                "error": "Approval request timed out without a decision",
            }
        else:
            yield {"type": "error", "error": f"Failed to get approval: {str(e)}"}


async def handle_pause_for_human_tool(arguments: dict, api_context: dict) -> dict:
    """Handle pause_for_human tool invocation.

    Uses LassareWebSocketClient instead of REST+polling.

    Flow:
    1. Connect to Gateway WebSocket
    2. Send pause_for_human request
    3. Block until decision received via WebSocket push
    4. Return decision

    Args:
        arguments: Tool arguments
        api_context: API key context

    Returns:
        Result dict with decision or error
    """
    action = arguments.get("action")
    if not action:
        return {"isError": True, "error": "action is required"}

    if len(action) > 500:
        return {"isError": True, "error": "action must be <= 500 characters"}

    project_id = arguments.get("project_id")
    if not project_id:
        return {"isError": True, "error": "project_id is required"}

    reason = arguments.get("reason", "")
    context = arguments.get("context", {})
    timeout_seconds = min(max(arguments.get("timeout_seconds", 3600), 60), 604800)

    api_key = api_context.get("api_key")
    if not api_key:
        return {"isError": True, "error": "API key not found in context"}

    # Use WebSocket SDK instead of REST+polling
    try:
        from lassare import LassareWebSocketClient, PauseRequest, Urgency

        # Create WebSocket client
        client = LassareWebSocketClient(
            ws_url=WS_URL,
            api_key=api_key,
        )

        # Build request
        request = PauseRequest(
            project_id=project_id,
            policy_id=arguments.get("policy_id", ""),
            payload=context if context else {},
            title=action,
            description=reason if reason else None,
            urgency=Urgency.STANDARD,
        )

        # Run sync WebSocket call in thread pool
        response = await asyncio.to_thread(
            client.pause_for_human,
            request,
            timeout_seconds,
        )

        # Close connection
        await asyncio.to_thread(client.disconnect)

        # Parse response
        status = response.status.value if hasattr(response.status, 'value') else response.status

        if status == "approved":
            return {
                "approved": True,
                "decision": "approved",
                "decided_by": response.decided_by,
                "decided_at": response.decided_at,
                "request_id": response.request_id,
            }
        elif status in ("rejected", "denied"):
            return {
                "approved": False,
                "decision": "rejected",
                "denial_reason": response.comment,
                "decided_by": response.decided_by,
                "decided_at": response.decided_at,
                "request_id": response.request_id,
            }
        elif status == "expired":
            return {
                "isError": True,
                "error": "Approval request expired without a decision",
                "request_id": response.request_id,
            }
        else:
            return {
                "status": status,
                "request_id": response.request_id,
            }

    except ImportError as e:
        logger.error(f"Failed to import lassare SDK: {e}")
        return {"isError": True, "error": "Lassare SDK not installed"}

    except Exception as e:
        error_type = type(e).__name__
        logger.error(f"Pause for human error ({error_type}): {e}")

        if "timeout" in str(e).lower() or "DecisionTimeoutError" in error_type:
            return {
                "isError": True,
                "error": "Approval request expired without a decision",
            }

        return {"isError": True, "error": f"Failed to get decision: {str(e)}"}
