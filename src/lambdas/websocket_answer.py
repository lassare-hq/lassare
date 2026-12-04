"""
WebSocket Answer Push Handler

- Create src/lambdas/websocket_answer.py

Responsibilities:
- Called after Slack/Email webhook updates DynamoDB
- Lookup connection_id from request
- Push resolved message via WebSocket
- Handle GoneException gracefully (connection dropped)

Invocation:
- Called by slack_events.py after decision submitted
- Called by email handler after decision link clicked
- Called by timeout_monitor.py when request expires

Message format pushed to client:
{
    "type": "resolved",
    "id": null,  // Original message_id not available in async flow
    "payload": {
        "request_id": "req_abc123",
        "status": "approved",
        "decision": {
            "approved": true,
            "decided_by": "alice@company.com",
            "decided_at": "2026-01-01T11:35:00Z",
            "comment": "Looks good, approved"
        }
    }
}
"""

import json
import logging
import os

import boto3
from botocore.exceptions import ClientError

from src.utils.observability import MetricUnit, get_metrics_service, initialize_xray_tracing

# Configure logging
logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Initialize X-Ray tracing
if os.environ.get("AWS_XRAY_DAEMON_ADDRESS"):
    initialize_xray_tracing(service_name="Lassare-WebSocket-Answer")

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


# Global metrics service
metrics = get_metrics_service()


def push_answer_to_websocket(
    request_id: str,
    status: str,
    decision: dict | None = None,
    answer: dict | None = None,
) -> bool:
    """
    Push answer/decision to WebSocket client.

    Called by:
    - slack_events.py after decision submitted
    - email handler after decision link clicked
    - timeout_monitor.py when request expires

    Args:
        request_id: ID of the request that was resolved
        status: New status (approved, rejected, answered, expired, cancelled)
        decision: Decision details for pause_for_human (approved, decided_by, comment)
        answer: Answer details for ask (text, answered_by)

    Returns:
        True if message sent successfully, False if connection gone or error
    """
    logger.info(f"Pushing answer to WebSocket: request_id={request_id}, status={status}")

    # Get request to find connection_id
    request = _get_request(request_id)
    if not request:
        logger.warning(f"Request not found: {request_id}")
        _emit_push_metric(success=False, reason="request_not_found")
        return False

    connection_id = request.get("connection_id")
    if not connection_id:
        logger.info(f"No connection_id for request: {request_id} (polling client)")
        _emit_push_metric(success=True, reason="no_connection")  # Not an error, just polling
        return True

    # Get WebSocket endpoint from environment
    websocket_endpoint = os.environ.get("WEBSOCKET_ENDPOINT")
    if not websocket_endpoint:
        logger.error("WEBSOCKET_ENDPOINT environment variable not set")
        _emit_push_metric(success=False, reason="missing_endpoint")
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
        logger.info(f"Pushed answer to WebSocket: request_id={request_id}, connection_id={connection_id}")
        _emit_push_metric(success=True)
    else:
        logger.warning(f"Failed to push to WebSocket (connection gone?): connection_id={connection_id}")
        _emit_push_metric(success=False, reason="send_failed")

    return success


def handler(event: dict, context) -> dict:
    """
    Lambda handler for WebSocket answer push.

    Can be invoked directly or via SNS/SQS for async processing.

    Event structure (direct invocation):
    {
        "request_id": "req_abc123",
        "status": "approved",
        "decision": {
            "approved": true,
            "decided_by": "alice@company.com",
            "decided_at": "2026-01-01T11:35:00Z",
            "comment": "Looks good"
        }
    }

    Event structure (SNS):
    {
        "Records": [
            {
                "Sns": {
                    "Message": "{...}"  // JSON string with above structure
                }
            }
        ]
    }

    Returns:
        {"statusCode": 200, "body": "..."} on success
        {"statusCode": 500, "body": "..."} on error
    """
    # Handle SNS wrapper
    if "Records" in event:
        # SNS message
        for record in event["Records"]:
            if "Sns" in record:
                message = json.loads(record["Sns"]["Message"])
                _process_push_request(message)
            elif "body" in record:
                # SQS message
                message = json.loads(record["body"])
                _process_push_request(message)
        return {"statusCode": 200, "body": "Processed"}

    # Direct invocation
    success = _process_push_request(event)

    if success:
        return {"statusCode": 200, "body": "Message pushed"}
    else:
        return {"statusCode": 500, "body": "Failed to push message"}


def _process_push_request(message: dict) -> bool:
    """Process a single push request."""
    request_id = message.get("request_id")
    status = message.get("status")
    decision = message.get("decision")
    answer = message.get("answer")

    if not request_id or not status:
        logger.error(f"Invalid push request: {message}")
        return False

    return push_answer_to_websocket(request_id, status, decision, answer)


def _get_request(request_id: str) -> dict | None:
    """Get request from DynamoDB."""
    try:
        table = _get_table()
        response = table.get_item(
            Key={
                "PK": f"REQ#{request_id}",
                "SK": "METADATA",
            }
        )
        return response.get("Item")
    except ClientError as e:
        logger.warning(f"Failed to get request: {e}")
        return None


def _send_message(connection_id: str, endpoint_url: str, message: dict) -> bool:
    """
    Send message to WebSocket connection.

    Returns True if successful, False if connection is gone.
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
            logger.info(f"Connection gone: {connection_id}")
            _cleanup_stale_connection(connection_id)
            return False
        logger.error(f"Failed to send message: {e}")
        return False


def _cleanup_stale_connection(connection_id: str) -> None:
    """Remove stale connection record from DynamoDB."""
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
        logger.warning(f"Failed to cleanup connection: {e}")


def _emit_push_metric(success: bool, reason: str | None = None) -> None:
    """Emit CloudWatch metric for WebSocket pushes."""
    try:
        dimensions = {"Operation": "websocket_push"}
        if reason:
            dimensions["Reason"] = reason

        metrics.put_metric(
            metric_name="WebSocketPushAttempts",
            value=1,
            unit=MetricUnit.COUNT,
            dimensions=dimensions,
        )

        if success:
            metrics.put_metric(
                metric_name="WebSocketPushSuccess",
                value=1,
                unit=MetricUnit.COUNT,
                dimensions={"Operation": "websocket_push"},
            )
        else:
            metrics.put_metric(
                metric_name="WebSocketPushFailure",
                value=1,
                unit=MetricUnit.COUNT,
                dimensions=dimensions,
            )
    except Exception as e:
        logger.warning(f"Failed to emit metrics: {e}")
