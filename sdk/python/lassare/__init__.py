"""
Lassare Python SDK

A Python client library for the Lassare Gateway.
Enables AI agents to pause execution and request human decisions via Slack/Email.

The SDK is designed to BLOCK agent execution until a human decision is made.
This is the core purpose of Lassare - forcing agents to stop and wait for approval.

Version 0.3.0: WebSocket is now the default transport (Phase 23 migration complete).
The SDK uses WebSocket for instant decision delivery. Install with:
    pip install lassare[websocket]

Alternative delivery: Agents can also provide callback_url in requests to receive
decisions via HTTP POST webhook (works independently of WebSocket).
"""

from .models import (
    DecisionResponse,
    PauseRequest,
    RequestStatus,
    Urgency,
)

# WebSocket client - now the primary client
try:
    from .websocket_client import (
        LassareWebSocketClient,
        WebSocketClient,
        WebSocketError,
        AuthenticationError,
        ConnectionError as WebSocketConnectionError,
        DecisionTimeoutError,
    )
    # LassareClient is now an alias to LassareWebSocketClient
    LassareClient = LassareWebSocketClient
    LassareError = WebSocketError
    _WEBSOCKET_AVAILABLE = True
except ImportError as e:
    raise ImportError(
        "websockets library required. Install with: pip install lassare[websocket]\n"
        f"Original error: {e}"
    )

__version__ = "0.3.0"  # WebSocket-only release (REST polling removed)
__all__ = [
    # Primary client
    "LassareClient",
    "LassareWebSocketClient",
    "WebSocketClient",
    # Errors
    "LassareError",
    "WebSocketError",
    "DecisionTimeoutError",
    "AuthenticationError",
    "WebSocketConnectionError",
    # Models
    "PauseRequest",
    "DecisionResponse",
    "RequestStatus",
    "Urgency",
]
