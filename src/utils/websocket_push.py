"""
WebSocket Push Utility

- Create WebSocket push utility

Used by:
- slack_events.py: Push decision to agent after human responds
- email handler: Push decision after email link clicked
- timeout_monitor.py: Push expiry notification

Usage:
    from src.utils.websocket_push import push_decision_to_websocket

    # After decision made
    push_decision_to_websocket(
        request_id="req_abc123",
        status="approved",
        decision={
            "approved": True,
            "decided_by": "alice@company.com",
            "decided_at": "2026-01-01T11:35:00Z",
            "comment": "Looks good"
        }
    )

Message Format Pushed:
{
    "type": "resolved",
    "id": null,
    "payload": {
        "request_id": "req_abc123",
        "status": "approved",
        "decision": {...}
    }
}
"""

import json
import logging
import os
from typing import Any

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)

# Lazy-load AWS clients
_dynamodb = None
_table = None
_api_gateway_clients: dict[str, object] = {}


def _get_table():
    """Lazy-load DynamoDB table."""
    global _dynamodb, _table
    if _table is None:
        _dynamodb = boto3.resource("dynamodb")
        table_name = os.environ.get("DYNAMODB_TABLE", "lassare-gateway-dev")
        _table = _dynamodb.Table(table_name)
    return _table


def _get_api_gateway_client(endpoint_url: str):
    """Get or create cached API Gateway Management API client."""
    if endpoint_url not in _api_gateway_clients:
        _api_gateway_clients[endpoint_url] = boto3.client(
            "apigatewaymanagementapi",
            endpoint_url=endpoint_url,
        )
    return _api_gateway_clients[endpoint_url]


def push_decision_to_websocket(
    request_id: str,
    status: str,
    decision: dict[str, Any] | None = None,
    answer: dict[str, Any] | None = None,
) -> bool:
    """
    Push decision/answer to WebSocket client.

    Called by handlers after decision is made:
    - slack_events.py: After human approves/rejects via Slack
    - email handler: After human clicks approval link
    - timeout_monitor.py: When request expires

    Args:
        request_id: ID of the request that was resolved
        status: New status (approved, rejected, answered, expired, cancelled)
        decision: Decision details for pause_for_human (approved, decided_by, comment)
        answer: Answer details for ask (text, answered_by)

    Returns:
        True if message sent successfully or no connection (polling client)
        False if push failed due to error
    """
    logger.info(f"Pushing decision to WebSocket: request_id={request_id}, status={status}")

    # Get request to find connection_id
    connection_id = _get_connection_id(request_id)
    if not connection_id:
        logger.debug(f"No WebSocket connection for request {request_id} (polling or callback client)")
        return True  # Not an error - client is using REST polling or callbacks

    # Get WebSocket endpoint from environment
    websocket_endpoint = os.environ.get("WEBSOCKET_ENDPOINT")
    if not websocket_endpoint:
        logger.warning("WEBSOCKET_ENDPOINT not set, cannot push to WebSocket")
        return False

    # Build message
    message = {
        "type": "resolved",
        "id": None,  # Original message_id not available in async flow
        "payload": {
            "request_id": request_id,
            "status": status,
        },
    }

    if decision:
        message["payload"]["decision"] = decision
    if answer:
        message["payload"]["answer"] = answer

    # Push message
    success = _send_message(connection_id, websocket_endpoint, message)

    if success:
        logger.info(f"Pushed decision to WebSocket: request_id={request_id}")
    else:
        logger.warning(f"Failed to push to WebSocket: connection_id={connection_id}")

    return success


def push_error_to_websocket(
    request_id: str,
    error_code: str,
    error_message: str,
) -> bool:
    """
    Push error to WebSocket client.

    Used for async errors that occur after initial request acknowledgment.

    Args:
        request_id: ID of the request
        error_code: Error code (e.g., "delivery_failed", "RATE_LIMIT_EXCEEDED")
        error_message: Human-readable error message

    Returns:
        True if message sent, False if failed
    """
    connection_id = _get_connection_id(request_id)
    if not connection_id:
        return True

    websocket_endpoint = os.environ.get("WEBSOCKET_ENDPOINT")
    if not websocket_endpoint:
        return False

    message = {
        "type": "error",
        "id": None,
        "payload": {
            "request_id": request_id,
            "code": error_code,
            "message": error_message,
        },
    }

    return _send_message(connection_id, websocket_endpoint, message)


def _get_connection_id(request_id: str) -> str | None:
    """
    Get WebSocket connection_id for a request.

    Args:
        request_id: Request ID

    Returns:
        connection_id if exists, None otherwise
    """
    try:
        table = _get_table()
        response = table.get_item(
            Key={
                "PK": f"REQ#{request_id}",
                "SK": "METADATA",
            },
            ProjectionExpression="connection_id",
        )
        item = response.get("Item")
        return item.get("connection_id") if item else None
    except ClientError as e:
        logger.warning(f"Failed to get connection_id for request {request_id}: {e}")
        return None


def _send_message(connection_id: str, endpoint_url: str, message: dict) -> bool:
    """
    Send message to WebSocket connection.

    Handles GoneException gracefully (connection dropped).

    Args:
        connection_id: WebSocket connection ID
        endpoint_url: API Gateway Management API endpoint
        message: Message to send

    Returns:
        True if sent successfully, False otherwise
    """
    try:
        client = _get_api_gateway_client(endpoint_url)
        client.post_to_connection(
            ConnectionId=connection_id,
            Data=json.dumps(message).encode("utf-8"),
        )
        return True
    except ClientError as e:
        error_code = e.response.get("Error", {}).get("Code")
        if error_code == "GoneException":
            # Connection no longer exists - client disconnected
            logger.info(f"WebSocket connection gone: {connection_id}")
            _cleanup_stale_connection(connection_id)
            return False
        logger.error(f"Failed to send WebSocket message: {e}")
        return False


def _cleanup_stale_connection(connection_id: str) -> None:
    """
    Remove stale connection record from DynamoDB.

    Called when we detect a connection is gone (GoneException).
    """
    try:
        table = _get_table()
        table.delete_item(
            Key={
                "PK": f"CONNECTION#{connection_id}",
                "SK": "META",
            }
        )
        logger.debug(f"Cleaned up stale connection: {connection_id}")
    except ClientError as e:
        logger.warning(f"Failed to cleanup stale connection {connection_id}: {e}")


def get_active_connection(request_id: str) -> str | None:
    """
    Check if request has an active WebSocket connection.

    Useful for deciding whether to use WebSocket push or callbacks.

    Args:
        request_id: Request ID

    Returns:
        connection_id if exists and active, None otherwise
    """
    connection_id = _get_connection_id(request_id)
    if not connection_id:
        return None

    # Verify connection still exists in DynamoDB
    try:
        table = _get_table()
        response = table.get_item(
            Key={
                "PK": f"CONNECTION#{connection_id}",
                "SK": "META",
            },
            ProjectionExpression="connection_id",
        )
        if response.get("Item"):
            return connection_id
        return None
    except ClientError:
        return None
