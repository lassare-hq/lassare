"""
Environment Repository

CRUD operations for Environments in DynamoDB.

Table Design (per data-model.md Entity #3):
- PK: COMPANY#{company_id}
- SK: ENV#{environment_id}

Configuration Inheritance:
- Environment config overrides Company config (null values inherit)
- Projects inherit from Environment config
"""

import logging
from datetime import UTC, datetime

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.environment import Environment

logger = logging.getLogger(__name__)

settings = get_portal_settings()


class EnvironmentRepository:
    """Repository for Environment CRUD operations"""

    def __init__(self):
        dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = dynamodb.Table(settings.dynamodb_table_name)
        self.table_name = settings.dynamodb_table_name

    def create(self, environment: Environment) -> Environment:
        """
        Create new Environment record.

        Args:
            environment: Environment model instance

        Returns:
            Created environment

        Raises:
            ValueError: If environment already exists
            RuntimeError: If DynamoDB operation fails
        """
        try:
            # Convert to DynamoDB item (per data-model.md)
            item = {
                "PK": f"COMPANY#{environment.company_id}",
                "SK": f"ENV#{environment.environment_id}",
                "entity_type": "environment",
                "environment_id": environment.environment_id,
                "company_id": environment.company_id,
                "environment_name": environment.environment_name,
                "created_at": environment.created_at,
                "updated_at": environment.updated_at,
                "config": environment.config,  # Environment-specific config
            }

            # Put item with condition (prevent overwrites)
            self.table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(PK) AND attribute_not_exists(SK)"
            )

            logger.info(
                f"Created environment: {environment.environment_id}",
                extra={"company_id": environment.company_id, "environment_id": environment.environment_id}
            )

            return environment

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Environment already exists: {environment.environment_id}")
                raise ValueError(f"Environment {environment.environment_id} already exists for company {environment.company_id}")
            else:
                logger.error(f"Failed to create environment: {e}", exc_info=True)
                raise RuntimeError(f"Failed to create environment: {e}")

    def get_by_id(self, company_id: str, environment_id: str) -> Environment | None:
        """
        Get Environment by ID.

        Args:
            company_id: Company ID (partition key)
            environment_id: Environment ID ("staging" | "production")

        Returns:
            Environment if found, None otherwise
        """
        try:
            response = self.table.get_item(
                Key={
                    "PK": f"COMPANY#{company_id}",
                    "SK": f"ENV#{environment_id}"
                }
            )

            item = response.get("Item")
            if not item:
                return None

            return self._item_to_model(item)

        except ClientError as e:
            logger.error(f"Failed to get environment {environment_id}: {e}", exc_info=True)
            raise RuntimeError(f"Failed to get environment: {e}")

    def list_by_company(self, company_id: str) -> list[Environment]:
        """
        List all environments for a company.

        Args:
            company_id: Company ID

        Returns:
            List of environments (typically "staging" and "production")
        """
        try:
            # Query by company_id (PK) and SK begins_with "ENV#"
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(f"COMPANY#{company_id}") & Key("SK").begins_with("ENV#")
            )

            items = response.get("Items", [])
            return [self._item_to_model(item) for item in items]

        except ClientError as e:
            logger.error(f"Failed to list environments for company {company_id}: {e}", exc_info=True)
            raise RuntimeError(f"Failed to list environments: {e}")

    def update(self, environment: Environment) -> Environment:
        """
        Update Environment record.

        Args:
            environment: Environment model with updated values

        Returns:
            Updated environment

        Raises:
            ValueError: If environment not found
            RuntimeError: If DynamoDB operation fails
        """
        try:
            # Build update expression
            update_expr = "SET environment_name = :name, updated_at = :timestamp, config = :config"
            expr_values = {
                ":name": environment.environment_name,
                ":timestamp": datetime.now(UTC).isoformat(),
                ":config": environment.config,
            }

            response = self.table.update_item(
                Key={
                    "PK": f"COMPANY#{environment.company_id}",
                    "SK": f"ENV#{environment.environment_id}"
                },
                UpdateExpression=update_expr,
                ExpressionAttributeValues=expr_values,
                ConditionExpression="attribute_exists(PK)",
                ReturnValues="ALL_NEW",
            )

            logger.info(
                f"Updated environment: {environment.environment_id}",
                extra={"company_id": environment.company_id, "environment_id": environment.environment_id}
            )

            return self._item_to_model(response["Attributes"])

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Environment not found: {environment.environment_id}")
                raise ValueError(f"Environment {environment.environment_id} not found")
            else:
                logger.error(f"Failed to update environment {environment.environment_id}: {e}", exc_info=True)
                raise RuntimeError(f"Failed to update environment: {e}")

    def delete(self, company_id: str, environment_id: str) -> None:
        """
        Delete an Environment (hard delete).

        Note: Should validate no projects exist before deletion.

        Args:
            company_id: Company ID
            environment_id: Environment ID

        Raises:
            ValueError: If environment not found
            RuntimeError: If DynamoDB operation fails
        """
        try:
            self.table.delete_item(
                Key={
                    "PK": f"COMPANY#{company_id}",
                    "SK": f"ENV#{environment_id}"
                },
                ConditionExpression="attribute_exists(PK)",
            )

            logger.info(
                f"Deleted environment: {environment_id}",
                extra={"company_id": company_id, "environment_id": environment_id}
            )

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Environment not found: {environment_id}")
                raise ValueError(f"Environment {environment_id} not found")
            else:
                logger.error(f"Failed to delete environment {environment_id}: {e}", exc_info=True)
                raise RuntimeError(f"Failed to delete environment: {e}")

    def _item_to_model(self, item: dict) -> Environment:
        """
        Convert DynamoDB item to Environment model.

        Args:
            item: DynamoDB item dict

        Returns:
            Environment instance
        """
        return Environment(
            environment_id=item["environment_id"],
            company_id=item["company_id"],
            environment_name=item["environment_name"],
            created_at=item["created_at"],
            updated_at=item["updated_at"],
            config=item.get("config", {}),  # Default to empty dict
        )
