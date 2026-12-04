"""
Gateway Audit Repository

Queries audit entries from the Gateway's DynamoDB table (lassare-main-dev).
This allows the Portal to display unified activity logs that include
both Portal actions and Gateway events (approval requests, decisions, etc.).

Data Model (from Gateway src/repositories/audit_repo.py):
- PK: REQ#{request_id}
- SK: AUDIT#{timestamp}
- EntityType: AuditEntry

b: Unified activity logging architecture.
"""

import logging
import os
from datetime import UTC, datetime
from typing import Any

import boto3
from boto3.dynamodb.conditions import Attr, Key
from pydantic import BaseModel, ConfigDict, Field

logger = logging.getLogger(__name__)


class GatewayAuditEntry(BaseModel):
    """
    Audit entry from the Gateway (Feature 001).

    Matches the schema in src/models/audit_entry.py.
    """

    model_config = ConfigDict(populate_by_name=True)

    event_id: str = Field(..., alias="eventId")
    request_id: str = Field(..., alias="requestId")
    company_id: str = Field(..., alias="companyId")
    project_id: str | None = Field(default=None, alias="projectId")
    actor: str
    event_type: str = Field(..., alias="eventType")
    details: dict[str, Any]
    timestamp: str
    is_privileged_view: bool = Field(default=False, alias="isPrivilegedView")
    source: str = Field(default="gateway", description="Source system: gateway or portal")


class GatewayAuditRepository:
    """
    Repository for querying Gateway audit entries.

    Reads from the Gateway's lassare-main-{env} DynamoDB table.
    This is a read-only repository - Portal does not write to Gateway's audit log.
    """

    def __init__(self, table_name: str | None = None, region_name: str = "us-east-1") -> None:
        """
        Initialize repository with DynamoDB table connection.

        Args:
            table_name: Gateway DynamoDB table name (default: lassare-main-{env})
            region_name: AWS region (default: us-east-1)
        """
        self.dynamodb = boto3.resource("dynamodb", region_name=region_name)

        # Default to Gateway's table based on environment
        if table_name is None:
            env = os.environ.get("ENVIRONMENT", "dev")
            table_name = f"lassare-main-{env}"

        self.table_name = table_name
        self.table = self.dynamodb.Table(table_name)
        logger.info(f"Initialized GatewayAuditRepository with table {table_name}")

    def _deserialize(self, item: dict[str, Any]) -> GatewayAuditEntry:
        """
        Convert DynamoDB item to GatewayAuditEntry model.

        Args:
            item: DynamoDB item

        Returns:
            GatewayAuditEntry model instance
        """
        return GatewayAuditEntry(
            event_id=item["event_id"],
            request_id=item["request_id"],
            company_id=item["company_id"],
            project_id=item.get("project_id"),
            actor=item["actor"],
            event_type=item["event_type"],
            details=item["details"],
            timestamp=item["timestamp"],
            is_privileged_view=item.get("is_privileged_view", False),
            source="gateway",
        )

    def query_by_request_id(
        self,
        request_id: str,
        company_id: str,
    ) -> list[GatewayAuditEntry]:
        """
        Query audit entries for a specific request.

        Uses the primary key (PK=REQ#{request_id}, SK begins_with AUDIT#)
        for efficient direct lookup.

        Args:
            request_id: Request ID to query audit entries for
            company_id: Company ID for tenant isolation validation

        Returns:
            List of GatewayAuditEntry objects sorted by timestamp (oldest first)
        """
        try:
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(f"REQ#{request_id}") & Key("SK").begins_with("AUDIT#"),
                FilterExpression=Attr("company_id").eq(company_id),
            )

            items = response.get("Items", [])
            entries = [self._deserialize(item) for item in items]

            # Sort by timestamp ascending (chronological order)
            entries.sort(key=lambda e: e.timestamp)

            logger.info(
                f"Retrieved {len(entries)} audit entries for request {request_id}",
                extra={"request_id": request_id, "company_id": company_id, "count": len(entries)},
            )

            return entries

        except Exception as e:
            logger.error(
                f"Failed to query audit entries for request {request_id}: {e}",
                extra={"request_id": request_id, "company_id": company_id},
                exc_info=True,
            )
            raise

    def query_by_company(
        self,
        company_id: str,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        event_type: str | None = None,
        project_id: str | None = None,
        limit: int = 100,
        cursor: str | None = None,
    ) -> tuple[list[GatewayAuditEntry], str | None]:
        """
        Query audit entries for a company using GSI6.

        Uses GSI6: GSI6PK=COMPANY#{company_id}#AUDIT, GSI6SK={timestamp}
        for efficient company-level queries (replaces previous table scan).

        Falls back to table scan for entries created before GSI6 was deployed.

        Args:
            company_id: Company ID for tenant isolation
            start_time: Filter events after this time
            end_time: Filter events before this time
            event_type: Filter by event type (created, decision, notification_sent, etc.)
            project_id: Filter by project ID
            limit: Maximum number of results
            cursor: Pagination cursor (base64-encoded LastEvaluatedKey)

        Returns:
            Tuple of (entries sorted newest first, next_cursor or None)
        """
        try:
            import base64
            import json

            gsi6_pk = f"COMPANY#{company_id}#AUDIT"

            # Build key condition on GSI6
            key_condition = Key("GSI6PK").eq(gsi6_pk)
            if start_time and end_time:
                key_condition = key_condition & Key("GSI6SK").between(
                    start_time.isoformat(), end_time.isoformat()
                )
            elif start_time:
                key_condition = key_condition & Key("GSI6SK").gte(start_time.isoformat())
            elif end_time:
                key_condition = key_condition & Key("GSI6SK").lte(end_time.isoformat())

            # Build filter expression for optional filters
            filter_conditions = []
            if event_type:
                filter_conditions.append(Attr("event_type").eq(event_type))
            if project_id:
                filter_conditions.append(Attr("project_id").eq(project_id))

            query_params: dict[str, Any] = {
                "IndexName": "GSI6",
                "KeyConditionExpression": key_condition,
                "Limit": limit,
                "ScanIndexForward": False,  # Newest first
            }

            if filter_conditions:
                filter_expr = filter_conditions[0]
                for condition in filter_conditions[1:]:
                    filter_expr = filter_expr & condition
                query_params["FilterExpression"] = filter_expr

            if cursor:
                try:
                    query_params["ExclusiveStartKey"] = json.loads(
                        base64.b64decode(cursor).decode("utf-8")
                    )
                except Exception:
                    logger.warning(f"Invalid cursor, ignoring: {cursor[:20]}...")

            response = self.table.query(**query_params)

            items = response.get("Items", [])
            entries = [self._deserialize(item) for item in items]

            # Encode next cursor if there are more results
            next_cursor = None
            last_key = response.get("LastEvaluatedKey")
            if last_key:
                next_cursor = base64.b64encode(
                    json.dumps(last_key, default=str).encode("utf-8")
                ).decode("utf-8")

            logger.info(
                f"Retrieved {len(entries)} Gateway audit entries for company {company_id} via GSI6",
                extra={
                    "company_id": company_id,
                    "event_type": event_type,
                    "project_id": project_id,
                    "count": len(entries),
                    "has_more": next_cursor is not None,
                },
            )

            return entries, next_cursor

        except Exception as e:
            logger.error(
                f"Failed to query Gateway audit entries: {e}",
                extra={"company_id": company_id},
                exc_info=True,
            )
            raise

    def query_by_project(
        self,
        project_id: str,
        company_id: str,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        limit: int = 100,
    ) -> list[GatewayAuditEntry]:
        """
        Query audit entries for a specific project using GSI3.

        Uses GSI3: GSI3PK=PROJECT#{project_id}, GSI3SK={timestamp}

        Args:
            project_id: Project ID to query
            company_id: Company ID for tenant isolation validation
            start_time: Filter events after this time
            end_time: Filter events before this time
            limit: Maximum number of results

        Returns:
            List of GatewayAuditEntry objects sorted by timestamp (newest first)
        """
        try:
            gsi3_pk = f"PROJECT#{project_id}"

            # Build key condition for GSI3
            key_condition = Key("GSI3PK").eq(gsi3_pk)

            # Add time range filter on sort key if provided
            if start_time and end_time:
                key_condition = key_condition & Key("GSI3SK").between(
                    start_time.isoformat(), end_time.isoformat()
                )
            elif start_time:
                key_condition = key_condition & Key("GSI3SK").gte(start_time.isoformat())
            elif end_time:
                key_condition = key_condition & Key("GSI3SK").lte(end_time.isoformat())

            # Query GSI3 with company_id filter for tenant isolation
            response = self.table.query(
                IndexName="GSI3",
                KeyConditionExpression=key_condition,
                FilterExpression=Attr("company_id").eq(company_id),
                Limit=limit,
                ScanIndexForward=False,  # Newest first
            )

            items = response.get("Items", [])
            entries = [self._deserialize(item) for item in items]

            logger.info(
                f"Retrieved {len(entries)} Gateway audit entries for project {project_id}",
                extra={
                    "project_id": project_id,
                    "company_id": company_id,
                    "count": len(entries),
                },
            )

            return entries

        except Exception as e:
            logger.error(
                f"Failed to query Gateway audit entries by project: {e}",
                extra={"project_id": project_id, "company_id": company_id},
                exc_info=True,
            )
            raise

    def get_recent_activity_summary(
        self,
        company_id: str,
        hours: int = 24,
        limit: int = 10,
    ) -> dict[str, Any]:
        """
        Get a summary of recent activity for dashboard display.

        Args:
            company_id: Company ID
            hours: Look back period in hours
            limit: Maximum number of recent events to return

        Returns:
            Dict with:
                - total_events: Count of events in period
                - events_by_type: Dict of event_type -> count
                - recent_events: List of recent GatewayAuditEntry objects
        """
        from datetime import timedelta

        try:
            start_time = datetime.now(UTC) - timedelta(hours=hours)

            entries, _ = self.query_by_company(
                company_id=company_id,
                start_time=start_time,
                limit=limit * 5,  # Get more for counting
            )

            # Count by event type
            events_by_type: dict[str, int] = {}
            for entry in entries:
                events_by_type[entry.event_type] = events_by_type.get(entry.event_type, 0) + 1

            return {
                "total_events": len(entries),
                "events_by_type": events_by_type,
                "recent_events": entries[:limit],
            }

        except Exception as e:
            logger.error(
                f"Failed to get activity summary: {e}",
                extra={"company_id": company_id},
                exc_info=True,
            )
            raise
