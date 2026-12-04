"""
WebSocket $disconnect Handler

- Create src/lambdas/websocket_disconnect.py

Responsibilities:
- Cleanup connection record from DynamoDB
- Log disconnection event
- Update any pending requests associated with this connection

Cleanup:
- Delete CONNECTION#{connection_id}#META record
- Note: Pending requests retain connection_id but will get "connection gone"
  error when pushing, which is handled gracefully
"""

import logging
import os
from datetime import UTC, datetime

import boto3
from botocore.exceptions import ClientError

from src.utils.observability import MetricUnit, get_metrics_service, initialize_xray_tracing

# Configure logging
logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Initialize X-Ray tracing
if os.environ.get("AWS_XRAY_DAEMON_ADDRESS"):
    initialize_xray_tracing(service_name="Lassare-WebSocket-Disconnect")

# Lazy-load DynamoDB
_dynamodb = None
_table = None


def _get_table():
    """Lazy-load DynamoDB table."""
    global _dynamodb, _table
    if _table is None:
        _dynamodb = boto3.resource("dynamodb")
        table_name = os.environ.get("DYNAMODB_TABLE", "lassare-gateway-dev")
        _table = _dynamodb.Table(table_name)
    return _table


# Global metrics service
metrics = get_metrics_service()


def handler(event: dict, context) -> dict:
    """
    Handle WebSocket $disconnect route.

    Cleanup:
    1. Delete connection record from DynamoDB
    2. Log disconnection event
    3. Emit metrics

    Event structure:
    {
        "requestContext": {
            "connectionId": "abc123",
            "eventType": "DISCONNECT",
            "routeKey": "$disconnect"
        }
    }

    Returns:
        {"statusCode": 200} (always succeeds - disconnect is fire-and-forget)
    """
    connection_id = event.get("requestContext", {}).get("connectionId")
    logger.info(f"WebSocket $disconnect: {connection_id}")

    if not connection_id:
        logger.warning("No connection_id in disconnect event")
        return {"statusCode": 200}

    # Get connection info before deleting (for logging)
    connection_info = _get_connection_info(connection_id)

    # Delete connection record
    try:
        _delete_connection(connection_id)
    except ClientError as e:
        # Log error but don't fail - disconnect should always succeed
        logger.error(f"Failed to delete connection: {e}")

    # Log disconnection
    if connection_info:
        logger.info(
            "WebSocket disconnected",
            extra={
                "connection_id": connection_id,
                "company_id": connection_info.get("company_id"),
                "connected_at": connection_info.get("connected_at"),
                "disconnected_at": datetime.now(UTC).isoformat(),
            },
        )
    else:
        logger.info(f"WebSocket disconnected (no connection info): {connection_id}")

    _emit_disconnect_metric()

    return {"statusCode": 200}


def _get_connection_info(connection_id: str) -> dict | None:
    """
    Get connection info from DynamoDB.

    Args:
        connection_id: WebSocket connection ID

    Returns:
        Connection info dict or None if not found
    """
    try:
        table = _get_table()
        response = table.get_item(
            Key={
                "PK": f"CONNECTION#{connection_id}",
                "SK": "META",
            }
        )
        return response.get("Item")
    except ClientError as e:
        logger.warning(f"Failed to get connection info: {e}")
        return None


def _delete_connection(connection_id: str) -> None:
    """
    Delete connection record from DynamoDB.

    Args:
        connection_id: WebSocket connection ID
    """
    table = _get_table()
    table.delete_item(
        Key={
            "PK": f"CONNECTION#{connection_id}",
            "SK": "META",
        }
    )
    logger.debug(f"Deleted connection: {connection_id}")


def _emit_disconnect_metric() -> None:
    """Emit CloudWatch metric for WebSocket disconnections."""
    try:
        metrics.put_metric(
            metric_name="WebSocketDisconnections",
            value=1,
            unit=MetricUnit.COUNT,
            dimensions={"Operation": "websocket_disconnect"},
        )
    except Exception as e:
        logger.warning(f"Failed to emit metrics: {e}")
