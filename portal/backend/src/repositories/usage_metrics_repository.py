"""
UsageMetrics Repository

CRUD operations for UsageMetrics in DynamoDB.

Table Design (per data-model.md Entity #8):
- PK: COMPANY#{company_id}
- SK: USAGE#{period}

Key Features:
- Atomic increment operations for counters
- Eventual consistency (p95 < 60s)
- Daily and monthly aggregation
"""

import logging
from datetime import UTC, datetime

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.usage_metrics import UsageMetrics

logger = logging.getLogger(__name__)

settings = get_portal_settings()


class UsageMetricsRepository:
    """Repository for UsageMetrics operations"""

    def __init__(self):
        dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = dynamodb.Table(settings.dynamodb_table_name)
        self.table_name = settings.dynamodb_table_name

    def create_or_get(
        self, company_id: str, period: str, period_type: str
    ) -> UsageMetrics:
        """
        Create new metrics record or get existing one.

        Args:
            company_id: Company ID
            period: Period identifier (YYYY-MM-DD or YYYY-MM)
            period_type: "daily" or "monthly"

        Returns:
            UsageMetrics instance
        """
        try:
            now = datetime.now(UTC).isoformat()

            # Try to get existing metrics
            existing = self.get(company_id, period)
            if existing:
                return existing

            # Create new metrics record
            item = {
                "PK": f"COMPANY#{company_id}",
                "SK": f"USAGE#{period}",
                "entity_type": "usage_metrics",
                "company_id": company_id,
                "period": period,
                "period_type": period_type,
                "total_requests": 0,
                "approved_count": 0,
                "rejected_count": 0,
                "pending_count": 0,
                "expired_count": 0,
                "webhook_deliveries": 0,
                "webhook_failures": 0,
                "created_at": now,
                "updated_at": now,
            }

            self.table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(PK) AND attribute_not_exists(SK)",
            )

            logger.info(
                f"Created usage metrics for {company_id} period {period}",
                extra={"company_id": company_id, "period": period},
            )

            return UsageMetrics(**item)

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                # Race condition - another process created it, fetch and return
                existing = self.get(company_id, period)
                if existing:
                    return existing
                raise RuntimeError("Failed to create or get metrics after race condition")
            else:
                logger.error(f"Failed to create metrics: {e}", exc_info=True)
                raise RuntimeError(f"Failed to create metrics: {e}")

    def get(self, company_id: str, period: str) -> UsageMetrics | None:
        """
        Get metrics for a specific period.

        Args:
            company_id: Company ID
            period: Period identifier

        Returns:
            UsageMetrics if found, None otherwise
        """
        try:
            response = self.table.get_item(
                Key={"PK": f"COMPANY#{company_id}", "SK": f"USAGE#{period}"}
            )

            item = response.get("Item")
            if not item:
                return None

            return self._item_to_model(item)

        except ClientError as e:
            logger.error(f"Failed to get metrics for {period}: {e}", exc_info=True)
            raise RuntimeError(f"Failed to get metrics: {e}")

    def list_by_date_range(
        self, company_id: str, start_period: str, end_period: str
    ) -> list[UsageMetrics]:
        """
        List metrics for a date range.

        Args:
            company_id: Company ID
            start_period: Start period (inclusive, e.g., "2025-01-01")
            end_period: End period (inclusive, e.g., "2025-01-31")

        Returns:
            List of metrics sorted by period
        """
        try:
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(f"COMPANY#{company_id}")
                & Key("SK").between(f"USAGE#{start_period}", f"USAGE#{end_period}")
            )

            items = response.get("Items", [])
            metrics_list = [self._item_to_model(item) for item in items]

            logger.info(
                f"Listed {len(metrics_list)} metrics for company {company_id}",
                extra={
                    "company_id": company_id,
                    "start_period": start_period,
                    "end_period": end_period,
                },
            )

            return metrics_list

        except ClientError as e:
            logger.error(f"Failed to list metrics: {e}", exc_info=True)
            raise RuntimeError(f"Failed to list metrics: {e}")

    def increment_request(
        self, company_id: str, period: str, status: str, count: int = 1
    ) -> None:
        """
        Atomically increment request counters.

        Args:
            company_id: Company ID
            period: Period identifier (YYYY-MM-DD)
            status: Request status ("approved", "rejected", "pending", "expired")
            count: Increment amount (default: 1)

        Raises:
            RuntimeError: If DynamoDB operation fails
        """
        try:
            now = datetime.now(UTC).isoformat()

            # Map status to counter field
            status_field_map = {
                "approved": "approved_count",
                "rejected": "rejected_count",
                "pending": "pending_count",
                "expired": "expired_count",
            }

            status_field = status_field_map.get(status)
            if not status_field:
                raise ValueError(f"Invalid status: {status}")

            # Atomic increment
            self.table.update_item(
                Key={"PK": f"COMPANY#{company_id}", "SK": f"USAGE#{period}"},
                UpdateExpression=f"""
                    SET total_requests = if_not_exists(total_requests, :zero) + :inc,
                        {status_field} = if_not_exists({status_field}, :zero) + :inc,
                        updated_at = :now
                """,
                ExpressionAttributeValues={
                    ":inc": count,
                    ":zero": 0,
                    ":now": now,
                },
            )

            logger.debug(
                f"Incremented {status} by {count} for period {period}",
                extra={"company_id": company_id, "period": period, "status": status},
            )

        except ClientError as e:
            logger.error(f"Failed to increment request counter: {e}", exc_info=True)
            raise RuntimeError(f"Failed to increment counter: {e}")

    def increment_webhook(
        self, company_id: str, period: str, success: bool, count: int = 1
    ) -> None:
        """
        Atomically increment webhook delivery counters.

        Args:
            company_id: Company ID
            period: Period identifier (YYYY-MM-DD)
            success: Whether delivery was successful
            count: Increment amount (default: 1)

        Raises:
            RuntimeError: If DynamoDB operation fails
        """
        try:
            now = datetime.now(UTC).isoformat()

            update_expr = """
                SET webhook_deliveries = if_not_exists(webhook_deliveries, :zero) + :inc,
                    updated_at = :now
            """
            expr_values = {":inc": count, ":zero": 0, ":now": now}

            if not success:
                update_expr += """,
                    webhook_failures = if_not_exists(webhook_failures, :zero) + :inc
                """

            self.table.update_item(
                Key={"PK": f"COMPANY#{company_id}", "SK": f"USAGE#{period}"},
                UpdateExpression=update_expr,
                ExpressionAttributeValues=expr_values,
            )

            logger.debug(
                f"Incremented webhook delivery (success={success}) for period {period}",
                extra={"company_id": company_id, "period": period, "success": success},
            )

        except ClientError as e:
            logger.error(f"Failed to increment webhook counter: {e}", exc_info=True)
            raise RuntimeError(f"Failed to increment webhook counter: {e}")

    def decrement_pending(self, company_id: str, period: str, count: int = 1) -> None:
        """
        Decrement pending count (when request moves to terminal state).

        Args:
            company_id: Company ID
            period: Period identifier
            count: Decrement amount (default: 1)

        Raises:
            RuntimeError: If DynamoDB operation fails
        """
        try:
            now = datetime.now(UTC).isoformat()

            self.table.update_item(
                Key={"PK": f"COMPANY#{company_id}", "SK": f"USAGE#{period}"},
                UpdateExpression="""
                    SET pending_count = if_not_exists(pending_count, :zero) - :dec,
                        updated_at = :now
                """,
                ExpressionAttributeValues={
                    ":dec": count,
                    ":zero": 0,
                    ":now": now,
                },
            )

            logger.debug(
                f"Decremented pending count by {count} for period {period}",
                extra={"company_id": company_id, "period": period},
            )

        except ClientError as e:
            logger.error(f"Failed to decrement pending counter: {e}", exc_info=True)
            raise RuntimeError(f"Failed to decrement counter: {e}")

    def rollup_to_monthly(self, company_id: str, daily_period: str) -> UsageMetrics:
        """
        Roll up daily metrics into monthly aggregate.

        Args:
            company_id: Company ID
            daily_period: Daily period (YYYY-MM-DD)

        Returns:
            Updated monthly metrics

        Raises:
            RuntimeError: If rollup fails
        """
        try:
            # Get daily metrics
            daily_metrics = self.get(company_id, daily_period)
            if not daily_metrics:
                raise ValueError(f"Daily metrics not found for {daily_period}")

            # Extract year-month for monthly period
            monthly_period = daily_period[:7]  # "2025-01-11" → "2025-01"

            # Get or create monthly metrics
            monthly_metrics = self.create_or_get(company_id, monthly_period, "monthly")

            # Increment monthly totals with daily values
            now = datetime.now(UTC).isoformat()

            self.table.update_item(
                Key={"PK": f"COMPANY#{company_id}", "SK": f"USAGE#{monthly_period}"},
                UpdateExpression="""
                    SET total_requests = total_requests + :tr,
                        approved_count = approved_count + :ac,
                        rejected_count = rejected_count + :rc,
                        expired_count = expired_count + :ec,
                        webhook_deliveries = webhook_deliveries + :wd,
                        webhook_failures = webhook_failures + :wf,
                        updated_at = :now
                """,
                ExpressionAttributeValues={
                    ":tr": daily_metrics.total_requests,
                    ":ac": daily_metrics.approved_count,
                    ":rc": daily_metrics.rejected_count,
                    ":ec": daily_metrics.expired_count,
                    ":wd": daily_metrics.webhook_deliveries,
                    ":wf": daily_metrics.webhook_failures,
                    ":now": now,
                },
                ReturnValues="ALL_NEW",
            )

            logger.info(
                f"Rolled up {daily_period} metrics into {monthly_period}",
                extra={"company_id": company_id, "daily_period": daily_period},
            )

            # Fetch and return updated monthly metrics
            updated_monthly = self.get(company_id, monthly_period)
            if not updated_monthly:
                raise RuntimeError("Failed to fetch updated monthly metrics")

            return updated_monthly

        except ClientError as e:
            logger.error(f"Failed to rollup metrics: {e}", exc_info=True)
            raise RuntimeError(f"Failed to rollup metrics: {e}")

    # ========================================================================
    # MCP Usage Increment Methods
    # ========================================================================

    def increment_mcp_ask(self, company_id: str, period: str, count: int = 1) -> None:
        """
        Atomically increment MCP ask tool counter.

        Args:
            company_id: Company ID
            period: Period identifier (YYYY-MM-DD)
            count: Increment amount (default: 1)
        """
        self._increment_mcp_counter(company_id, period, "mcp_ask_count", count)

    def increment_mcp_pause(self, company_id: str, period: str, count: int = 1) -> None:
        """
        Atomically increment MCP pause_for_human tool counter.

        Args:
            company_id: Company ID
            period: Period identifier (YYYY-MM-DD)
            count: Increment amount (default: 1)
        """
        self._increment_mcp_counter(company_id, period, "mcp_pause_count", count)

    def increment_mcp_answer(self, company_id: str, period: str, count: int = 1) -> None:
        """
        Atomically increment MCP questions answered counter.

        Args:
            company_id: Company ID
            period: Period identifier (YYYY-MM-DD)
            count: Increment amount (default: 1)
        """
        self._increment_mcp_counter(company_id, period, "mcp_questions_answered", count)

    def _increment_mcp_counter(
        self, company_id: str, period: str, field: str, count: int = 1
    ) -> None:
        """
        Generic MCP counter increment.

        Args:
            company_id: Company ID
            period: Period identifier
            field: Counter field name
            count: Increment amount
        """
        try:
            now = datetime.now(UTC).isoformat()

            # Atomic increment with upsert-like behavior
            self.table.update_item(
                Key={"PK": f"COMPANY#{company_id}", "SK": f"USAGE#{period}"},
                UpdateExpression=f"""
                    SET {field} = if_not_exists({field}, :zero) + :inc,
                        updated_at = :now,
                        entity_type = if_not_exists(entity_type, :et),
                        company_id = if_not_exists(company_id, :cid),
                        period = if_not_exists(period, :period),
                        period_type = if_not_exists(period_type, :pt),
                        created_at = if_not_exists(created_at, :now)
                """,
                ExpressionAttributeValues={
                    ":inc": count,
                    ":zero": 0,
                    ":now": now,
                    ":et": "usage_metrics",
                    ":cid": company_id,
                    ":period": period,
                    ":pt": "daily",
                },
            )

            logger.debug(
                f"Incremented {field} by {count} for period {period}",
                extra={"company_id": company_id, "period": period, "field": field},
            )

        except ClientError as e:
            logger.error(f"Failed to increment MCP counter: {e}", exc_info=True)
            raise RuntimeError(f"Failed to increment MCP counter: {e}")

    def _item_to_model(self, item: dict) -> UsageMetrics:
        """Convert DynamoDB item to UsageMetrics model"""
        return UsageMetrics(
            company_id=item["company_id"],
            period=item["period"],
            period_type=item["period_type"],
            total_requests=item.get("total_requests", 0),
            approved_count=item.get("approved_count", 0),
            rejected_count=item.get("rejected_count", 0),
            pending_count=item.get("pending_count", 0),
            expired_count=item.get("expired_count", 0),
            webhook_deliveries=item.get("webhook_deliveries", 0),
            webhook_failures=item.get("webhook_failures", 0),
            mcp_ask_count=item.get("mcp_ask_count", 0),
            mcp_pause_count=item.get("mcp_pause_count", 0),
            mcp_questions_answered=item.get("mcp_questions_answered", 0),
            created_at=item["created_at"],
            updated_at=item["updated_at"],
        )
