"""
Activity Repository

Implements CRUD operations for Activities in DynamoDB.

Table Design:
- PK: COMPANY#{company_id}
- SK: ACTIVITY#{timestamp}#{event_id} (sorted by time for chronological access)

Key Features:
- Immutable audit log (no updates/deletes)
- Time-sorted access patterns
- Company-scoped queries (multi-tenancy isolation)
- TTL for automatic cleanup (90 days retention)
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.activity import Activity, ActivityEventType
from portal.backend.src.utils.sanitize import sanitize_details

logger = logging.getLogger(__name__)

settings = get_portal_settings()


class ActivityRepository:
    """Repository for Activity audit log operations."""

    # TTL for activity entries (90 days)
    RETENTION_DAYS = 90

    def __init__(self) -> None:
        dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = dynamodb.Table(settings.dynamodb_table_name)
        self.table_name = settings.dynamodb_table_name

    def create(self, activity: Activity) -> Activity:
        """
        Create new activity log entry (append-only, immutable).

        Args:
            activity: Activity model instance

        Returns:
            Created activity

        Raises:
            RuntimeError: If DynamoDB operation fails
        """
        try:
            # Calculate TTL (90 days from now)
            ttl = int((datetime.now(UTC) + timedelta(days=self.RETENTION_DAYS)).timestamp())

            # Convert to DynamoDB item
            item = {
                "PK": f"COMPANY#{activity.company_id}",
                "SK": f"ACTIVITY#{activity.timestamp}#{activity.event_id}",
                "entity_type": "activity",
                "event_id": activity.event_id,
                "company_id": activity.company_id,
                "user_id": activity.user_id,
                "user_email": activity.user_email,
                "event_type": activity.event_type.value,
                "description": activity.description,
                "details": activity.details,
                "timestamp": activity.timestamp,
                "source": activity.source,
                "ttl": ttl,
            }

            # Add optional fields
            if activity.project_id:
                item["project_id"] = activity.project_id
                # GSI4 for efficient project-level queries
                item["GSI4PK"] = f"PROJECT#{activity.project_id}"
                item["GSI4SK"] = activity.timestamp
            if activity.project_name:
                item["project_name"] = activity.project_name
            if activity.ip_address:
                item["ip_address"] = activity.ip_address

            self.table.put_item(Item=item)

            logger.info(
                f"Logged activity: {activity.event_type.value} for company {activity.company_id}",
                extra={
                    "event_id": activity.event_id,
                    "company_id": activity.company_id,
                    "event_type": activity.event_type.value,
                    "user_id": activity.user_id,
                },
            )

            return activity

        except ClientError as e:
            logger.error(f"Failed to create activity: {e}", exc_info=True)
            raise RuntimeError(f"Failed to create activity: {e}")

    def log_activity(
        self,
        company_id: str,
        user_id: str,
        user_email: str,
        event_type: ActivityEventType,
        description: str,
        details: dict[str, Any] | None = None,
        project_id: str | None = None,
        project_name: str | None = None,
        ip_address: str | None = None,
    ) -> Activity:
        """
        Helper method to log an activity from individual fields.

        Args:
            company_id: Company this activity belongs to
            user_id: User who performed the action
            user_email: Email of user
            event_type: Type of activity event
            description: Human-readable description
            details: Event-specific details (optional)
            project_id: Project ID if project-related (optional)
            project_name: Denormalized project name for audit display (optional)
            ip_address: IP address of user (optional)

        Returns:
            Created Activity
        """
        # Sanitize details at write time to prevent storing sensitive data
        sanitized_details = sanitize_details(details) if details else {}

        activity = Activity(
            event_id=f"evt_{uuid.uuid4().hex[:16]}",
            company_id=company_id,
            user_id=user_id,
            user_email=user_email,
            event_type=event_type,
            description=description,
            details=sanitized_details,
            project_id=project_id,
            project_name=project_name,
            ip_address=ip_address,
            timestamp=datetime.now(UTC).isoformat(),
            source="portal",
        )

        return self.create(activity)

    def query_by_company(
        self,
        company_id: str,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        event_type: ActivityEventType | None = None,
        limit: int = 100,
        next_token: str | None = None,
    ) -> tuple[list[Activity], str | None]:
        """
        Query activities for a company within a time range.

        Uses pagination tokens for efficient paging through large result sets.

        Args:
            company_id: Company ID to query
            start_time: Start of time range (default: 30 days ago)
            end_time: End of time range (default: now)
            event_type: Optional filter by event type
            limit: Maximum number of items to return
            next_token: Pagination token from previous query

        Returns:
            Tuple of (activities list, next_token or None if no more pages)
        """
        import base64
        import json

        try:
            # Default time range: last 30 days
            if not start_time:
                start_time = datetime.now(UTC) - timedelta(days=30)
            if not end_time:
                end_time = datetime.now(UTC)

            # Build query
            key_condition = Key("PK").eq(f"COMPANY#{company_id}") & Key("SK").between(
                f"ACTIVITY#{start_time.isoformat()}",
                f"ACTIVITY#{end_time.isoformat()}~",  # ~ is after all chars
            )

            # Over-fetch when filtering to ensure we get enough results
            fetch_limit = limit * 3 if event_type else limit

            query_params: dict[str, Any] = {
                "KeyConditionExpression": key_condition,
                "Limit": fetch_limit,
                "ScanIndexForward": False,  # Newest first
            }

            # Add filter for event_type if specified
            if event_type:
                query_params["FilterExpression"] = "event_type = :et"
                query_params["ExpressionAttributeValues"] = {":et": event_type.value}

            # Add pagination token if provided
            if next_token:
                try:
                    decoded = base64.b64decode(next_token).decode("utf-8")
                    query_params["ExclusiveStartKey"] = json.loads(decoded)
                except Exception:
                    logger.warning(f"Invalid pagination token: {next_token}")

            response = self.table.query(**query_params)

            items = response.get("Items", [])
            activities = [self._item_to_model(item) for item in items]

            # Trim to requested limit
            activities = activities[:limit]

            # Build next token from LastEvaluatedKey
            result_next_token = None
            if "LastEvaluatedKey" in response:
                encoded = base64.b64encode(
                    json.dumps(response["LastEvaluatedKey"]).encode("utf-8")
                ).decode("utf-8")
                result_next_token = encoded

            logger.info(
                f"Queried {len(activities)} activities for company {company_id}",
                extra={
                    "company_id": company_id,
                    "count": len(activities),
                    "event_type": event_type.value if event_type else None,
                    "has_more": result_next_token is not None,
                },
            )

            return activities, result_next_token

        except ClientError as e:
            logger.error(f"Failed to query activities: {e}", exc_info=True)
            raise RuntimeError(f"Failed to query activities: {e}")

    def query_by_project(
        self,
        company_id: str,
        project_id: str,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        limit: int = 50,
    ) -> list[Activity]:
        """
        Query activities for a specific project using GSI4.

        Uses GSI4 (PROJECT#{project_id}, timestamp) for efficient project-level queries.
        Added in T183i.

        Args:
            company_id: Company ID (used for validation/logging)
            project_id: Project ID to query
            start_time: Start of time range
            end_time: End of time range
            limit: Maximum number of items to return

        Returns:
            List of activities for the project (newest first)
        """
        try:
            # Default time range: last 30 days
            if not start_time:
                start_time = datetime.now(UTC) - timedelta(days=30)
            if not end_time:
                end_time = datetime.now(UTC)

            # Query using GSI4 for efficient project-level access
            response = self.table.query(
                IndexName="GSI4",
                KeyConditionExpression=Key("GSI4PK").eq(f"PROJECT#{project_id}")
                & Key("GSI4SK").between(
                    start_time.isoformat(),
                    end_time.isoformat() + "~",  # ~ is after all chars
                ),
                Limit=limit,
                ScanIndexForward=False,  # Newest first
            )

            items = response.get("Items", [])
            activities = [self._item_to_model(item) for item in items]

            logger.info(
                f"Queried {len(activities)} activities for project {project_id}",
                extra={
                    "company_id": company_id,
                    "project_id": project_id,
                    "count": len(activities),
                },
            )

            return activities

        except ClientError as e:
            logger.error(f"Failed to query activities by project: {e}", exc_info=True)
            raise RuntimeError(f"Failed to query activities by project: {e}")

    def _item_to_model(self, item: dict[str, Any]) -> Activity:
        """Convert DynamoDB item to Activity model."""
        return Activity(
            event_id=item["event_id"],
            company_id=item["company_id"],
            user_id=item["user_id"],
            user_email=item["user_email"],
            event_type=ActivityEventType(item["event_type"]),
            description=item["description"],
            details=item.get("details", {}),
            project_id=item.get("project_id"),
            project_name=item.get("project_name"),
            ip_address=item.get("ip_address"),
            timestamp=item["timestamp"],
            source=item.get("source", "portal"),
        )
