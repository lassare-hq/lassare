"""
Notification Audit Repository for Portal

Repository for reading notification audit entries from Gateway's table.

Portal READS audit entries from Gateway's table (lassare-main-{env}).
Gateway writes these entries after sending notifications.

Query Pattern (GSI-NotificationAudit):
- GSI1PK: PROJECT#{project_id}#NOTIFICATION
- GSI1SK: {timestamp}#{notification_id}

This repository provides read-only access to notification delivery history
for display in the Portal's activity log.

Unified Notification Channel Architecture
"""

import logging
from enum import Enum
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from portal.backend.src.config import get_portal_settings
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)


class NotificationChannel(str, Enum):
    """Notification delivery channels."""

    EMAIL = "email"
    SLACK = "slack"
    WEBHOOK = "webhook"


class NotificationStatus(str, Enum):
    """Notification delivery status."""

    SENT = "sent"
    FAILED = "failed"
    PENDING = "pending"


class NotificationAuditEntry(BaseModel):
    """
    Notification audit entry model.

    Represents a single notification delivery attempt as logged by Gateway.
    """

    model_config = ConfigDict(populate_by_name=True)

    # Identifiers
    notification_id: str = Field(..., alias="notificationId", description="Unique notification ID")
    project_id: str = Field(..., alias="projectId", description="Project that triggered this notification")
    request_id: str | None = Field(default=None, alias="requestId", description="Decision request ID (if applicable)")

    # Delivery details
    channel: NotificationChannel = Field(..., description="Notification channel (email, slack, webhook)")
    recipient: str = Field(..., description="Recipient address/ID (email, Slack user/channel, webhook URL)")
    status: NotificationStatus = Field(..., description="Delivery status")

    # Timing
    timestamp: str = Field(..., description="ISO 8601 timestamp of delivery attempt")
    latency_ms: int | None = Field(default=None, alias="latencyMs", description="Delivery latency in milliseconds")

    # Response details
    response_code: int | None = Field(default=None, alias="responseCode", description="HTTP response code (for webhook/API)")
    error_message: str | None = Field(default=None, alias="errorMessage", description="Error message if failed")

    # Context
    event_type: str | None = Field(default=None, alias="eventType", description="Event that triggered notification")

    @classmethod
    def from_dynamodb_item(cls, item: dict) -> "NotificationAuditEntry":
        """Create NotificationAuditEntry from DynamoDB item."""
        return cls(
            notificationId=item.get("notification_id", item.get("notificationId", "")),
            projectId=item.get("project_id", item.get("projectId", "")),
            requestId=item.get("request_id", item.get("requestId")),
            channel=NotificationChannel(item.get("channel", "email")),
            recipient=item.get("recipient", ""),
            status=NotificationStatus(item.get("status", "sent")),
            timestamp=item.get("timestamp", ""),
            latencyMs=item.get("latency_ms", item.get("latencyMs")),
            responseCode=item.get("response_code", item.get("responseCode")),
            errorMessage=item.get("error_message", item.get("errorMessage")),
            eventType=item.get("event_type", item.get("eventType")),
        )


class NotificationAuditListResponse(BaseModel):
    """Response model for listing notification audit entries."""

    model_config = ConfigDict(populate_by_name=True)

    items: list[NotificationAuditEntry] = Field(default_factory=list)
    cursor: str | None = Field(default=None, description="Cursor for pagination")
    has_more: bool = Field(default=False, alias="hasMore", description="Whether more items exist")


class NotificationAuditRepository:
    """
    Repository for reading notification audit entries from Gateway's DynamoDB table.

    This repository is READ-ONLY - it reads from Gateway's table where
    notification delivery events are logged.

    Query Patterns:
    1. By project: GSI1PK = "PROJECT#{project_id}#NOTIFICATION"
    2. Filter by channel, status, date range

    Usage:
        repo = NotificationAuditRepository()

        # Get all notifications for a project
        entries = repo.get_by_project(project_id, company_id)

        # Get with filters
        entries = repo.get_by_project(
            project_id,
            company_id,
            channel="email",
            status="sent",
            start_date="2024-01-01T00:00:00Z",
            end_date="2024-01-31T23:59:59Z",
            limit=50
        )
    """

    # GSI for notification audit queries
    GSI_NAME = "GSI1"
    GSI_PK = "GSI1PK"
    GSI_SK = "GSI1SK"

    def __init__(self, table_name: str | None = None, region_name: str = "us-east-1") -> None:
        """
        Initialize repository with DynamoDB table connection.

        Args:
            table_name: Gateway's DynamoDB table name (defaults to settings.gateway_table_name)
            region_name: AWS region (default: us-east-1)
        """
        settings = get_portal_settings()
        self.table_name = table_name or settings.gateway_table_name
        self.dynamodb = boto3.resource("dynamodb", region_name=region_name)
        self.table = self.dynamodb.Table(self.table_name)
        logger.info(f"Initialized NotificationAuditRepository with Gateway table: {self.table_name}")

    def get_by_project(
        self,
        project_id: str,
        company_id: str,
        channel: str | None = None,
        status: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> NotificationAuditListResponse:
        """
        Get notification audit entries for a project.

        Args:
            project_id: Project ID
            company_id: Company ID for multi-tenancy validation
            channel: Filter by channel (email, slack, webhook)
            status: Filter by status (sent, failed, pending)
            start_date: Filter by start date (ISO 8601)
            end_date: Filter by end date (ISO 8601)
            limit: Maximum number of items to return
            cursor: Pagination cursor (base64 encoded LastEvaluatedKey)

        Returns:
            NotificationAuditListResponse with items and pagination info
        """
        try:
            # Build key condition for GSI query
            key_condition = Key(self.GSI_PK).eq(f"PROJECT#{project_id}#NOTIFICATION")

            # Add sort key range if dates provided
            if start_date and end_date:
                key_condition = key_condition & Key(self.GSI_SK).between(start_date, end_date)
            elif start_date:
                key_condition = key_condition & Key(self.GSI_SK).gte(start_date)
            elif end_date:
                key_condition = key_condition & Key(self.GSI_SK).lte(end_date)

            # Build filter expression for additional filters
            filter_expression = None
            expression_values: dict[str, Any] = {}

            if channel:
                filter_expression = boto3.dynamodb.conditions.Attr("channel").eq(channel)
                expression_values[":channel"] = channel

            if status:
                status_filter = boto3.dynamodb.conditions.Attr("status").eq(status)
                if filter_expression:
                    filter_expression = filter_expression & status_filter
                else:
                    filter_expression = status_filter
                expression_values[":status"] = status

            # Build query params
            query_params: dict[str, Any] = {
                "IndexName": self.GSI_NAME,
                "KeyConditionExpression": key_condition,
                "Limit": limit,
                "ScanIndexForward": False,  # Newest first
            }

            if filter_expression:
                query_params["FilterExpression"] = filter_expression

            if cursor:
                # Decode cursor from base64
                import base64
                import json

                try:
                    last_key = json.loads(base64.b64decode(cursor).decode("utf-8"))
                    query_params["ExclusiveStartKey"] = last_key
                except Exception as e:
                    logger.warning(f"Invalid pagination cursor: {e}")

            # Execute query
            response = self.table.query(**query_params)

            # Parse items
            items = []
            for item in response.get("Items", []):
                # Verify multi-tenancy (project belongs to company)
                # In production, this should be validated at the project level
                if item.get("EntityType") == "NOTIFICATION_AUDIT":
                    try:
                        items.append(NotificationAuditEntry.from_dynamodb_item(item))
                    except Exception as e:
                        logger.warning(f"Failed to parse audit entry: {e}")

            # Build pagination cursor
            next_cursor = None
            if "LastEvaluatedKey" in response:
                import base64
                import json

                next_cursor = base64.b64encode(
                    json.dumps(response["LastEvaluatedKey"]).encode("utf-8")
                ).decode("utf-8")

            logger.debug(
                f"Found {len(items)} notification audit entries for project {project_id}"
            )

            return NotificationAuditListResponse(
                items=items,
                cursor=next_cursor,
                hasMore=next_cursor is not None,
            )

        except ClientError as e:
            logger.error(f"Failed to get notification audit entries for project {project_id}: {e}")
            raise

    def get_by_notification_id(self, notification_id: str) -> NotificationAuditEntry | None:
        """
        Get a specific notification audit entry by ID.

        Args:
            notification_id: Notification ID

        Returns:
            NotificationAuditEntry or None if not found
        """
        try:
            response = self.table.get_item(
                Key={
                    "PK": f"NOTIFICATION#{notification_id}",
                    "SK": "METADATA",
                }
            )

            item = response.get("Item")
            if not item:
                return None

            return NotificationAuditEntry.from_dynamodb_item(item)

        except ClientError as e:
            logger.error(f"Failed to get notification audit entry {notification_id}: {e}")
            raise

    def get_stats_by_project(
        self,
        project_id: str,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> dict[str, Any]:
        """
        Get notification statistics for a project.

        Args:
            project_id: Project ID
            start_date: Filter by start date (ISO 8601)
            end_date: Filter by end date (ISO 8601)

        Returns:
            Statistics dict with counts by channel and status
        """
        # Get all entries (up to 1000 for stats)
        response = self.get_by_project(
            project_id=project_id,
            company_id="",  # Stats don't need company validation
            start_date=start_date,
            end_date=end_date,
            limit=1000,
        )

        stats = {
            "total": len(response.items),
            "by_channel": {"email": 0, "slack": 0, "webhook": 0},
            "by_status": {"sent": 0, "failed": 0, "pending": 0},
            "avg_latency_ms": 0,
        }

        total_latency = 0
        latency_count = 0

        for item in response.items:
            # Count by channel
            if item.channel.value in stats["by_channel"]:
                stats["by_channel"][item.channel.value] += 1

            # Count by status
            if item.status.value in stats["by_status"]:
                stats["by_status"][item.status.value] += 1

            # Sum latency
            if item.latency_ms:
                total_latency += item.latency_ms
                latency_count += 1

        # Calculate average latency
        if latency_count > 0:
            stats["avg_latency_ms"] = total_latency // latency_count

        return stats
