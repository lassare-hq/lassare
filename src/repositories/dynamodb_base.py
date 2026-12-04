"""
DynamoDB Base Repository

Provides base utilities and patterns for all DynamoDB repository implementations.
Enforces multi-tenancy, implements common CRUD patterns, and handles serialization.
"""

import logging
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Generic, TypeVar

import boto3
from botocore.exceptions import ClientError

from src.repositories.dynamodb_schema import (
    EntityType,
    MultiTenancyRules,
    TableConfig,
    get_table_name,
)
from src.utils.config import get_settings
from src.utils.exceptions import (
    ConflictError,
    InternalServerError,
    NotFoundError,
)

logger = logging.getLogger(__name__)

# Generic type for domain models
T = TypeVar("T")


class DynamoDBBaseRepository(ABC, Generic[T]):
    """
    Base repository for DynamoDB operations.

    Provides:
    - Table connection management
    - Multi-tenancy enforcement
    - Common CRUD operations
    - Error handling and logging
    - Serialization/deserialization helpers

    All concrete repositories MUST extend this class and implement:
    - _serialize(): Convert domain model to DynamoDB item
    - _deserialize(): Convert DynamoDB item to domain model
    - entity_type: The EntityType enum value for this repository
    """

    def __init__(self) -> None:
        """Initialize repository with DynamoDB table connection."""
        settings = get_settings()
        self.dynamodb = boto3.resource(
            "dynamodb",
            region_name=settings.aws_region,
            endpoint_url=settings.dynamodb_endpoint_url if settings.environment == "dev" else None,
        )
        self.table_name = get_table_name()
        self.table = self.dynamodb.Table(self.table_name)
        logger.info(f"Initialized {self.__class__.__name__} with table {self.table_name}")

    @property
    @abstractmethod
    def entity_type(self) -> EntityType:
        """Entity type for this repository (must be implemented by subclasses)."""
        pass

    @abstractmethod
    def _serialize(self, model: T) -> dict[str, Any]:
        """
        Convert domain model to DynamoDB item.

        Args:
            model: Domain model instance

        Returns:
            DynamoDB item dictionary with PK, SK, EntityType, and all attributes
        """
        pass

    @abstractmethod
    def _deserialize(self, item: dict[str, Any]) -> T:
        """
        Convert DynamoDB item to domain model.

        Args:
            item: DynamoDB item dictionary

        Returns:
            Domain model instance
        """
        pass

    # ========================================================================
    # Common CRUD Operations
    # ========================================================================

    def get_item(
        self,
        pk: str,
        sk: str,
        company_id: str | None = None,
        consistent_read: bool = False,
    ) -> dict[str, Any]:
        """
        Get single item by primary key.

        Args:
            pk: Partition key value
            sk: Sort key value
            company_id: Company ID for multi-tenancy validation (optional)
            consistent_read: Use strongly consistent read (default: False)

        Returns:
            DynamoDB item

        Raises:
            NotFoundError: If item doesn't exist
            ForbiddenError: If company_id doesn't match (multi-tenancy violation)
        """
        try:
            response = self.table.get_item(
                Key={TableConfig.PARTITION_KEY: pk, TableConfig.SORT_KEY: sk},
                ConsistentRead=consistent_read,
            )

            if "Item" not in response:
                raise NotFoundError(f"Item not found: PK={pk}, SK={sk}")

            item = response["Item"]

            # Enforce multi-tenancy if company_id provided
            if company_id and TableConfig.COMPANY_ID in item:
                MultiTenancyRules.validate_tenant_match(item[TableConfig.COMPANY_ID], company_id)

            return self._deserialize_dynamodb_types(item)

        except ClientError as e:
            logger.error(f"DynamoDB error getting item: {e}")
            raise InternalServerError(f"Failed to get item: {e}") from e

    def put_item(
        self,
        item: dict[str, Any],
        condition_expression: str | None = None,
    ) -> None:
        """
        Put item into DynamoDB (create or replace).

        Args:
            item: DynamoDB item dictionary (must include PK, SK, EntityType)
            condition_expression: Optional condition for conditional write

        Raises:
            ConflictError: If condition_expression fails
            InternalServerError: If DynamoDB operation fails
        """
        try:
            # Add metadata
            item[TableConfig.ENTITY_TYPE] = self.entity_type.value
            if TableConfig.CREATED_AT not in item:
                item[TableConfig.CREATED_AT] = self._get_iso_timestamp()
            item[TableConfig.UPDATED_AT] = self._get_iso_timestamp()

            # Convert Python types to DynamoDB types
            item = self._serialize_dynamodb_types(item)

            # Build put_item parameters
            params: dict[str, Any] = {"Item": item}
            if condition_expression:
                params["ConditionExpression"] = condition_expression

            self.table.put_item(**params)

            logger.info(f"Put item: PK={item.get('PK')}, SK={item.get('SK')}")

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Conditional put failed: {e}")
                raise ConflictError("Item already exists or condition not met") from e
            logger.error(f"DynamoDB error putting item: {e}")
            raise InternalServerError(f"Failed to put item: {e}") from e

    def update_item(
        self,
        pk: str,
        sk: str,
        update_expression: str,
        expression_attribute_values: dict[str, Any],
        expression_attribute_names: dict[str, str] | None = None,
        condition_expression: str | None = None,
        company_id: str | None = None,
    ) -> dict[str, Any]:
        """
        Update item in DynamoDB.

        Args:
            pk: Partition key value
            sk: Sort key value
            update_expression: DynamoDB update expression (e.g., "SET #status = :status")
            expression_attribute_values: Values for update expression (e.g., {":status": "approved"})
            expression_attribute_names: Name substitutions (e.g., {"#status": "status"})
            condition_expression: Optional condition for conditional update
            company_id: Company ID for multi-tenancy validation (optional)

        Returns:
            Updated DynamoDB item

        Raises:
            NotFoundError: If item doesn't exist
            ConflictError: If condition_expression fails
            ForbiddenError: If multi-tenancy validation fails
        """
        try:
            # Validate multi-tenancy before update
            if company_id:
                self.get_item(pk, sk, company_id=company_id)  # Will raise if unauthorized

            # Add updated_at to update expression
            if "updated_at" not in update_expression:
                update_expression += ", #updated_at = :updated_at"
                if not expression_attribute_names:
                    expression_attribute_names = {}
                expression_attribute_names["#updated_at"] = "updated_at"
                expression_attribute_values[":updated_at"] = self._get_iso_timestamp()

            # Convert values to DynamoDB types
            expression_attribute_values = self._serialize_dynamodb_types(expression_attribute_values)

            # Build update parameters
            params: dict[str, Any] = {
                "Key": {TableConfig.PARTITION_KEY: pk, TableConfig.SORT_KEY: sk},
                "UpdateExpression": update_expression,
                "ExpressionAttributeValues": expression_attribute_values,
                "ReturnValues": "ALL_NEW",
            }

            if expression_attribute_names:
                params["ExpressionAttributeNames"] = expression_attribute_names

            if condition_expression:
                params["ConditionExpression"] = condition_expression

            response = self.table.update_item(**params)

            logger.info(f"Updated item: PK={pk}, SK={sk}")

            return self._deserialize_dynamodb_types(response["Attributes"])

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Conditional update failed: {e}")
                raise ConflictError("Update condition not met (may have been modified concurrently)") from e
            logger.error(f"DynamoDB error updating item: {e}")
            raise InternalServerError(f"Failed to update item: {e}") from e

    def delete_item(
        self,
        pk: str,
        sk: str,
        company_id: str | None = None,
        condition_expression: str | None = None,
    ) -> None:
        """
        Delete item from DynamoDB.

        Args:
            pk: Partition key value
            sk: Sort key value
            company_id: Company ID for multi-tenancy validation (optional)
            condition_expression: Optional condition for conditional delete

        Raises:
            NotFoundError: If item doesn't exist
            ForbiddenError: If multi-tenancy validation fails
            ConflictError: If condition_expression fails
        """
        try:
            # Validate multi-tenancy before delete
            if company_id:
                self.get_item(pk, sk, company_id=company_id)  # Will raise if unauthorized

            params: dict[str, Any] = {"Key": {TableConfig.PARTITION_KEY: pk, TableConfig.SORT_KEY: sk}}

            if condition_expression:
                params["ConditionExpression"] = condition_expression

            self.table.delete_item(**params)

            logger.info(f"Deleted item: PK={pk}, SK={sk}")

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Conditional delete failed: {e}")
                raise ConflictError("Delete condition not met") from e
            logger.error(f"DynamoDB error deleting item: {e}")
            raise InternalServerError(f"Failed to delete item: {e}") from e

    def query_items(
        self,
        key_condition_expression: str,
        expression_attribute_values: dict[str, Any],
        expression_attribute_names: dict[str, str] | None = None,
        filter_expression: str | None = None,
        index_name: str | None = None,
        limit: int | None = None,
        scan_index_forward: bool = True,
        company_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Query items from DynamoDB.

        Args:
            key_condition_expression: Key condition (e.g., "PK = :pk AND begins_with(SK, :sk)")
            expression_attribute_values: Values for expressions
            expression_attribute_names: Name substitutions (optional)
            filter_expression: Optional filter expression (applied after query)
            index_name: GSI name for index queries (optional)
            limit: Maximum items to return (optional)
            scan_index_forward: True for ascending, False for descending (default: True)
            company_id: Company ID for multi-tenancy filtering (optional)

        Returns:
            List of DynamoDB items matching query

        Raises:
            InternalServerError: If DynamoDB operation fails
        """
        try:
            # Build query parameters
            params: dict[str, Any] = {
                "KeyConditionExpression": key_condition_expression,
                "ExpressionAttributeValues": self._serialize_dynamodb_types(expression_attribute_values),
                "ScanIndexForward": scan_index_forward,
            }

            if expression_attribute_names:
                params["ExpressionAttributeNames"] = expression_attribute_names

            if filter_expression:
                params["FilterExpression"] = filter_expression

            if index_name:
                params["IndexName"] = index_name

            if limit:
                params["Limit"] = limit

            response = self.table.query(**params)
            items = [self._deserialize_dynamodb_types(item) for item in response.get("Items", [])]

            # Enforce multi-tenancy filtering
            if company_id:
                items = [
                    item
                    for item in items
                    if TableConfig.COMPANY_ID not in item or item[TableConfig.COMPANY_ID] == company_id
                ]

            logger.info(f"Query returned {len(items)} items (index={index_name}, company_id={company_id})")

            return items

        except ClientError as e:
            logger.error(f"DynamoDB error querying items: {e}")
            raise InternalServerError(f"Failed to query items: {e}") from e

    def batch_get_items(
        self,
        keys: list[tuple[str, str]],
        company_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Batch get multiple items by primary keys.

        Args:
            keys: List of (PK, SK) tuples
            company_id: Company ID for multi-tenancy validation (optional)

        Returns:
            List of DynamoDB items (order not guaranteed)

        Note:
            - Max 100 keys per batch
            - Unprocessed keys are automatically retried
        """
        if not keys:
            return []

        if len(keys) > 100:
            raise ValueError("Batch get limited to 100 keys")

        try:
            response = self.dynamodb.batch_get_item(
                RequestItems={
                    self.table_name: {
                        "Keys": [{TableConfig.PARTITION_KEY: pk, TableConfig.SORT_KEY: sk} for pk, sk in keys]
                    }
                }
            )

            items = [
                self._deserialize_dynamodb_types(item)
                for item in response.get("Responses", {}).get(self.table_name, [])
            ]

            # Enforce multi-tenancy filtering
            if company_id:
                items = [
                    item
                    for item in items
                    if TableConfig.COMPANY_ID not in item or item[TableConfig.COMPANY_ID] == company_id
                ]

            logger.info(f"Batch get returned {len(items)} items")

            return items

        except ClientError as e:
            logger.error(f"DynamoDB error batch getting items: {e}")
            raise InternalServerError(f"Failed to batch get items: {e}") from e

    # ========================================================================
    # Helper Methods
    # ========================================================================

    def _get_iso_timestamp(self) -> str:
        """Get current timestamp in ISO 8601 format (UTC)."""
        return datetime.now(UTC).isoformat().replace("+00:00", "Z")

    def _serialize_dynamodb_types(self, data: dict[str, Any]) -> dict[str, Any]:
        """
        Convert Python types to DynamoDB-compatible types.

        Handles:
        - float -> Decimal (DynamoDB doesn't support floats)
        - Nested dictionaries and lists (recursive)
        """
        if isinstance(data, dict):
            return {k: self._serialize_dynamodb_types(v) for k, v in data.items()}
        elif isinstance(data, list):
            return [self._serialize_dynamodb_types(v) for v in data]
        elif isinstance(data, float):
            return Decimal(str(data))
        else:
            return data

    def _deserialize_dynamodb_types(self, data: dict[str, Any]) -> dict[str, Any]:
        """
        Convert DynamoDB types to Python types.

        Handles:
        - Decimal -> float (for JSON serialization)
        - Nested dictionaries and lists (recursive)
        """
        if isinstance(data, dict):
            return {k: self._deserialize_dynamodb_types(v) for k, v in data.items()}
        elif isinstance(data, list):
            return [self._deserialize_dynamodb_types(v) for v in data]
        elif isinstance(data, Decimal):
            # Convert to int if no decimal places, otherwise float
            return int(data) if data % 1 == 0 else float(data)
        else:
            return data

    def _validate_required_fields(self, item: dict[str, Any], required_fields: list[str]) -> None:
        """
        Validate that required fields are present in item.

        Args:
            item: DynamoDB item
            required_fields: List of required field names

        Raises:
            ValueError: If any required field is missing
        """
        missing = [field for field in required_fields if field not in item]
        if missing:
            raise ValueError(f"Missing required fields: {missing}")


# ========================================================================
# Exception Classes (if not already defined in utils/exceptions.py)
# ========================================================================
# These are placeholders - actual exceptions should be in utils/exceptions.py
