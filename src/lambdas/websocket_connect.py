"""
WebSocket $connect Handler

- Create src/lambdas/websocket_connect.py

Responsibilities:
- Authenticate connection via API key (Authorization header or Sec-WebSocket-Protocol)
- Store connection_id in DynamoDB for later message push
- Return 200 OK or 401 Unauthorized

Slack info (slack_user_id, timezone, etc.) is NOT fetched at connect time.
It's lazy-loaded on first ask/approve message in $default handler, avoiding
Portal API cold start delays during WebSocket handshake.

Connection Authentication:
- API key passed via Authorization header: Bearer lsk_xxx
- Or via Sec-WebSocket-Protocol header for browsers: Bearer.<key>

Connection Storage:
- PK: CONNECTION#{connection_id}
- SK: META
- Attributes: company_id, key_id, connected_at, ttl (24h auto-cleanup)
- GSI5PK: CONN#{connection_id} (for lookup)
"""

import json
import logging
import os
from datetime import UTC, datetime, timedelta

import boto3
from botocore.exceptions import ClientError

from src.shared.api_key_validation import validate_api_key
from src.utils.observability import MetricUnit, get_metrics_service, initialize_xray_tracing

# Configure logging
logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Initialize X-Ray tracing
if os.environ.get("AWS_XRAY_DAEMON_ADDRESS"):
    initialize_xray_tracing(service_name="Lassare-WebSocket-Connect")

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

# Connection TTL (24 hours - auto-cleanup stale connections)
CONNECTION_TTL_HOURS = 24


def handler(event: dict, context) -> dict:
    """
    Handle WebSocket $connect route.

    Authentication:
    1. Extract API key from query string (api_key param)
    2. Validate API key against Portal table
    3. Store connection record in DynamoDB
    4. Return 200 OK or 401 Unauthorized

    Event structure:
    {
        "requestContext": {
            "connectionId": "abc123",
            "eventType": "CONNECT",
            "routeKey": "$connect"
        },
        "headers": {
            "Authorization": "Bearer lsk_dev_xxx..."
        }
    }

    Returns:
        {"statusCode": 200} on success
        {"statusCode": 401, "body": "..."} on auth failure
    """
    connection_id = event.get("requestContext", {}).get("connectionId")
    logger.info(f"WebSocket $connect: {connection_id}")

    # Extract API key from Authorization header or Sec-WebSocket-Protocol (browser)
    headers = event.get("headers") or {}
    api_key = None

    auth_header = headers.get("Authorization") or headers.get("authorization")
    if auth_header and auth_header.startswith("Bearer "):
        api_key = auth_header[7:]
    else:
        # Browser WebSocket API doesn't support custom headers.
        # Clients send API key via Sec-WebSocket-Protocol as "Bearer.<key>"
        protocol = headers.get("Sec-WebSocket-Protocol") or headers.get("sec-websocket-protocol")
        if protocol and protocol.startswith("Bearer."):
            api_key = protocol[7:]

    if not api_key:
        logger.warning(f"WebSocket connect rejected: No API key provided. connection_id={connection_id}")
        _emit_connect_metric(success=False, reason="no_api_key")
        return {
            "statusCode": 401,
            "body": json.dumps({"error": "API key required"}),
        }

    # Validate API key (env check deferred to request time against project environment)
    validated_key = validate_api_key(api_key)

    if not validated_key:
        logger.warning(f"WebSocket connect rejected: Invalid API key. connection_id={connection_id}")
        _emit_connect_metric(success=False, reason="invalid_api_key")
        return {
            "statusCode": 401,
            "body": json.dumps({"error": "Invalid API key"}),
        }

    # Store connection in DynamoDB
    try:
        _store_connection(
            connection_id=connection_id,
            company_id=validated_key.company_id,
            key_id=validated_key.key_id,
            key_environment=validated_key.environment,
        )
    except ClientError as e:
        logger.error(f"Failed to store connection: {e}")
        _emit_connect_metric(success=False, reason="storage_error")
        return {
            "statusCode": 500,
            "body": json.dumps({"error": "Internal error"}),
        }

    logger.info(
        "WebSocket connected successfully",
        extra={
            "connection_id": connection_id,
            "company_id": validated_key.company_id,
            "key_id": validated_key.key_id,
        },
    )
    _emit_connect_metric(success=True)

    return {"statusCode": 200}


def _store_connection(
    connection_id: str,
    company_id: str,
    key_id: str,
    key_environment: str = "all",
) -> None:
    """
    Store WebSocket connection in DynamoDB.

    Schema:
    - PK: CONNECTION#{connection_id}
    - SK: META
    - company_id, key_id, connected_at
    - ttl: 24 hours from now (auto-cleanup)
    - GSI5PK/GSI5SK for connection lookup

    Slack info (slack_user_id, timezone, etc.) is lazy-loaded on first
    ask/approve message in $default handler via _ensure_slack_info().
    """
    table = _get_table()
    now = datetime.now(UTC)
    ttl = int((now + timedelta(hours=CONNECTION_TTL_HOURS)).timestamp())

    item = {
        "PK": f"CONNECTION#{connection_id}",
        "SK": "META",
        "connection_id": connection_id,
        "company_id": company_id,
        "key_id": key_id,
        "key_environment": key_environment,
        "connected_at": now.isoformat(),
        "ttl": ttl,
        # GSI5 for connection queries
        "GSI5PK": f"CONN#{connection_id}",
        "GSI5SK": "META",
    }

    table.put_item(Item=item)
    logger.debug(f"Stored connection: {connection_id}")


def _emit_connect_metric(success: bool, reason: str | None = None) -> None:
    """Emit CloudWatch metric for WebSocket connections."""
    try:
        dimensions = {"Operation": "websocket_connect"}
        if reason:
            dimensions["FailureReason"] = reason

        metrics.put_metric(
            metric_name="WebSocketConnections",
            value=1,
            unit=MetricUnit.COUNT,
            dimensions=dimensions,
        )

        if success:
            metrics.put_metric(
                metric_name="WebSocketConnectionSuccess",
                value=1,
                unit=MetricUnit.COUNT,
                dimensions={"Operation": "websocket_connect"},
            )
        else:
            metrics.put_metric(
                metric_name="WebSocketConnectionFailure",
                value=1,
                unit=MetricUnit.COUNT,
                dimensions=dimensions,
            )
    except Exception as e:
        logger.warning(f"Failed to emit metrics: {e}")
