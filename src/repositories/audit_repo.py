"""
Audit Repository

Data access layer for immutable audit entries in DynamoDB.
Implements append-only writes and query by request_id with company_id filtering.

- AuditEntry repository (append-only writes, query by request_id)
- Multi-tenancy: All queries filtered by company_id

Data Model:
- PK: REQ#{request_id}
- SK: AUDIT#{timestamp}
- EntityType: AuditEntry
"""

from datetime import datetime
from typing import Any

from boto3.dynamodb.conditions import Attr, Key

from src.models.audit_entry import AuditEntry
from src.repositories.dynamodb_base import DynamoDBBaseRepository
from src.repositories.dynamodb_schema import EntityType
from src.utils.exceptions import RepositoryError


class AuditRepository(DynamoDBBaseRepository[AuditEntry]):
    """Repository for managing audit entries in DynamoDB."""

    @property
    def entity_type(self) -> EntityType:
        """Return the entity type for this repository."""
        return EntityType.AUDIT_ENTRY

    def _serialize(self, entry: AuditEntry) -> dict[str, Any]:
        """
        Serialize AuditEntry model to DynamoDB item.

        Added project_id for project-level filtering.

        Args:
            entry: AuditEntry to serialize

        Returns:
            DynamoDB item dictionary
        """
        item = {
            "PK": f"REQ#{entry.request_id}",
            "SK": f"AUDIT#{entry.timestamp}",
            "EntityType": self.entity_type.value,
            "event_id": entry.event_id,
            "request_id": entry.request_id,
            "company_id": entry.company_id,
            "actor": entry.actor,
            "event_type": entry.event_type,
            "details": entry.details,
            "timestamp": entry.timestamp,
            "is_privileged_view": entry.is_privileged_view,
        }
        # Add project_id if present (for project-level filtering)
        if entry.project_id:
            item["project_id"] = entry.project_id
            # GSI for project-level queries: GSI3PK=PROJECT#{project_id}, GSI3SK={timestamp}
            item["GSI3PK"] = f"PROJECT#{entry.project_id}"
            item["GSI3SK"] = entry.timestamp
        # GSI6: Company-level audit queries (replaces table scan)
        item["GSI6PK"] = f"COMPANY#{entry.company_id}#AUDIT"
        item["GSI6SK"] = entry.timestamp
        return item

    def _deserialize(self, item: dict[str, Any]) -> AuditEntry:
        """
        Deserialize DynamoDB item to AuditEntry model.

        Added project_id for project-level filtering.

        Args:
            item: DynamoDB item

        Returns:
            AuditEntry model instance
        """
        return AuditEntry(
            event_id=item["event_id"],
            request_id=item["request_id"],
            company_id=item["company_id"],
            project_id=item.get("project_id"),  # project-level filtering
            actor=item["actor"],
            event_type=item["event_type"],
            details=item["details"],
            timestamp=item["timestamp"],
            is_privileged_view=item.get("is_privileged_view", False),
        )

    def create(self, entry: AuditEntry) -> AuditEntry:
        """
        Create an immutable audit entry (append-only).

        Args:
            entry: AuditEntry to persist

        Returns:
            Created AuditEntry

        Raises:
            RepositoryError: If create fails
        """
        try:
            item = self._serialize(entry)
            self.table.put_item(Item=item)
            return entry

        except Exception as e:
            raise RepositoryError(f"Failed to create audit entry: {e}") from e

    def get_by_request(self, request_id: str, company_id: str) -> list[AuditEntry]:
        """
        Get all audit entries for a request (multi-tenancy filtered).

        Args:
            request_id: Decision request ID
            company_id: Company ID for tenant isolation

        Returns:
            List of AuditEntry objects sorted by timestamp
        """
        try:
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(f"REQ#{request_id}") & Key("SK").begins_with("AUDIT#"),
                FilterExpression=Attr("company_id").eq(company_id),
            )

            entries = []
            for item in response.get("Items", []):
                entries.append(self._deserialize(item))

            return entries

        except Exception as e:
            raise RepositoryError(f"Failed to get audit entries for request {request_id}: {e}") from e

    def query(
        self,
        company_id: str,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        actor: str | None = None,
        event_type: str | None = None,
        request_id: str | None = None,
        limit: int = 100,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """
        Query audit logs with filters and pagination.

        Args:
            company_id: Company ID for tenant isolation
            start_time: Filter events after this time
            end_time: Filter events before this time
            actor: Filter by actor
            event_type: Filter by event type
            request_id: Filter by request ID
            limit: Maximum number of results
            cursor: Pagination cursor (LastEvaluatedKey)

        Returns:
            Dict with:
                - items: List[AuditEntry]
                - next_cursor: Optional pagination cursor
        """
        try:
            # Build filter expression
            filter_conditions = [Attr("company_id").eq(company_id)]

            if start_time:
                filter_conditions.append(Attr("timestamp").gte(start_time.isoformat()))
            if end_time:
                filter_conditions.append(Attr("timestamp").lte(end_time.isoformat()))
            if actor:
                filter_conditions.append(Attr("actor").eq(actor))
            if event_type:
                filter_conditions.append(Attr("event_type").eq(event_type))

            # Combine filter conditions
            filter_expr = filter_conditions[0]
            for condition in filter_conditions[1:]:
                filter_expr = filter_expr & condition

            # Query parameters
            query_params = {"FilterExpression": filter_expr, "Limit": limit}

            if cursor:
                query_params["ExclusiveStartKey"] = cursor

            # If request_id provided, query specific request
            if request_id:
                query_params["KeyConditionExpression"] = Key("PK").eq(f"REQ#{request_id}") & Key("SK").begins_with(
                    "AUDIT#"
                )
                response = self.table.query(**query_params)
            else:
                # Scan all entries (expensive - should use GSI in production)
                response = self.table.scan(**query_params)

            entries = []
            for item in response.get("Items", []):
                entries.append(self._deserialize(item))

            result = {"items": entries}
            if "LastEvaluatedKey" in response:
                result["next_cursor"] = response["LastEvaluatedKey"]

            return result

        except Exception as e:
            raise RepositoryError(f"Failed to query audit logs: {e}") from e

    def count(
        self, company_id: str, event_type: str, start_time: datetime | None = None, end_time: datetime | None = None
    ) -> int:
        """
        Count audit events matching filters.

        Args:
            company_id: Company ID for tenant isolation
            event_type: Event type to count
            start_time: Count events after this time
            end_time: Count events before this time

        Returns:
            Count of matching events
        """
        try:
            # Build filter expression
            filter_conditions = [Attr("company_id").eq(company_id), Attr("event_type").eq(event_type)]

            if start_time:
                filter_conditions.append(Attr("timestamp").gte(start_time.isoformat()))
            if end_time:
                filter_conditions.append(Attr("timestamp").lte(end_time.isoformat()))

            # Combine filter conditions
            filter_expr = filter_conditions[0]
            for condition in filter_conditions[1:]:
                filter_expr = filter_expr & condition

            # Scan with count (expensive - should use aggregation table in production)
            response = self.table.scan(FilterExpression=filter_expr, Select="COUNT")

            return response.get("Count", 0)

        except Exception as e:
            raise RepositoryError(f"Failed to count audit events: {e}") from e

    def query_by_project(
        self,
        project_id: str,
        company_id: str,
        event_type: str | None = None,
        limit: int = 100,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """
        Query audit entries by project ID using GSI3.

        Uses GSI3 (GSI3PK=PROJECT#{project_id}, GSI3SK={timestamp}) for efficient
        project-level queries. Useful for Portal notification audit log display.

        Args:
            project_id: Project ID to query audit entries for
            company_id: Company ID for multi-tenancy validation
            event_type: Optional filter by event type (e.g., "notification_sent")
            limit: Maximum number of results (default: 100)
            cursor: Pagination cursor (LastEvaluatedKey)

        Returns:
            Dict with:
                - items: List[AuditEntry]
                - next_cursor: Optional pagination cursor
        """
        try:
            # Build filter expression for company_id validation
            filter_conditions = [Attr("company_id").eq(company_id)]

            if event_type:
                filter_conditions.append(Attr("event_type").eq(event_type))

            # Combine filter conditions
            filter_expr = filter_conditions[0]
            for condition in filter_conditions[1:]:
                filter_expr = filter_expr & condition

            # Query parameters for GSI3
            query_params = {
                "IndexName": "GSI3",
                "KeyConditionExpression": Key("GSI3PK").eq(f"PROJECT#{project_id}"),
                "FilterExpression": filter_expr,
                "Limit": limit,
                "ScanIndexForward": False,  # Most recent first
            }

            if cursor:
                query_params["ExclusiveStartKey"] = cursor

            response = self.table.query(**query_params)

            entries = []
            for item in response.get("Items", []):
                entries.append(self._deserialize(item))

            result: dict[str, Any] = {"items": entries}
            if "LastEvaluatedKey" in response:
                result["next_cursor"] = response["LastEvaluatedKey"]

            return result

        except Exception as e:
            raise RepositoryError(f"Failed to query audit entries for project {project_id}: {e}") from e
