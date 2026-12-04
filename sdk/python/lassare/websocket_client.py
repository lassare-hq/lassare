"""
Lassare WebSocket Client

WebSocket-based client for real-time decision delivery.
Eliminates polling overhead and provides instant notifications.

WebSocket Migration
- Same public API as LassareClient
- Uses WebSocket instead of HTTP polling
- Automatic reconnection with status recovery
"""

import json
import logging
import threading
import time
import uuid

try:
    import websockets
    from websockets.sync.client import connect as ws_connect
except ImportError:
    websockets = None
    ws_connect = None

from .models import DecisionResponse, PauseRequest

logger = logging.getLogger(__name__)


class WebSocketError(Exception):
    """Base exception for WebSocket errors."""

    def __init__(self, message: str, error_code: str | None = None):
        super().__init__(message)
        self.error_code = error_code


class ConnectionError(WebSocketError):
    """Connection failed or lost."""
    pass


class AuthenticationError(WebSocketError):
    """Authentication failed (invalid API key)."""
    pass


class DecisionTimeoutError(WebSocketError):
    """Decision timeout reached."""

    def __init__(self, request_id: str, timeout_seconds: float):
        super().__init__(
            f"Timed out waiting for decision on request {request_id} after {timeout_seconds}s",
            error_code="DECISION_TIMEOUT",
        )
        self.request_id = request_id
        self.timeout_seconds = timeout_seconds


class LassareWebSocketClient:
    """
    WebSocket client for Lassare Gateway.

    Provides the same API as LassareClient but uses WebSocket for
    instant decision delivery instead of HTTP polling.

    Example:
        ```python
        from lassare import LassareWebSocketClient, PauseRequest

        client = LassareWebSocketClient(
            ws_url="wss://ws.lassare.com",
            api_key="lsk_prod_xxx..."
        )

        # Connect once, reuse for multiple requests
        with client:
            decision = client.pause_for_human(
                PauseRequest(
                    project_id="proj_abc",
                    policy_id="pol_xyz",
                    payload={"action": "deploy"},
                    title="Approve deployment"
                )
            )
            print(f"Decision: {decision.status}")
        ```
    """

    def __init__(
        self,
        ws_url: str = "wss://ws.lassare.com",
        api_key: str | None = None,
        heartbeat_interval: float = 30.0,
        reconnect_attempts: int = 3,
        reconnect_delay: float = 1.0,
        connect_timeout: float = 30.0,
    ):
        """
        Initialize WebSocket client.

        Args:
            ws_url: WebSocket URL (default: wss://ws.lassare.com)
            api_key: Lassare API key (lsk_xxx format)
            heartbeat_interval: Seconds between heartbeat pings (default: 30)
            reconnect_attempts: Number of reconnection attempts (default: 3)
            reconnect_delay: Initial delay between reconnection attempts (default: 1s)
            connect_timeout: Timeout for WebSocket handshake in seconds (default: 30)
        """
        if websockets is None:
            raise ImportError(
                "websockets library required for WebSocket client. "
                "Install with: pip install lassare[websocket]"
            )

        if not api_key:
            raise ValueError("api_key is required for authentication")

        self.ws_url = ws_url.rstrip("/")
        self.api_key = api_key
        self.heartbeat_interval = heartbeat_interval
        self.reconnect_attempts = reconnect_attempts
        self.reconnect_delay = reconnect_delay
        self.connect_timeout = connect_timeout

        self._ws = None
        self._connected = False
        self._pending_requests: dict[str, threading.Event] = {}
        self._responses: dict[str, dict] = {}
        self._waiting_for_resolved: set[str] = set()  # message_ids waiting for resolved
        self._request_to_message: dict[str, str] = {}  # request_id -> message_id mapping
        self._heartbeat_thread = None
        self._receive_thread = None
        self._stop_event = threading.Event()

    def connect(self) -> None:
        """
        Establish WebSocket connection with retry logic.

        Uses exponential backoff with jitter for transient failures.
        Called automatically by __enter__ or can be called manually.
        """
        import random

        if self._connected:
            return

        last_error = None
        for attempt in range(self.reconnect_attempts + 1):
            try:
                self._ws = ws_connect(
                    self.ws_url,
                    open_timeout=self.connect_timeout,
                    additional_headers={"Authorization": f"Bearer {self.api_key}"},
                )
                self._connected = True
                self._stop_event.clear()

                # Start background threads
                self._receive_thread = threading.Thread(target=self._receive_loop, daemon=True)
                self._receive_thread.start()

                self._heartbeat_thread = threading.Thread(target=self._heartbeat_loop, daemon=True)
                self._heartbeat_thread.start()

                if attempt > 0:
                    logger.info(f"WebSocket connected after {attempt + 1} attempts")
                else:
                    logger.info("WebSocket connected")
                return

            except Exception as e:
                last_error = e

                # Don't retry auth errors
                if "401" in str(e) or "Unauthorized" in str(e):
                    raise AuthenticationError(f"Authentication failed: {e}")

                # Last attempt - raise error
                if attempt >= self.reconnect_attempts:
                    break

                # Exponential backoff with jitter
                delay = self.reconnect_delay * (2 ** attempt) + random.uniform(0, 0.5)
                logger.warning(
                    f"WebSocket connection failed (attempt {attempt + 1}/{self.reconnect_attempts + 1}): {e}. "
                    f"Retrying in {delay:.1f}s..."
                )
                time.sleep(delay)

        raise ConnectionError(f"Failed to connect after {self.reconnect_attempts + 1} attempts: {last_error}")

    def disconnect(self) -> None:
        """Close WebSocket connection."""
        self._stop_event.set()
        self._connected = False

        if self._ws:
            try:
                self._ws.close()
            except Exception:
                pass
            self._ws = None

        logger.info("WebSocket disconnected")

    def create_approval_request(
        self,
        request: PauseRequest,
        timeout: float = 30.0,
    ) -> DecisionResponse:
        """
        Create a decision request WITHOUT blocking for the final decision.

        This method sends the request via WebSocket and waits only for the
        `created` acknowledgment, not the final decision. Use this when you
        need to create a request and return immediately (e.g., in a web UI).

        For blocking behavior (wait until decision), use `pause_for_human()`.

        Args:
            request: PauseRequest with decision details
            timeout: Seconds to wait for creation acknowledgment (default: 30)

        Returns:
            DecisionResponse with initial status (pending) and request_id

        Raises:
            WebSocketError: If request creation fails
            ConnectionError: If WebSocket connection fails

        Example:
            ```python
            # Creates request and returns immediately (non-blocking)
            response = client.create_approval_request(
                PauseRequest(
                    project_id="proj_abc",
                    title="Approve deployment"
                )
            )
            print(f"Created request: {response.request_id}")
            # Request is now pending, notifications sent to approvers
            ```
        """
        if not self._connected:
            self.connect()

        # Generate message ID for correlation
        message_id = f"msg_{uuid.uuid4().hex[:12]}"

        # Build message
        message = {
            "type": "pause_for_human",
            "id": message_id,
            "payload": request.to_dict(),
        }

        # Create event for waiting
        event = threading.Event()
        self._pending_requests[message_id] = event

        try:
            # Send request
            self._ws.send(json.dumps(message))
            logger.debug(f"Sent create_approval_request: {message_id}")

            # Wait only for 'created' acknowledgment, not 'resolved'
            if not event.wait(timeout=timeout):
                raise WebSocketError("Request creation timed out")

            # Get response
            response = self._responses.get(message_id)
            if not response:
                raise WebSocketError("No response received")

            if response.get("type") == "error":
                error = response.get("payload", {})
                raise WebSocketError(
                    error.get("message", "Unknown error"),
                    error_code=error.get("code"),
                )

            # Return the initial response (status will be 'pending')
            return DecisionResponse.from_dict(response.get("payload", {}))

        finally:
            self._pending_requests.pop(message_id, None)
            self._responses.pop(message_id, None)

    def pause_for_human(
        self,
        request: PauseRequest,
        timeout: float | None = None,
    ) -> DecisionResponse:
        """
        Pause and wait for human decision via WebSocket.

        Same API as LassareClient.pause_for_human() but uses WebSocket
        for instant decision delivery.

        Args:
            request: PauseRequest with decision details
            timeout: Maximum seconds to wait (default: use request timeout)

        Returns:
            DecisionResponse with the final status

        Raises:
            DecisionTimeoutError: If timeout reached
            ConnectionError: If WebSocket connection fails
        """
        if not self._connected:
            self.connect()

        # Generate message ID for correlation
        message_id = f"msg_{uuid.uuid4().hex[:12]}"

        # Build message
        message = {
            "type": "pause_for_human",
            "id": message_id,
            "payload": request.to_dict(),
        }

        # Create event for waiting
        event = threading.Event()
        self._pending_requests[message_id] = event
        self._waiting_for_resolved.add(message_id)  # Don't wake on 'created', wait for 'resolved'

        try:
            # Send request
            self._ws.send(json.dumps(message))
            logger.debug(f"Sent pause_for_human: {message_id}")

            # Wait for resolved response (decision)
            wait_timeout = timeout or 3600
            if not event.wait(timeout=wait_timeout):
                # Timeout - notify Gateway to update Slack immediately
                self._send_timeout_notification(message_id)
                raise DecisionTimeoutError(message_id, wait_timeout)

            # Get response
            response = self._responses.get(message_id)
            if not response:
                raise WebSocketError("No response received")

            if response.get("type") == "error":
                error = response.get("payload", {})
                raise WebSocketError(
                    error.get("message", "Unknown error"),
                    error_code=error.get("code"),
                )

            return DecisionResponse.from_dict(response.get("payload", {}))

        finally:
            self._pending_requests.pop(message_id, None)
            self._responses.pop(message_id, None)
            self._waiting_for_resolved.discard(message_id)
            # Clean up request_id mapping
            for req_id, msg_id in list(self._request_to_message.items()):
                if msg_id == message_id:
                    del self._request_to_message[req_id]

    def ask(
        self,
        question: str,
        context: str | None = None,
        timeout: float = 900,  # 15 min - aligned with MCP/Lambda timeout
        metadata: dict | None = None,
    ) -> DecisionResponse:
        """
        Ask a question and wait for human response via Slack DM.

        Unlike pause_for_human, this doesn't require policy configuration.
        The question is sent directly to the user's connected Slack DM.

        Args:
            question: The question to ask (max 3000 chars)
            context: Additional context to help the human understand (max 3000 chars)
            timeout: Maximum seconds to wait for response (default: 900)
            metadata: Optional metadata dict

        Returns:
            DecisionResponse with the answer in the comment field

        Raises:
            DecisionTimeoutError: If timeout reached
            ConnectionError: If WebSocket connection fails
            WebSocketError: If Slack not configured or other error
        """
        if not self._connected:
            self.connect()

        # Generate message ID for correlation
        message_id = f"msg_{uuid.uuid4().hex[:12]}"

        # Build message payload
        payload = {
            "question": question,
            "timeout_seconds": timeout,
        }
        if context:
            payload["context"] = context
        if metadata:
            payload["metadata"] = metadata

        # Build message
        message = {
            "type": "ask",
            "id": message_id,
            "payload": payload,
        }

        # Create event for waiting
        event = threading.Event()
        self._pending_requests[message_id] = event
        self._waiting_for_resolved.add(message_id)  # Wait for resolved, not just created

        try:
            # Send request
            self._ws.send(json.dumps(message))
            logger.debug(f"Sent ask: {message_id}")

            # Wait for resolved response (answer)
            if not event.wait(timeout=timeout):
                # Timeout - notify Gateway to update Slack immediately
                self._send_timeout_notification(message_id)
                raise DecisionTimeoutError(message_id, timeout)

            # Get response
            response = self._responses.get(message_id)
            if not response:
                raise WebSocketError("No response received")

            if response.get("type") == "error":
                error = response.get("payload", {})
                raise WebSocketError(
                    error.get("message", "Unknown error"),
                    error_code=error.get("code"),
                )

            return DecisionResponse.from_dict(response.get("payload", {}))

        finally:
            self._pending_requests.pop(message_id, None)
            self._responses.pop(message_id, None)
            self._waiting_for_resolved.discard(message_id)
            # Clean up request_id mapping
            for req_id, msg_id in list(self._request_to_message.items()):
                if msg_id == message_id:
                    del self._request_to_message[req_id]

    def approve(
        self,
        action: str,
        context: str | None = None,
        timeout: float = 900,  # 15 min - aligned with MCP/Lambda timeout
    ) -> DecisionResponse:
        """
        Request binary approval and wait for Approve/Deny decision via Slack buttons.

        Unlike ask(), this presents Approve/Deny buttons instead of a text input.
        Designed for permission hooks where only a yes/no decision is needed.

        Args:
            action: The action requiring approval (max 500 chars)
            context: Additional context about the action (max 3000 chars)
            timeout: Maximum seconds to wait for decision (default: 900)

        Returns:
            DecisionResponse with approved/rejected status

        Raises:
            DecisionTimeoutError: If timeout reached
            ConnectionError: If WebSocket connection fails
            WebSocketError: If Slack not configured or other error
        """
        if not self._connected:
            self.connect()

        # Generate message ID for correlation
        message_id = f"msg_{uuid.uuid4().hex[:12]}"

        # Build message payload
        payload = {
            "action": action,
            "timeout_seconds": timeout,
        }
        if context:
            payload["context"] = context

        # Build message
        message = {
            "type": "approve",
            "id": message_id,
            "payload": payload,
        }

        # Create event for waiting
        event = threading.Event()
        self._pending_requests[message_id] = event
        self._waiting_for_resolved.add(message_id)  # Wait for resolved, not just created

        try:
            # Send request
            self._ws.send(json.dumps(message))
            logger.debug(f"Sent approve: {message_id}")

            # Wait for resolved response (decision)
            if not event.wait(timeout=timeout):
                # Timeout - notify Gateway to update Slack immediately
                self._send_timeout_notification(message_id)
                raise DecisionTimeoutError(message_id, timeout)

            # Get response
            response = self._responses.get(message_id)
            if not response:
                raise WebSocketError("No response received")

            if response.get("type") == "error":
                error = response.get("payload", {})
                raise WebSocketError(
                    error.get("message", "Unknown error"),
                    error_code=error.get("code"),
                )

            return DecisionResponse.from_dict(response.get("payload", {}))

        finally:
            self._pending_requests.pop(message_id, None)
            self._responses.pop(message_id, None)
            self._waiting_for_resolved.discard(message_id)
            # Clean up request_id mapping
            for req_id, msg_id in list(self._request_to_message.items()):
                if msg_id == message_id:
                    del self._request_to_message[req_id]

    def _send_timeout_notification(self, message_id: str) -> None:
        """
        Notify Gateway of client-side timeout so it can update Slack immediately.

        Called before raising DecisionTimeoutError. This allows the Gateway to
        mark the request as expired and update the Slack message without waiting
        for the timeout_monitor batch job.

        Args:
            message_id: Original message ID to find the request_id
        """
        try:
            # Find request_id from message_id mapping
            request_id = None
            for req_id, msg_id in self._request_to_message.items():
                if msg_id == message_id:
                    request_id = req_id
                    break

            if not request_id:
                logger.debug(f"No request_id found for timeout notification: {message_id}")
                return

            # Send timeout message to Gateway
            timeout_message = {
                "type": "timeout",
                "id": f"timeout_{uuid.uuid4().hex[:8]}",
                "payload": {
                    "request_id": request_id,
                },
            }

            if self._ws and self._connected:
                self._ws.send(json.dumps(timeout_message))
                logger.info(f"Sent timeout notification for request: {request_id}")
        except Exception as e:
            # Don't fail on timeout notification - we're about to raise anyway
            logger.warning(f"Failed to send timeout notification: {e}")

    def get_request_status(self, request_id: str) -> DecisionResponse:
        """
        Get current status of a request via WebSocket.

        Args:
            request_id: Request ID to check

        Returns:
            DecisionResponse with current status
        """
        if not self._connected:
            self.connect()

        message_id = f"msg_{uuid.uuid4().hex[:12]}"

        message = {
            "type": "get_status",
            "id": message_id,
            "payload": {"request_id": request_id},
        }

        event = threading.Event()
        self._pending_requests[message_id] = event

        try:
            self._ws.send(json.dumps(message))

            if not event.wait(timeout=30):
                raise WebSocketError("Status check timed out")

            response = self._responses.get(message_id)
            if not response:
                raise WebSocketError("No response received")

            return DecisionResponse.from_dict(response.get("payload", {}))

        finally:
            self._pending_requests.pop(message_id, None)
            self._responses.pop(message_id, None)

    def cancel_request(self, request_id: str) -> bool:
        """
        Cancel a pending request.

        Args:
            request_id: Request ID to cancel

        Returns:
            True if cancelled successfully
        """
        if not self._connected:
            self.connect()

        message_id = f"msg_{uuid.uuid4().hex[:12]}"

        message = {
            "type": "cancel",
            "id": message_id,
            "payload": {"request_id": request_id},
        }

        event = threading.Event()
        self._pending_requests[message_id] = event

        try:
            self._ws.send(json.dumps(message))

            if not event.wait(timeout=30):
                return False

            response = self._responses.get(message_id)
            return response and response.get("type") == "cancelled"

        finally:
            self._pending_requests.pop(message_id, None)
            self._responses.pop(message_id, None)

    def _receive_loop(self) -> None:
        """Background thread for receiving messages."""
        while not self._stop_event.is_set() and self._connected:
            try:
                message = self._ws.recv(timeout=1.0)
                if message:
                    self._handle_message(json.loads(message))
            except TimeoutError:
                continue
            except Exception as e:
                if not self._stop_event.is_set():
                    logger.error(f"Receive error: {e}")
                    self._handle_disconnect()
                break

    def _handle_message(self, message: dict) -> None:
        """Handle incoming WebSocket message."""
        msg_type = message.get("type")
        msg_id = message.get("id")
        payload = message.get("payload", {})
        request_id = payload.get("request_id")

        # Debug logging for troubleshooting ask tool response delivery
        logger.info(
            f"WS message received: type={msg_type}, id={msg_id}, "
            f"request_id={request_id}, pending={list(self._pending_requests.keys())}, "
            f"request_to_message={self._request_to_message}"
        )

        if msg_type == "created":
            # Store acknowledgment but don't wake pause_for_human waiters
            # pause_for_human checks _wait_for_resolved flag
            if msg_id and msg_id in self._pending_requests:
                self._responses[msg_id] = message
                # Only wake if not waiting for resolved
                if msg_id not in self._waiting_for_resolved:
                    logger.info(f"Created ack for msg_id={msg_id}, waking (not waiting for resolved)")
                    self._pending_requests[msg_id].set()
                else:
                    # Store request_id for resolved matching
                    created_request_id = payload.get("request_id")
                    if created_request_id:
                        self._request_to_message[created_request_id] = msg_id
                        logger.info(
                            f"Created ack for msg_id={msg_id}, stored mapping: "
                            f"request_id={created_request_id} -> msg_id={msg_id}, "
                            f"waiting for resolved"
                        )
                    else:
                        logger.warning(f"Created ack for msg_id={msg_id} but no request_id in payload!")

        elif msg_type in ("resolved", "status", "cancelled", "error"):
            # Store response and signal waiting thread
            if msg_id and msg_id in self._pending_requests:
                logger.info(f"Matched by msg_id={msg_id}, waking thread")
                self._responses[msg_id] = message
                self._pending_requests[msg_id].set()
            else:
                # Server push for resolved - find by request_id
                logger.info(
                    f"No msg_id match, trying request_id lookup: "
                    f"request_id={request_id}, mapping={self._request_to_message}"
                )
                if request_id and request_id in self._request_to_message:
                    original_msg_id = self._request_to_message[request_id]
                    logger.info(f"Found mapping: request_id={request_id} -> msg_id={original_msg_id}")
                    self._responses[original_msg_id] = message
                    if original_msg_id in self._pending_requests:
                        logger.info(f"Waking thread for msg_id={original_msg_id}")
                        self._pending_requests[original_msg_id].set()
                    else:
                        logger.warning(f"msg_id={original_msg_id} not in pending_requests!")
                else:
                    logger.warning(f"Could not find mapping for request_id={request_id}")

    def _heartbeat_loop(self) -> None:
        """Background thread for heartbeat pings."""
        while not self._stop_event.is_set() and self._connected:
            try:
                self._ws.ping()
                time.sleep(self.heartbeat_interval)
            except Exception as e:
                if not self._stop_event.is_set():
                    logger.warning(f"Heartbeat failed: {e}")
                break

    def _handle_disconnect(self) -> None:
        """Handle unexpected disconnection."""
        self._connected = False
        logger.warning("WebSocket disconnected unexpectedly")

        # Signal all pending requests
        for event in self._pending_requests.values():
            event.set()

    def __enter__(self):
        """Context manager entry - connects."""
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit - disconnects."""
        self.disconnect()


# Convenience alias
WebSocketClient = LassareWebSocketClient
