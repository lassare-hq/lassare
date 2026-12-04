"""
DynamoDB Base Repository for Portal

Provides base utilities and patterns for all DynamoDB repository implementations.
Enforces multi-tenancy via company_id, implements common CRUD patterns, and handles serialization.

Reused pattern from src/repositories/dynamodb_base.py (shared components).
"""

import logging
from abc import ABC, abstractmethod
from datetime import datetime
from decimal import Decimal
from typing import Any, Generic, TypeVar

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)

# Generic type for domain models
T = TypeVar("T")


class DynamoDBBaseRepository(ABC, Generic[T]):
    """
    Base repository for DynamoDB operations in Customer Portal.

    Provides:
    - Table connection management
    - Multi-tenancy enforcement via company_id partition keys
    - Common CRUD operations (get, put, update, delete, query)
    - Error handling and logging
    - Serialization/deserialization helpers
    - Consistent read support

    All concrete repositories MUST extend this class and implement:
    - _serialize(): Convert domain model to DynamoDB item
    - _deserialize(): Convert DynamoDB item to domain model
    - entity_type: String identifier for this entity type
    """

    def __init__(self, table_name: str, region_name: str = "us-east-1") -> None:
        """
        Initialize repository with DynamoDB table connection.

        Args:
            table_name: DynamoDB table name (lassare-portal-{env})
            region_name: AWS region (default: us-east-1)
        """
        self.dynamodb = boto3.resource("dynamodb", region_name=region_name)
        self.table_name = table_name
        self.table = self.dynamodb.Table(table_name)
        logger.info(f"Initialized {self.__class__.__name__} with table {table_name}")

    @property
    @abstractmethod
    def entity_type(self) -> str:
        """Entity type identifier (e.g., 'Company', 'User', 'Webhook')."""
        pass

    @abstractmethod
    def _serialize(self, model: T) -> dict[str, Any]:
        """
        Convert domain model to DynamoDB item.

        Args:
            model: Domain model instance (Pydantic model)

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
            Domain model instance (Pydantic model)
        """
        pass

    # ========================================================================
    # Common CRUD Operations
    # ========================================================================

    def get(self, pk: str, sk: str, consistent_read: bool = False) -> T | None:
        """
        Get single item by partition key and sort key.

        Args:
            pk: Partition key value (e.g., "COMPANY#comp_123")
            sk: Sort key value (e.g., "METADATA")
            consistent_read: Use strongly consistent read (default: False)
                           Set to True when the latest write must be visible

        Returns:
            Domain model instance or None if not found

        Raises:
            Exception: If DynamoDB operation fails
        """
        try:
            response = self.table.get_item(Key={"PK": pk, "SK": sk}, ConsistentRead=consistent_read)

            if "Item" not in response:
                logger.debug(f"Item not found: PK={pk}, SK={sk}")
                return None

            return self._deserialize(response["Item"])

        except ClientError as e:
            error_code = e.response["Error"]["Code"]
            logger.error(f"DynamoDB get error: {error_code} - {e}")
            raise

    def put(self, model: T, condition_expression: str | None = None) -> T:
        """
        Put (create or replace) item in DynamoDB.

        Args:
            model: Domain model instance
            condition_expression: Optional condition (e.g., "attribute_not_exists(PK)")

        Returns:
            The created/updated model

        Raises:
            ConflictError: If condition check fails (e.g., item already exists)
            Exception: If DynamoDB operation fails
        """
        try:
            item = self._serialize(model)

            put_kwargs = {"Item": item}
            if condition_expression:
                put_kwargs["ConditionExpression"] = condition_expression

            self.table.put_item(**put_kwargs)
            logger.info(f"Put item: PK={item['PK']}, SK={item['SK']}")
            return model

        except ClientError as e:
            error_code = e.response["Error"]["Code"]
            if error_code == "ConditionalCheckFailedException":
                logger.warning(f"Condition check failed for put: {condition_expression}")
                raise
            logger.error(f"DynamoDB put error: {error_code} - {e}")
            raise

    def delete(self, pk: str, sk: str) -> None:
        """
        Delete item from DynamoDB.

        Args:
            pk: Partition key value
            sk: Sort key value

        Raises:
            Exception: If DynamoDB operation fails
        """
        try:
            self.table.delete_item(Key={"PK": pk, "SK": sk})
            logger.info(f"Deleted item: PK={pk}, SK={sk}")

        except ClientError as e:
            error_code = e.response["Error"]["Code"]
            logger.error(f"DynamoDB delete error: {error_code} - {e}")
            raise

    def query_by_pk(
        self, pk: str, sk_prefix: str | None = None, consistent_read: bool = False, limit: int | None = None
    ) -> list[T]:
        """
        Query items by partition key (and optional sort key prefix).

        Args:
            pk: Partition key value
            sk_prefix: Optional sort key prefix for begins_with filter
            consistent_read: Use strongly consistent read (default: False)
            limit: Maximum number of items to return

        Returns:
            List of domain model instances

        Raises:
            Exception: If DynamoDB operation fails
        """
        try:
            query_kwargs = {
                "KeyConditionExpression": boto3.dynamodb.conditions.Key("PK").eq(pk),
                "ConsistentRead": consistent_read,
            }

            if sk_prefix:
                query_kwargs["KeyConditionExpression"] &= boto3.dynamodb.conditions.Key("SK").begins_with(sk_prefix)

            if limit:
                query_kwargs["Limit"] = limit

            response = self.table.query(**query_kwargs)
            items = response.get("Items", [])

            logger.debug(f"Query returned {len(items)} items for PK={pk}")
            return [self._deserialize(item) for item in items]

        except ClientError as e:
            error_code = e.response["Error"]["Code"]
            logger.error(f"DynamoDB query error: {error_code} - {e}")
            raise

    def query_gsi(
        self, index_name: str, pk_value: str, sk_value: str | None = None, limit: int | None = None
    ) -> list[T]:
        """
        Query Global Secondary Index.

        Args:
            index_name: GSI name (e.g., "GSI1", "GSI2")
            pk_value: GSI partition key value
            sk_value: Optional GSI sort key value
            limit: Maximum number of items to return

        Returns:
            List of domain model instances

        Raises:
            Exception: If DynamoDB operation fails
        """
        try:
            pk_attr = f"{index_name}PK"
            sk_attr = f"{index_name}SK"

            key_condition = boto3.dynamodb.conditions.Key(pk_attr).eq(pk_value)
            if sk_value:
                key_condition &= boto3.dynamodb.conditions.Key(sk_attr).eq(sk_value)

            query_kwargs = {"IndexName": index_name, "KeyConditionExpression": key_condition}

            if limit:
                query_kwargs["Limit"] = limit

            response = self.table.query(**query_kwargs)
            items = response.get("Items", [])

            logger.debug(f"GSI query returned {len(items)} items from {index_name}")
            return [self._deserialize(item) for item in items]

        except ClientError as e:
            error_code = e.response["Error"]["Code"]
            logger.error(f"DynamoDB GSI query error: {error_code} - {e}")
            raise

    # ========================================================================
    # Utility Methods
    # ========================================================================

    @staticmethod
    def to_dynamodb_timestamp(dt: datetime) -> str:
        """Convert datetime to ISO 8601 string."""
        return dt.isoformat()

    @staticmethod
    def from_dynamodb_timestamp(timestamp_str: str) -> datetime:
        """Convert ISO 8601 string to datetime."""
        return datetime.fromisoformat(timestamp_str)

    @staticmethod
    def decimal_to_float(obj: Any) -> Any:
        """
        Recursively convert Decimal to float for JSON serialization.

        DynamoDB returns numbers as Decimal, but Pydantic expects float/int.
        """
        if isinstance(obj, Decimal):
            return float(obj) if obj % 1 else int(obj)
        elif isinstance(obj, dict):
            return {k: DynamoDBBaseRepository.decimal_to_float(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [DynamoDBBaseRepository.decimal_to_float(item) for item in obj]
        return obj
