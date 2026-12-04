"""
Webhook Repository

Implements CRUD operations for Webhooks in DynamoDB.

Table Design (updated for company-level webhooks):
- PK: COMPANY#{company_id}
- SK: WEBHOOK#{webhook_id}

Note: Legacy webhooks may have SK: PROJECT#{project_id}#WEBHOOK#{webhook_id}
The repository handles both formats for backwards compatibility.

Circuit Breaker Updates:
- Atomic increment of failure_count
- Conditional update to circuit_breaker_open when failure_count >= 3
"""

import logging
from datetime import UTC, datetime

import boto3
from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.webhook import Webhook

logger = logging.getLogger(__name__)

settings = get_portal_settings()


class WebhookRepository:
    """Repository for Webhook CRUD operations"""

    def __init__(self):
        dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = dynamodb.Table(settings.dynamodb_table_name)
        self.table_name = settings.dynamodb_table_name

    def create(self, webhook: Webhook) -> Webhook:
        """
        Create new Webhook record.

        Args:
            webhook: Webhook model instance

        Returns:
            Created webhook

        Raises:
            ValueError: If webhook already exists
            RuntimeError: If DynamoDB operation fails
        """
        try:
            # Use company-level SK (no project_id)
            item = {
                "PK": f"COMPANY#{webhook.company_id}",
                "SK": f"WEBHOOK#{webhook.webhook_id}",
                "entity_type": "webhook",
                "webhook_id": webhook.webhook_id,
                "company_id": webhook.company_id,
                "display_name": webhook.display_name,
                "url": webhook.url,
                "events": webhook.events,
                "enabled": webhook.enabled,
                "circuit_breaker_open": webhook.circuit_breaker_open,
                "failure_count": webhook.failure_count,
                "created_at": webhook.created_at,
                "updated_at": webhook.updated_at,
                "total_deliveries": webhook.total_deliveries,
                "successful_deliveries": webhook.successful_deliveries,
                "failed_deliveries": webhook.failed_deliveries,
                # Phase 42b - Authentication configuration
                "auth_mode": webhook.auth_mode,
                "outbound_auth_type": webhook.outbound_auth_type,
                "outbound_auth_header": webhook.outbound_auth_header,
                "callback_secret": webhook.callback_secret,  # Encrypted in service layer
                "use_outbound_secret_for_callback": webhook.use_outbound_secret_for_callback,
                "require_timestamp": webhook.require_timestamp,
                "timestamp_tolerance_seconds": webhook.timestamp_tolerance_seconds,
                # Phase 42b corrections
                "webhook_type": webhook.webhook_type or "notification",
            }

            # Add optional fields
            if webhook.description:
                item["description"] = webhook.description
            if webhook.project_id:
                item["project_id"] = webhook.project_id  # Legacy support
            # Environment scope (can be null for global)
            item["environment_id"] = webhook.environment_id
            if webhook.last_failure_at:
                item["last_failure_at"] = webhook.last_failure_at
            if webhook.last_success_at:
                item["last_success_at"] = webhook.last_success_at
            if webhook.outbound_auth_value:
                item["outbound_auth_value"] = webhook.outbound_auth_value  # Already encrypted
            if webhook.payload_template:
                item["payload_template"] = webhook.payload_template
            if webhook.callback_optional_fields:
                item["callback_optional_fields"] = webhook.callback_optional_fields

            # Put item with condition (prevent overwrites)
            self.table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(PK) AND attribute_not_exists(SK)",
            )

            logger.info(
                f"Created webhook: {webhook.webhook_id}",
                extra={
                    "company_id": webhook.company_id,
                    "webhook_id": webhook.webhook_id,
                    "display_name": webhook.display_name,
                    "url": webhook.url,
                },
            )

            return webhook

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Webhook already exists: {webhook.webhook_id}")
                raise ValueError(f"Webhook {webhook.webhook_id} already exists")
            else:
                logger.error(f"Failed to create webhook: {e}", exc_info=True)
                raise RuntimeError(f"Failed to create webhook: {e}")

    def get_by_id(self, company_id: str, project_id: str, webhook_id: str) -> Webhook | None:
        """
        Get Webhook by ID.

        Args:
            company_id: Company ID (partition key)
            project_id: Project ID
            webhook_id: Webhook ID

        Returns:
            Webhook if found, None otherwise
        """
        try:
            response = self.table.get_item(
                Key={
                    "PK": f"COMPANY#{company_id}",
                    "SK": f"PROJECT#{project_id}#WEBHOOK#{webhook_id}",
                }
            )

            item = response.get("Item")
            if not item:
                return None

            return self._item_to_model(item)

        except ClientError as e:
            logger.error(f"Failed to get webhook {webhook_id}: {e}", exc_info=True)
            raise RuntimeError(f"Failed to get webhook: {e}")

    def list_by_project(self, company_id: str, project_id: str, limit: int = 100, offset: int = 0, include_deleted: bool = False) -> list[Webhook]:
        """
        List all webhooks for a project with pagination.

        Args:
            company_id: Company ID
            project_id: Project ID
            limit: Max results to return
            offset: Number of results to skip (for pagination)
            include_deleted: If True, include soft-deleted webhooks

        Returns:
            List of webhooks for the project
        """
        try:
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(f"COMPANY#{company_id}")
                & Key("SK").begins_with(f"PROJECT#{project_id}#WEBHOOK#"),
            )

            items = response.get("Items", [])

            # Filter out deleted webhooks unless include_deleted is True
            if not include_deleted:
                items = [item for item in items if not item.get("is_deleted", False)]

            # Apply offset and limit
            items = items[offset:offset + limit]

            webhooks = [self._item_to_model(item) for item in items]

            logger.info(
                f"Listed {len(webhooks)} webhooks for project {project_id}",
                extra={"company_id": company_id, "project_id": project_id, "limit": limit, "offset": offset},
            )

            return webhooks

        except ClientError as e:
            logger.error(f"Failed to list webhooks for project {project_id}: {e}", exc_info=True)
            raise RuntimeError(f"Failed to list webhooks: {e}")

    def update(self, webhook: Webhook) -> Webhook:
        """
        Update existing webhook.

        Args:
            webhook: Updated webhook model

        Returns:
            Updated webhook

        Raises:
            ValueError: If webhook not found
            RuntimeError: If DynamoDB operation fails
        """
        try:
            # Build update expression dynamically
            update_expr = "SET updated_at = :updated_at"
            expr_values = {":updated_at": webhook.updated_at}
            expr_names = {"#url": "url"}  # 'url' is reserved word

            # Update display_name and description
            update_expr += ", display_name = :dn"
            expr_values[":dn"] = webhook.display_name
            if webhook.description:
                update_expr += ", description = :desc"
                expr_values[":desc"] = webhook.description

            # Update mutable fields
            update_expr += ", #url = :url, events = :events, enabled = :enabled"
            expr_values.update(
                {
                    ":url": webhook.url,
                    ":events": webhook.events,
                    ":enabled": webhook.enabled,
                }
            )

            # Update circuit breaker state
            update_expr += ", circuit_breaker_open = :cb_open, failure_count = :fc"
            expr_values.update(
                {
                    ":cb_open": webhook.circuit_breaker_open,
                    ":fc": webhook.failure_count,
                }
            )

            # Update optional timestamp fields
            if webhook.last_failure_at:
                update_expr += ", last_failure_at = :lf"
                expr_values[":lf"] = webhook.last_failure_at
            if webhook.last_success_at:
                update_expr += ", last_success_at = :ls"
                expr_values[":ls"] = webhook.last_success_at

            # Update statistics
            update_expr += ", total_deliveries = :td, successful_deliveries = :sd, failed_deliveries = :fd"
            expr_values.update(
                {
                    ":td": webhook.total_deliveries,
                    ":sd": webhook.successful_deliveries,
                    ":fd": webhook.failed_deliveries,
                }
            )

            # Authentication fields
            update_expr += ", auth_mode = :auth_mode, outbound_auth_type = :oat, outbound_auth_header = :oah"
            expr_values.update(
                {
                    ":auth_mode": webhook.auth_mode,
                    ":oat": webhook.outbound_auth_type,
                    ":oah": webhook.outbound_auth_header,
                }
            )
            if webhook.outbound_auth_value:
                update_expr += ", outbound_auth_value = :oav"
                expr_values[":oav"] = webhook.outbound_auth_value
            if webhook.callback_secret:
                update_expr += ", callback_secret = :cs"
                expr_values[":cs"] = webhook.callback_secret

            # Timestamp validation fields
            update_expr += ", require_timestamp = :rt, timestamp_tolerance_seconds = :tts"
            expr_values.update(
                {
                    ":rt": webhook.require_timestamp,
                    ":tts": webhook.timestamp_tolerance_seconds,
                }
            )

            # Payload configuration fields
            if webhook.payload_template:
                update_expr += ", payload_template = :pt"
                expr_values[":pt"] = webhook.payload_template
            if webhook.callback_optional_fields:
                update_expr += ", callback_optional_fields = :cof"
                expr_values[":cof"] = webhook.callback_optional_fields

            # Webhook type
            update_expr += ", webhook_type = :wt"
            expr_values[":wt"] = webhook.webhook_type or "notification"

            # Determine SK format based on whether project_id is set
            if webhook.project_id:
                sk = f"PROJECT#{webhook.project_id}#WEBHOOK#{webhook.webhook_id}"
            else:
                sk = f"WEBHOOK#{webhook.webhook_id}"

            self.table.update_item(
                Key={
                    "PK": f"COMPANY#{webhook.company_id}",
                    "SK": sk,
                },
                UpdateExpression=update_expr,
                ExpressionAttributeNames=expr_names,
                ExpressionAttributeValues=expr_values,
                ConditionExpression="attribute_exists(PK) AND attribute_exists(SK)",
            )

            logger.info(
                f"Updated webhook: {webhook.webhook_id}",
                extra={
                    "company_id": webhook.company_id,
                    "webhook_id": webhook.webhook_id,
                },
            )

            return webhook

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Webhook not found: {webhook.webhook_id}")
                raise ValueError(f"Webhook {webhook.webhook_id} not found")
            else:
                logger.error(f"Failed to update webhook: {e}", exc_info=True)
                raise RuntimeError(f"Failed to update webhook: {e}")

    def delete(self, company_id: str, project_id: str, webhook_id: str) -> None:
        """
        Delete webhook by ID.

        Args:
            company_id: Company ID
            project_id: Project ID
            webhook_id: Webhook ID

        Raises:
            ValueError: If webhook not found
            RuntimeError: If DynamoDB operation fails
        """
        try:
            self.table.delete_item(
                Key={
                    "PK": f"COMPANY#{company_id}",
                    "SK": f"PROJECT#{project_id}#WEBHOOK#{webhook_id}",
                },
                ConditionExpression="attribute_exists(PK) AND attribute_exists(SK)",
            )

            logger.info(
                f"Deleted webhook: {webhook_id}",
                extra={
                    "company_id": company_id,
                    "project_id": project_id,
                    "webhook_id": webhook_id,
                },
            )

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Webhook not found: {webhook_id}")
                raise ValueError(f"Webhook {webhook_id} not found")
            else:
                logger.error(f"Failed to delete webhook: {e}", exc_info=True)
                raise RuntimeError(f"Failed to delete webhook: {e}")

    def increment_failure_count(
        self, company_id: str, webhook_id: str
    ) -> tuple[int, bool]:
        """
        Atomically increment failure count and open circuit breaker if needed.

        Args:
            company_id: Company ID
            webhook_id: Webhook ID

        Returns:
            Tuple of (new_failure_count, circuit_breaker_opened)

        Raises:
            RuntimeError: If DynamoDB operation fails
        """
        try:
            now = datetime.now(UTC).isoformat()
            sk = f"WEBHOOK#{webhook_id}"

            response = self.table.update_item(
                Key={
                    "PK": f"COMPANY#{company_id}",
                    "SK": sk,
                },
                UpdateExpression="""
                    SET failure_count = if_not_exists(failure_count, :zero) + :inc,
                        last_failure_at = :now,
                        failed_deliveries = if_not_exists(failed_deliveries, :zero) + :inc,
                        total_deliveries = if_not_exists(total_deliveries, :zero) + :inc,
                        circuit_breaker_open = if_not_exists(circuit_breaker_open, :false)
                """,
                ExpressionAttributeValues={
                    ":inc": 1,
                    ":zero": 0,
                    ":now": now,
                    ":false": False,
                },
                ReturnValues="ALL_NEW",
            )

            item = response["Attributes"]
            new_failure_count = item["failure_count"]

            # Check if we need to open circuit breaker
            if new_failure_count >= 3 and not item.get("circuit_breaker_open", False):
                # Open circuit breaker
                self.table.update_item(
                    Key={
                        "PK": f"COMPANY#{company_id}",
                        "SK": sk,
                    },
                    UpdateExpression="SET circuit_breaker_open = :true",
                    ExpressionAttributeValues={":true": True},
                )

                logger.warning(
                    f"Circuit breaker opened for webhook {webhook_id} after {new_failure_count} failures",
                    extra={
                        "company_id": company_id,
                        "webhook_id": webhook_id,
                        "failure_count": new_failure_count,
                    },
                )

                return new_failure_count, True

            return new_failure_count, False

        except ClientError as e:
            logger.error(f"Failed to increment failure count: {e}", exc_info=True)
            raise RuntimeError(f"Failed to increment failure count: {e}")

    def record_success(self, company_id: str, webhook_id: str) -> None:
        """
        Record successful delivery (reset failure count).

        Args:
            company_id: Company ID
            webhook_id: Webhook ID

        Raises:
            RuntimeError: If DynamoDB operation fails
        """
        try:
            now = datetime.now(UTC).isoformat()

            self.table.update_item(
                Key={
                    "PK": f"COMPANY#{company_id}",
                    "SK": f"WEBHOOK#{webhook_id}",
                },
                UpdateExpression="""
                    SET failure_count = :zero,
                        last_success_at = :now,
                        successful_deliveries = if_not_exists(successful_deliveries, :zero) + :inc,
                        total_deliveries = if_not_exists(total_deliveries, :zero) + :inc
                """,
                ExpressionAttributeValues={
                    ":zero": 0,
                    ":now": now,
                    ":inc": 1,
                },
            )

            logger.info(
                f"Recorded successful delivery for webhook {webhook_id}",
                extra={"company_id": company_id, "webhook_id": webhook_id},
            )

        except ClientError as e:
            logger.error(f"Failed to record success: {e}", exc_info=True)
            raise RuntimeError(f"Failed to record success: {e}")

    def reset_circuit_breaker(self, company_id: str, project_id: str, webhook_id: str) -> None:
        """
        Manually reset circuit breaker.

        Args:
            company_id: Company ID
            project_id: Project ID
            webhook_id: Webhook ID

        Raises:
            RuntimeError: If DynamoDB operation fails
        """
        try:
            self.table.update_item(
                Key={
                    "PK": f"COMPANY#{company_id}",
                    "SK": f"PROJECT#{project_id}#WEBHOOK#{webhook_id}",
                },
                UpdateExpression="SET circuit_breaker_open = :false, failure_count = :zero",
                ExpressionAttributeValues={
                    ":false": False,
                    ":zero": 0,
                },
            )

            logger.info(
                f"Reset circuit breaker for webhook {webhook_id}",
                extra={"company_id": company_id, "webhook_id": webhook_id},
            )

        except ClientError as e:
            logger.error(f"Failed to reset circuit breaker: {e}", exc_info=True)
            raise RuntimeError(f"Failed to reset circuit breaker: {e}")

    def reset_stats(self, company_id: str, webhook_id: str) -> None:
        """
        Reset TEST delivery stats for a webhook (for cleaning up after testing).

        Resets ONLY test counters:
        - test_deliveries, test_successes, test_failures
        - circuit_breaker_open (since it may be affected by test failures)
        - failure_count (consecutive failures, also reset)

        Preserves LIVE counters:
        - total_deliveries, successful_deliveries, failed_deliveries (untouched)

        Args:
            company_id: Company ID
            webhook_id: Webhook ID

        Raises:
            RuntimeError: If DynamoDB operation fails
        """
        try:
            self.table.update_item(
                Key={
                    "PK": f"COMPANY#{company_id}",
                    "SK": f"WEBHOOK#{webhook_id}",
                },
                UpdateExpression="""
                    SET circuit_breaker_open = :false,
                        failure_count = :zero,
                        test_deliveries = :zero,
                        test_successes = :zero,
                        test_failures = :zero
                """,
                ExpressionAttributeValues={
                    ":false": False,
                    ":zero": 0,
                },
            )

            logger.info(
                f"Reset stats for webhook {webhook_id}",
                extra={"company_id": company_id, "webhook_id": webhook_id},
            )

        except ClientError as e:
            logger.error(f"Failed to reset stats: {e}", exc_info=True)
            raise RuntimeError(f"Failed to reset stats: {e}")

    def delete_test_logs(self, company_id: str, webhook_id: str) -> int:
        """
        Delete all delivery logs with source="test" for a webhook from Gateway table.

        Test logs are written to Gateway's lassare-main-{env} table with:
        - PK: WEBHOOK#{webhook_id}
        - SK: DELIVERY#{delivery_id}
        - source: "test"

        Args:
            company_id: Company ID (for logging)
            webhook_id: Webhook ID

        Returns:
            Number of logs deleted

        Raises:
            RuntimeError: If DynamoDB operation fails
        """
        import os

        try:
            # Get Gateway's DynamoDB table
            env = os.environ.get("ENVIRONMENT", "dev")
            gateway_table_name = f"lassare-main-{env}"
            dynamodb_resource = boto3.resource("dynamodb", region_name=settings.aws_region)
            gateway_table = dynamodb_resource.Table(gateway_table_name)

            # Query delivery logs for this webhook with source="test"
            response = gateway_table.query(
                KeyConditionExpression=Key("PK").eq(f"WEBHOOK#{webhook_id}")
                & Key("SK").begins_with("DELIVERY#"),
                FilterExpression=Attr("source").eq("test"),
            )

            items = response.get("Items", [])
            deleted_count = 0

            # Delete each test log
            with gateway_table.batch_writer() as batch:
                for item in items:
                    batch.delete_item(Key={"PK": item["PK"], "SK": item["SK"]})
                    deleted_count += 1

            logger.info(
                f"Deleted {deleted_count} test logs for webhook {webhook_id}",
                extra={"company_id": company_id, "webhook_id": webhook_id, "count": deleted_count, "table": gateway_table_name},
            )

            return deleted_count

        except ClientError as e:
            logger.error(f"Failed to delete test logs: {e}", exc_info=True)
            raise RuntimeError(f"Failed to delete test logs: {e}")

    def get_by_webhook_id_only(self, company_id: str, webhook_id: str) -> Webhook | None:
        """
        Get webhook by webhook_id alone (without project_id).

        Uses efficient direct get_item with known SK format (WEBHOOK#{webhook_id}).

        Args:
            company_id: Company ID
            webhook_id: Webhook ID

        Returns:
            Webhook if found, None otherwise
        """
        try:
            response = self.table.get_item(
                Key={
                    "PK": f"COMPANY#{company_id}",
                    "SK": f"WEBHOOK#{webhook_id}",
                }
            )

            item = response.get("Item")
            if not item:
                logger.debug(f"Webhook not found: {webhook_id} for company {company_id}")
                return None

            return self._item_to_model(item)

        except ClientError as e:
            logger.error(f"Failed to get webhook by ID {webhook_id}: {e}", exc_info=True)
            raise RuntimeError(f"Failed to get webhook: {e}")

    def update_by_webhook_id(self, company_id: str, webhook_id: str, updates: dict) -> Webhook | None:
        """
        Update webhook by webhook_id alone.

        First looks up the webhook, then updates.

        Args:
            company_id: Company ID
            webhook_id: Webhook ID
            updates: Dictionary of fields to update

        Returns:
            Updated webhook if found, None otherwise
        """
        # Use get_by_webhook_id which handles both new and legacy formats
        webhook = self.get_by_webhook_id(company_id, webhook_id)
        if not webhook:
            return None

        # Apply updates to webhook model
        now = datetime.now(UTC).isoformat()
        webhook.updated_at = now

        # Support display_name and description updates
        if "display_name" in updates:
            webhook.display_name = updates["display_name"]
        if "description" in updates:
            webhook.description = updates["description"]
        if "url" in updates:
            webhook.url = updates["url"]
        if "events" in updates:
            webhook.events = updates["events"]
        if "enabled" in updates:
            webhook.enabled = updates["enabled"]

        # Phase 42b authentication fields
        if "auth_mode" in updates:
            webhook.auth_mode = updates["auth_mode"]
        if "outbound_auth_type" in updates:
            webhook.outbound_auth_type = updates["outbound_auth_type"]
        if "outbound_auth_value" in updates:
            webhook.outbound_auth_value = updates["outbound_auth_value"]
        if "outbound_auth_header" in updates:
            webhook.outbound_auth_header = updates["outbound_auth_header"]
        if "callback_secret" in updates:
            webhook.callback_secret = updates["callback_secret"]

        # Timestamp validation fields
        if "require_timestamp" in updates:
            webhook.require_timestamp = updates["require_timestamp"]
        if "timestamp_tolerance_seconds" in updates:
            webhook.timestamp_tolerance_seconds = updates["timestamp_tolerance_seconds"]

        # Payload configuration fields
        if "payload_template" in updates:
            webhook.payload_template = updates["payload_template"]
        if "callback_optional_fields" in updates:
            webhook.callback_optional_fields = updates["callback_optional_fields"]

        # Webhook type
        if "webhook_type" in updates:
            webhook.webhook_type = updates["webhook_type"]

        # Update in DynamoDB
        return self.update(webhook)

    def delete_by_webhook_id(self, company_id: str, webhook_id: str) -> bool:
        """
        Delete webhook by webhook_id alone (without project_id).

        First looks up the webhook to get project_id, then deletes.

        Args:
            company_id: Company ID
            webhook_id: Webhook ID

        Returns:
            True if deleted, False if not found
        """
        # First get the webhook to find project_id
        webhook = self.get_by_webhook_id_only(company_id, webhook_id)
        if not webhook:
            return False

        # Delete using full key
        self.delete(company_id, webhook.project_id, webhook_id)
        return True

    def soft_delete_by_webhook_id(self, company_id: str, webhook_id: str) -> bool:
        """
        Soft delete webhook by setting is_deleted=True and enabled=False.

        Preserves the webhook record for delivery log access while preventing
        new deliveries.

        Supports both legacy format (WEBHOOK#{id}) and new format (PROJECT#{project_id}#WEBHOOK#{id}).

        Args:
            company_id: Company ID
            webhook_id: Webhook ID

        Returns:
            True if soft deleted, False if not found
        """
        webhook = self.get_by_webhook_id_only(company_id, webhook_id)
        if not webhook:
            return False

        now = datetime.now(UTC).isoformat()

        # Build SK based on whether webhook has project_id
        if webhook.project_id and webhook.project_id != "None":
            sk = f"PROJECT#{webhook.project_id}#WEBHOOK#{webhook_id}"
        else:
            # Legacy format
            sk = f"WEBHOOK#{webhook_id}"

        try:
            self.table.update_item(
                Key={
                    "PK": f"COMPANY#{company_id}",
                    "SK": sk,
                },
                UpdateExpression="SET is_deleted = :deleted, deleted_at = :deleted_at, enabled = :enabled, updated_at = :updated_at",
                ExpressionAttributeValues={
                    ":deleted": True,
                    ":deleted_at": now,
                    ":enabled": False,
                    ":updated_at": now,
                },
                ConditionExpression="attribute_exists(PK) AND attribute_exists(SK)",
            )

            logger.info(
                f"Soft deleted webhook {webhook_id}",
                extra={
                    "company_id": company_id,
                    "webhook_id": webhook_id,
                },
            )
            return True

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Webhook not found for soft delete: {webhook_id}")
                return False
            logger.error(f"Failed to soft delete webhook {webhook_id}: {e}", exc_info=True)
            raise RuntimeError(f"Failed to soft delete webhook: {e}")

    def reset_circuit_breaker_by_webhook_id(self, company_id: str, webhook_id: str) -> Webhook | None:
        """
        Reset circuit breaker by webhook_id alone (without project_id).

        Handles both company-level webhooks (SK: WEBHOOK#...) and legacy
        project-level webhooks (SK: PROJECT#...#WEBHOOK#...).

        Args:
            company_id: Company ID
            webhook_id: Webhook ID

        Returns:
            Updated webhook if found, None otherwise
        """
        # First get the webhook to determine its SK format
        webhook = self.get_by_webhook_id_only(company_id, webhook_id)
        if not webhook:
            return None

        # Determine SK format based on whether webhook has project_id
        if webhook.project_id:
            # Legacy project-level format
            sk = f"PROJECT#{webhook.project_id}#WEBHOOK#{webhook_id}"
        else:
            # New company-level format
            sk = f"WEBHOOK#{webhook_id}"

        # Reset circuit breaker directly with correct SK
        try:
            self.table.update_item(
                Key={
                    "PK": f"COMPANY#{company_id}",
                    "SK": sk,
                },
                UpdateExpression="SET circuit_breaker_open = :false, failure_count = :zero",
                ExpressionAttributeValues={
                    ":false": False,
                    ":zero": 0,
                },
            )

            logger.info(
                f"Reset circuit breaker for webhook {webhook_id}",
                extra={"company_id": company_id, "webhook_id": webhook_id},
            )

        except ClientError as e:
            logger.error(f"Failed to reset circuit breaker: {e}", exc_info=True)
            raise RuntimeError(f"Failed to reset circuit breaker: {e}")

        # Return updated webhook
        return self.get_by_webhook_id_only(company_id, webhook_id)

    def open_circuit_breaker_by_webhook_id(self, company_id: str, webhook_id: str) -> Webhook | None:
        """
        Manually open circuit breaker by webhook_id (for testing).

        Sets circuit_breaker_open to True without requiring actual failures.

        Args:
            company_id: Company ID
            webhook_id: Webhook ID

        Returns:
            Updated webhook if found, None otherwise
        """
        # First get the webhook to determine its SK format
        webhook = self.get_by_webhook_id_only(company_id, webhook_id)
        if not webhook:
            return None

        # Determine SK format based on whether webhook has project_id
        if webhook.project_id:
            sk = f"PROJECT#{webhook.project_id}#WEBHOOK#{webhook_id}"
        else:
            sk = f"WEBHOOK#{webhook_id}"

        # Open circuit breaker
        try:
            self.table.update_item(
                Key={
                    "PK": f"COMPANY#{company_id}",
                    "SK": sk,
                },
                UpdateExpression="SET circuit_breaker_open = :true",
                ExpressionAttributeValues={
                    ":true": True,
                },
            )

            logger.info(
                f"Opened circuit breaker for webhook {webhook_id}",
                extra={"company_id": company_id, "webhook_id": webhook_id},
            )

        except ClientError as e:
            logger.error(f"Failed to open circuit breaker: {e}", exc_info=True)
            raise RuntimeError(f"Failed to open circuit breaker: {e}")

        # Return updated webhook
        return self.get_by_webhook_id_only(company_id, webhook_id)

    def get_delivery_logs(
        self, company_id: str, webhook_id: str, limit: int = 50, next_token: str | None = None
    ) -> tuple[list, str | None]:
        """
        Get delivery logs for a webhook from Gateway's DynamoDB table.

        Queries Gateway's lassare-main-{env} table for WebhookDelivery records.
        Gateway stores deliveries with PK=WEBHOOK#{webhook_id}, SK=DELIVERY#{delivery_id}.

        Both real webhook deliveries (from approval events) and test webhook deliveries
        (from Portal UI) are stored in the Gateway table.

        Args:
            company_id: Company ID (for logging/validation)
            webhook_id: Webhook ID
            limit: Max results (default 50)
            next_token: Pagination token (base64-encoded LastEvaluatedKey)

        Returns:
            Tuple of (logs list, next_page_token)
        """
        import base64
        import json
        import os

        try:
            # Get Gateway's DynamoDB table
            env = os.environ.get("ENVIRONMENT", "dev")
            gateway_table_name = f"lassare-main-{env}"
            gateway_table = boto3.resource("dynamodb", region_name=settings.aws_region).Table(
                gateway_table_name
            )

            # Build query parameters for Gateway's schema
            # Gateway stores DeliveryRecords with GSI4:
            # GSI4PK=DELIVERY#{channel}#{recipient}, GSI4SK=timestamp
            query_params = {
                "IndexName": "GSI4",
                "KeyConditionExpression": Key("GSI4PK").eq(f"DELIVERY#webhook#{webhook_id}"),
                "ScanIndexForward": False,  # Most recent first
                "Limit": limit,
            }

            # Add pagination token if provided
            if next_token:
                try:
                    decoded = base64.b64decode(next_token).decode("utf-8")
                    query_params["ExclusiveStartKey"] = json.loads(decoded)
                except Exception:
                    logger.warning(f"Invalid pagination token: {next_token}")

            # Execute query against Gateway table
            response = gateway_table.query(**query_params)
            items = response.get("Items", [])

            # Convert Gateway's DeliveryRecord format to Portal's response format
            # DeliveryRecord fields: request_id, channel, recipient, status, timestamp,
            #                        error_code, error_message, status_code, latency_ms,
            #                        attempt, message_id, payload (only on errors)
            logs = []
            for item in items:
                # Map status: "sent" -> success, "failed" -> failure
                status = item.get("status", "").lower()
                display_status = "success" if status == "sent" else "failure"

                # Convert Decimal to int for latency_ms
                latency = item.get("latency_ms")
                if latency is not None:
                    latency = int(float(latency))

                logs.append({
                    "logId": f"{item.get('timestamp')}_{item.get('channel')}",  # Unique ID from SK
                    "webhookId": item.get("recipient"),  # recipient is the webhook_id
                    "projectId": item.get("project_id"),  # Project ID
                    "requestId": item.get("request_id"),
                    "eventType": "webhook.delivery",
                    "status": display_status,
                    "httpStatusCode": item.get("status_code"),
                    "responseTimeMs": latency,
                    "errorMessage": item.get("error_message"),
                    "attemptNumber": item.get("attempt", 1),
                    "createdAt": item.get("timestamp"),
                    "deliveredAt": item.get("timestamp") if status == "sent" else None,
                    "source": item.get("source", "live"),  # "live" for real deliveries, "test" for Portal tests
                    "payload": item.get("payload"),  # Only present on errors
                })

            # Build next page token
            next_page_token = None
            if "LastEvaluatedKey" in response:
                encoded = base64.b64encode(
                    json.dumps(response["LastEvaluatedKey"]).encode("utf-8")
                ).decode("utf-8")
                next_page_token = encoded

            logger.info(
                f"Retrieved {len(logs)} delivery logs from Gateway for webhook {webhook_id}",
                extra={"webhook_id": webhook_id, "count": len(logs), "table": gateway_table_name},
            )

            return logs, next_page_token

        except ClientError as e:
            logger.error(f"Failed to get delivery logs from Gateway: {e}")
            return [], None
        except Exception as e:
            logger.error(f"Unexpected error getting delivery logs: {e}", exc_info=True)
            return [], None

    def _item_to_model(self, item: dict) -> Webhook:
        """Convert DynamoDB item to Webhook model"""
        return Webhook(
            webhook_id=item["webhook_id"],
            company_id=item["company_id"],
            project_id=item.get("project_id"),  # Now optional
            display_name=item["display_name"],
            description=item.get("description"),
            url=item["url"],
            events=item["events"],
            enabled=item.get("enabled", True),
            is_deleted=item.get("is_deleted", False),
            deleted_at=item.get("deleted_at"),
            circuit_breaker_open=item.get("circuit_breaker_open", False),
            failure_count=item.get("failure_count", 0),
            last_failure_at=item.get("last_failure_at"),
            last_success_at=item.get("last_success_at"),
            created_at=item["created_at"],
            updated_at=item["updated_at"],
            total_deliveries=item.get("total_deliveries", 0),
            successful_deliveries=item.get("successful_deliveries", 0),
            failed_deliveries=item.get("failed_deliveries", 0),
            # Phase 42b - Authentication configuration
            auth_mode=item["auth_mode"],
            outbound_auth_type=item["outbound_auth_type"],
            outbound_auth_value=item.get("outbound_auth_value"),
            outbound_auth_header=item["outbound_auth_header"],
            callback_secret=item["callback_secret"],
            use_outbound_secret_for_callback=item["use_outbound_secret_for_callback"],
            require_timestamp=item["require_timestamp"],
            timestamp_tolerance_seconds=item["timestamp_tolerance_seconds"],
            # Phase 42b corrections
            webhook_type=item.get("webhook_type", "notification"),
            payload_template=item.get("payload_template"),
            callback_optional_fields=item.get("callback_optional_fields", []),
            # Environment scope
            environment_id=item.get("environment_id"),
        )

    def list_by_company(self, company_id: str, limit: int = 100, offset: int = 0, include_deleted: bool = False) -> list[Webhook]:
        """
        List all webhooks for a company.

        Uses efficient SK prefix query (WEBHOOK#) - no legacy format support needed.

        Args:
            company_id: Company ID
            limit: Max results to return
            offset: Number of results to skip (for pagination)
            include_deleted: If True, include soft-deleted webhooks

        Returns:
            List of all webhooks for the company
        """
        try:
            # Efficient query using SK prefix
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(f"COMPANY#{company_id}")
                & Key("SK").begins_with("WEBHOOK#"),
            )

            items = response.get("Items", [])

            # Filter out deleted webhooks unless include_deleted is True
            if not include_deleted:
                items = [item for item in items if not item.get("is_deleted", False)]

            # Apply offset and limit
            paginated_items = items[offset:offset + limit]

            webhooks = [self._item_to_model(item) for item in paginated_items]

            logger.info(
                f"Listed {len(webhooks)} webhooks for company (total: {len(items)})",
                extra={"company_id": company_id, "limit": limit, "offset": offset},
            )

            return webhooks

        except ClientError as e:
            logger.error(f"Failed to list webhooks for company {company_id}: {e}", exc_info=True)
            raise RuntimeError(f"Failed to list webhooks: {e}")

    def get_by_webhook_id(self, company_id: str, webhook_id: str) -> Webhook | None:
        """
        Get webhook by webhook_id (company-level).

        Alias for get_by_webhook_id_only() - both use efficient direct get_item.

        Args:
            company_id: Company ID
            webhook_id: Webhook ID

        Returns:
            Webhook if found, None otherwise
        """
        return self.get_by_webhook_id_only(company_id, webhook_id)
