"""
Stats Service

Gateway stats API endpoint for Portal dashboard.

Provides webhook health metrics:
- failed_webhooks: Number of messages in webhook DLQ
- circuit_breaker_open_count: Number of webhooks with circuit_state = "OPEN"
- recent_delivery_failures: Count of failed deliveries in last 24 hours

Cross-Feature Dependencies
"""

import logging
from datetime import UTC, datetime, timedelta

import boto3
from boto3.dynamodb.conditions import Attr

from src.models.webhook import CircuitState
from src.utils.config import get_settings

logger = logging.getLogger(__name__)


class StatsService:
    """
    Service for Gateway operational statistics.

    Exposes metrics for Portal admin dashboard without requiring
    Portal to directly access Gateway's SQS queues (architectural boundary).
    """

    def __init__(self):
        """Initialize with AWS clients."""
        settings = get_settings()
        self.sqs = boto3.client("sqs", region_name=settings.aws_region)
        self.dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = self.dynamodb.Table(settings.dynamodb_table_name)
        self.environment = settings.environment

    def get_stats(self, company_id: str | None = None) -> dict:
        """
        Get Gateway operational statistics.

        Args:
            company_id: Optional company ID to filter stats (admin can see all)

        Returns:
            Dict with:
                - failed_webhooks: Number of messages in webhook DLQ
                - circuit_breaker_open_count: Number of webhooks with OPEN circuit
                - recent_delivery_failures: Count of failed deliveries in last 24h
        """
        return {
            "failed_webhooks": self._get_dlq_depth(),
            "circuit_breaker_open_count": self._count_open_circuits(company_id),
            "recent_delivery_failures": self._count_recent_failures(company_id),
        }

    def _get_dlq_depth(self) -> int:
        """
        Get number of messages in webhook DLQ.

        Returns:
            Approximate message count in DLQ
        """
        try:
            dlq_name = f"lassare-webhook-dlq-{self.environment}"

            # Get queue URL
            response = self.sqs.get_queue_url(QueueName=dlq_name)
            queue_url = response["QueueUrl"]

            # Get queue attributes
            attrs = self.sqs.get_queue_attributes(
                QueueUrl=queue_url,
                AttributeNames=["ApproximateNumberOfMessages"],
            )

            count = int(attrs["Attributes"].get("ApproximateNumberOfMessages", 0))
            logger.debug(f"DLQ depth: {count}", extra={"dlq_name": dlq_name})
            return count

        except self.sqs.exceptions.QueueDoesNotExist:
            logger.warning(f"DLQ not found: lassare-webhook-dlq-{self.environment}")
            return 0
        except Exception as e:
            logger.error(f"Failed to get DLQ depth: {e}", exc_info=True)
            return 0

    def _count_open_circuits(self, company_id: str | None = None) -> int:
        """
        Count webhooks with circuit breaker in OPEN state.

        Args:
            company_id: Optional company ID filter

        Returns:
            Number of webhooks with OPEN circuit
        """
        try:
            # Scan for circuit states with OPEN status
            # Note: In production, consider using a GSI for better performance
            filter_expr = Attr("EntityType").eq("WEBHOOK_CIRCUIT_STATE") & Attr("circuit_state").eq(
                CircuitState.OPEN.value
            )

            response = self.table.scan(
                FilterExpression=filter_expr,
                Select="COUNT",
            )

            count = response.get("Count", 0)

            # If company_id provided, we need to filter by webhook ownership
            # This would require joining with webhook metadata - for now just return total
            if company_id:
                logger.debug(
                    "Company filter not applied to circuit count (all circuits counted)",
                    extra={"company_id": company_id},
                )

            logger.debug(f"Open circuits: {count}")
            return count

        except Exception as e:
            logger.error(f"Failed to count open circuits: {e}", exc_info=True)
            return 0

    def _count_recent_failures(self, company_id: str | None = None) -> int:
        """
        Count webhook delivery failures in last 24 hours.

        Args:
            company_id: Optional company ID filter

        Returns:
            Number of failed deliveries in last 24h
        """
        try:
            cutoff_time = (datetime.now(UTC) - timedelta(hours=24)).isoformat()

            # Build filter expression
            filter_expr = (
                Attr("EntityType").eq("WEBHOOK_DELIVERY")
                & Attr("status").eq("failed")
                & Attr("created_at").gte(cutoff_time)
            )

            # Note: In production, use a GSI with status+timestamp for efficiency
            response = self.table.scan(
                FilterExpression=filter_expr,
                Select="COUNT",
            )

            count = response.get("Count", 0)

            if company_id:
                logger.debug(
                    "Company filter not applied to failure count (all failures counted)",
                    extra={"company_id": company_id},
                )

            logger.debug(f"Recent delivery failures: {count}")
            return count

        except Exception as e:
            logger.error(f"Failed to count recent failures: {e}", exc_info=True)
            return 0


def create_stats_service() -> StatsService:
    """Factory function to create StatsService instance."""
    return StatsService()
