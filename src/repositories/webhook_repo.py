"""
Webhook Repositories

Webhook and WebhookDelivery repositories.

Provides:
- Webhook CRUD operations with multi-tenancy
- Webhook delivery tracking with retry management
- Query webhooks by company, event type

Webhooks & Extensions
"""

import logging
from datetime import UTC, datetime

import boto3
from boto3.dynamodb.conditions import Attr, Key

from src.models.webhook import CircuitState, Webhook, WebhookCircuitState, WebhookDelivery, WebhookStatus
from src.utils.config import get_settings
from src.utils.exceptions import ConflictError, NotFoundError, RepositoryError

logger = logging.getLogger(__name__)


class WebhookRepository:
    """
    Repository for managing Webhook entities in DynamoDB.

    Features:
    - Register/list/delete webhooks
    - Multi-tenancy with company_id filtering
    - GSI1 for company-wide queries
    """

    def __init__(self):
        """Initialize repository with DynamoDB table."""
        settings = get_settings()
        self.dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = self.dynamodb.Table(settings.dynamodb_table_name)

    def create(self, webhook: Webhook) -> Webhook:
        """
        Register new webhook.

        Args:
            webhook: Webhook to register

        Returns:
            Registered Webhook

        Raises:
            ConflictError: If webhook_id already exists
        """
        try:
            item = webhook.to_dynamodb_item()

            self.table.put_item(Item=item, ConditionExpression="attribute_not_exists(PK)")

            logger.info(
                f"Registered webhook {webhook.webhook_id}",
                extra={
                    "webhook_id": webhook.webhook_id,
                    "company_id": webhook.company_id,
                    "target_url": webhook.target_url,
                },
            )

            return webhook

        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            raise ConflictError(f"Webhook {webhook.webhook_id} already exists") from None
        except Exception as e:
            logger.error(f"Failed to create webhook: {e}", exc_info=True)
            raise RepositoryError(f"Failed to create webhook: {e}") from e

    def get(self, webhook_id: str, company_id: str) -> Webhook | None:
        """
        Get webhook by ID with multi-tenancy check.

        Args:
            webhook_id: Webhook ID
            company_id: Company ID for multi-tenancy

        Returns:
            Webhook or None if not found
        """
        try:
            response = self.table.get_item(Key={"PK": f"WEBHOOK#{webhook_id}", "SK": "METADATA"})

            item = response.get("Item")
            if not item:
                return None

            # Multi-tenancy check
            if item.get("company_id") != company_id:
                logger.warning(
                    f"Access denied to webhook {webhook_id} for company {company_id}",
                    extra={"webhook_id": webhook_id, "company_id": company_id},
                )
                return None

            return Webhook.from_dynamodb_item(item)

        except Exception as e:
            logger.error(f"Failed to get webhook: {e}", exc_info=True)
            raise RepositoryError(f"Failed to get webhook: {e}") from e

    def list_by_company(self, company_id: str) -> list[Webhook]:
        """
        List all webhooks for a company.

        Args:
            company_id: Company ID

        Returns:
            List of Webhook objects
        """
        try:
            response = self.table.query(
                IndexName="GSI1",
                KeyConditionExpression=Key("GSI1PK").eq(f"COMPANY#{company_id}"),
                FilterExpression=Attr("EntityType").eq("WEBHOOK"),
            )

            webhooks = []
            for item in response.get("Items", []):
                webhooks.append(Webhook.from_dynamodb_item(item))

            return webhooks

        except Exception as e:
            logger.error(f"Failed to list webhooks: {e}", exc_info=True)
            raise RepositoryError(f"Failed to list webhooks: {e}") from e

    def delete(self, webhook_id: str, company_id: str) -> bool:
        """
        Delete webhook.

        Args:
            webhook_id: Webhook ID
            company_id: Company ID for multi-tenancy check

        Returns:
            True if deleted

        Raises:
            NotFoundError: If webhook not found or access denied
        """
        try:
            self.table.delete_item(
                Key={"PK": f"WEBHOOK#{webhook_id}", "SK": "METADATA"},
                ConditionExpression="attribute_exists(PK) AND company_id = :company_id",
                ExpressionAttributeValues={":company_id": company_id},
            )

            logger.info(f"Deleted webhook {webhook_id}", extra={"webhook_id": webhook_id, "company_id": company_id})

            return True

        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            raise NotFoundError(f"Webhook {webhook_id} not found or access denied") from None
        except Exception as e:
            logger.error(f"Failed to delete webhook: {e}", exc_info=True)
            raise RepositoryError(f"Failed to delete webhook: {e}") from e

    def update_failure_count(self, webhook_id: str, failure_count: int) -> None:
        """
        Update webhook failure count (for circuit breaker).

        Args:
            webhook_id: Webhook ID
            failure_count: New failure count
        """
        try:
            self.table.update_item(
                Key={"PK": f"WEBHOOK#{webhook_id}", "SK": "METADATA"},
                UpdateExpression="SET failure_count = :count",
                ExpressionAttributeValues={":count": failure_count},
            )
        except Exception as e:
            logger.error(f"Failed to update failure count: {e}", exc_info=True)

    def update_last_delivery(self, webhook_id: str) -> None:
        """
        Update last delivery timestamp.

        Args:
            webhook_id: Webhook ID
        """
        try:
            self.table.update_item(
                Key={"PK": f"WEBHOOK#{webhook_id}", "SK": "METADATA"},
                UpdateExpression="SET last_delivery_at = :timestamp, failure_count = :zero",
                ExpressionAttributeValues={":timestamp": datetime.now(UTC).isoformat(), ":zero": 0},
            )
        except Exception as e:
            logger.error(f"Failed to update last delivery: {e}", exc_info=True)


class WebhookDeliveryRepository:
    """
    Repository for tracking webhook delivery attempts.

    Features:
    - Track delivery attempts with status
    - Query deliveries by webhook or request
    - Support retry scheduling
    """

    def __init__(self):
        """Initialize repository with DynamoDB table."""
        settings = get_settings()
        self.dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = self.dynamodb.Table(settings.dynamodb_table_name)

    def create(self, delivery: WebhookDelivery) -> WebhookDelivery:
        """
        Create delivery record.

        Args:
            delivery: WebhookDelivery to create

        Returns:
            Created WebhookDelivery
        """
        try:
            item = delivery.to_dynamodb_item()

            self.table.put_item(Item=item)

            logger.debug(
                f"Created delivery record {delivery.delivery_id}",
                extra={
                    "delivery_id": delivery.delivery_id,
                    "webhook_id": delivery.webhook_id,
                    "status": delivery.status.value,
                },
            )

            return delivery

        except Exception as e:
            logger.error(f"Failed to create delivery: {e}", exc_info=True)
            raise RepositoryError(f"Failed to create delivery: {e}") from e

    def update_status(
        self,
        delivery_id: str,
        webhook_id: str,
        status: WebhookStatus,
        response_code: int | None = None,
        response_body: str | None = None,
        error_message: str | None = None,
        latency_ms: float | None = None,
    ) -> None:
        """
        Update delivery status after attempt.

        Args:
            delivery_id: Delivery ID
            webhook_id: Webhook ID
            status: New status
            response_code: HTTP response code
            response_body: Response body (truncated)
            error_message: Error message if failed
            latency_ms: Delivery latency
        """
        try:
            update_expr = "SET #status = :status"
            expr_attr_names = {"#status": "status"}
            expr_attr_values = {":status": status.value}

            if status == WebhookStatus.SUCCESS:
                update_expr += ", delivered_at = :delivered_at"
                expr_attr_values[":delivered_at"] = datetime.now(UTC).isoformat()

            if response_code:
                update_expr += ", response_code = :response_code"
                expr_attr_values[":response_code"] = response_code

            if response_body:
                update_expr += ", response_body = :response_body"
                expr_attr_values[":response_body"] = response_body[:1024]

            if error_message:
                update_expr += ", error_message = :error_message"
                expr_attr_values[":error_message"] = error_message

            if latency_ms:
                update_expr += ", latency_ms = :latency_ms"
                expr_attr_values[":latency_ms"] = latency_ms

            self.table.update_item(
                Key={"PK": f"WEBHOOK#{webhook_id}", "SK": f"DELIVERY#{delivery_id}"},
                UpdateExpression=update_expr,
                ExpressionAttributeNames=expr_attr_names,
                ExpressionAttributeValues=expr_attr_values,
            )

        except Exception as e:
            logger.error(f"Failed to update delivery status: {e}", exc_info=True)

    def list_by_webhook(self, webhook_id: str, limit: int = 100) -> list[WebhookDelivery]:
        """
        List deliveries for a webhook.

        Args:
            webhook_id: Webhook ID
            limit: Maximum results

        Returns:
            List of WebhookDelivery objects
        """
        try:
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(f"WEBHOOK#{webhook_id}") & Key("SK").begins_with("DELIVERY#"),
                Limit=limit,
                ScanIndexForward=False,  # Newest first
            )

            deliveries = []
            for item in response.get("Items", []):
                deliveries.append(WebhookDelivery.from_dynamodb_item(item))

            return deliveries

        except Exception as e:
            logger.error(f"Failed to list deliveries: {e}", exc_info=True)
            raise RepositoryError(f"Failed to list deliveries: {e}") from e


class WebhookCircuitStateRepository:
    """
    Repository for managing WebhookCircuitState entities.

    Features:
    - Get/update circuit state with TTL of 24 hours for auto-reset
    - Track consecutive failures and rolling window
    - Support circuit breaker state transitions
    """

    def __init__(self):
        """Initialize repository with DynamoDB table."""
        settings = get_settings()
        self.dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = self.dynamodb.Table(settings.dynamodb_table_name)

    def get(self, webhook_id: str) -> WebhookCircuitState:
        """
        Get circuit state for webhook.

        If no circuit state exists, returns default (CLOSED state).

        Args:
            webhook_id: Webhook ID

        Returns:
            WebhookCircuitState
        """
        try:
            response = self.table.get_item(Key={"PK": f"WEBHOOK#{webhook_id}", "SK": "CIRCUIT_STATE"})

            if "Item" in response:
                return WebhookCircuitState.from_dynamodb_item(response["Item"])
            else:
                # Return default circuit state (CLOSED)
                return WebhookCircuitState(
                    webhookId=webhook_id,
                    circuitState=CircuitState.CLOSED,
                    lastStateChange=datetime.now(UTC).isoformat(),
                )

        except Exception as e:
            logger.error(f"Failed to get circuit state: {e}", exc_info=True)
            raise RepositoryError(f"Failed to get circuit state: {e}") from e

    def update(self, circuit_state: WebhookCircuitState) -> WebhookCircuitState:
        """
        Update circuit state.

        Args:
            circuit_state: WebhookCircuitState to update

        Returns:
            Updated WebhookCircuitState
        """
        try:
            item = circuit_state.to_dynamodb_item()
            self.table.put_item(Item=item)

            logger.info(
                f"Updated circuit state for webhook {circuit_state.webhook_id}",
                extra={
                    "webhook_id": circuit_state.webhook_id,
                    "circuit_state": circuit_state.circuit_state.value,
                    "failure_count": circuit_state.failure_count,
                },
            )

            return circuit_state

        except Exception as e:
            logger.error(f"Failed to update circuit state: {e}", exc_info=True)
            raise RepositoryError(f"Failed to update circuit state: {e}") from e
