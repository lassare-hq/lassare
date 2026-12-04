"""
Project Channel Configuration Repository for Portal

Repository for writing ProjectChannelConfig to Gateway's table.

IMPORTANT: This repository writes to Gateway's table (lassare-main-{env}), NOT Portal's table.
This enables Portal to configure notification channels that Gateway uses for delivery.

DynamoDB Schema (in Gateway's table):
- PK: PROJECT#{project_id}
- SK: CHANNEL_CONFIG
- GSI1PK: COMPANY#{company_id}
- GSI1SK: CHANNEL_CONFIG#{project_id}

Unified Notification Channel Architecture
"""

import logging
from datetime import UTC, datetime

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.project_channel_config import ProjectChannelConfig

logger = logging.getLogger(__name__)


class ProjectChannelConfigRepository:
    """
    Repository for managing ProjectChannelConfig entities in Gateway's DynamoDB table.

    This repository WRITES to Gateway's table (lassare-main-{env}), not Portal's table.
    Portal is the configuration UI, Gateway is the execution engine.

    Key Features:
    - Create/Read/Update/Delete project channel configurations
    - Multi-tenancy enforcement (all queries filtered by company_id)
    - GSI1 queries for listing all configs in a company

    Usage:
        repo = ProjectChannelConfigRepository()

        # Create new config
        config = ProjectChannelConfig.create_default(project_id, company_id)
        repo.create(config)

        # Get config for a project
        config = repo.get_by_project_id(project_id, company_id)

        # Update config
        repo.update(config)

        # List all configs for a company
        configs = repo.get_by_company(company_id)
    """

    def __init__(self, table_name: str | None = None, region_name: str = "us-east-1") -> None:
        """
        Initialize repository with DynamoDB table connection.

        Args:
            table_name: Gateway's DynamoDB table name (defaults to settings.gateway_table_name)
            region_name: AWS region (default: us-east-1)
        """
        settings = get_portal_settings()
        self.table_name = table_name or settings.gateway_table_name
        self.dynamodb = boto3.resource("dynamodb", region_name=region_name)
        self.table = self.dynamodb.Table(self.table_name)
        logger.info(f"Initialized ProjectChannelConfigRepository with Gateway table: {self.table_name}")

    def create(self, config: ProjectChannelConfig) -> ProjectChannelConfig:
        """
        Create a new project channel configuration.

        Args:
            config: ProjectChannelConfig to persist

        Returns:
            Created ProjectChannelConfig

        Raises:
            ConflictError: If config already exists for this project
            Exception: If create operation fails
        """
        try:
            item = config.to_dynamodb_item()

            # Conditional write: fail if config already exists
            self.table.put_item(Item=item, ConditionExpression="attribute_not_exists(PK)")

            logger.info(
                f"Created ProjectChannelConfig for project {config.project_id} "
                f"(company: {config.company_id}) in Gateway table"
            )
            return config

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Channel config already exists for project {config.project_id}")
                raise ValueError(f"Channel configuration for project {config.project_id} already exists") from e
            logger.error(f"Failed to create channel config: {e}")
            raise

    def get_by_project_id(self, project_id: str, company_id: str) -> ProjectChannelConfig | None:
        """
        Get channel configuration for a project.

        Args:
            project_id: Project ID
            company_id: Company ID for multi-tenancy validation

        Returns:
            ProjectChannelConfig or None if not found

        Raises:
            Exception: If get operation fails
        """
        try:
            response = self.table.get_item(
                Key={
                    "PK": f"PROJECT#{project_id}",
                    "SK": "CHANNEL_CONFIG",
                }
            )

            item = response.get("Item")
            if not item:
                logger.debug(f"No channel config found for project {project_id}")
                return None

            # Multi-tenancy: verify company_id matches
            if item.get("company_id") != company_id:
                logger.warning(
                    f"Cross-tenant access attempt: project {project_id} belongs to "
                    f"{item.get('company_id')}, not {company_id}"
                )
                return None

            return ProjectChannelConfig.from_dynamodb_item(item)

        except ClientError as e:
            logger.error(f"Failed to get channel config for project {project_id}: {e}")
            raise

    def get_by_company(self, company_id: str) -> list[ProjectChannelConfig]:
        """
        Get all channel configurations for a company.

        Uses GSI1 to query by company_id efficiently.

        Args:
            company_id: Company ID

        Returns:
            List of ProjectChannelConfig objects for the company
        """
        try:
            response = self.table.query(
                IndexName="GSI1",
                KeyConditionExpression=(
                    Key("GSI1PK").eq(f"COMPANY#{company_id}")
                    & Key("GSI1SK").begins_with("CHANNEL_CONFIG#")
                ),
            )

            configs = []
            for item in response.get("Items", []):
                if item.get("EntityType") == "PROJECT_CHANNEL_CONFIG":
                    configs.append(ProjectChannelConfig.from_dynamodb_item(item))

            logger.info(f"Found {len(configs)} channel configs for company {company_id}")
            return configs

        except ClientError as e:
            logger.error(f"Failed to get channel configs for company {company_id}: {e}")
            raise

    def update(self, config: ProjectChannelConfig) -> ProjectChannelConfig:
        """
        Update an existing project channel configuration.

        This replaces the entire configuration. Use this for full updates
        when the Portal saves project settings.

        Args:
            config: Updated ProjectChannelConfig

        Returns:
            Updated ProjectChannelConfig

        Raises:
            ValueError: If config doesn't exist
            Exception: If update operation fails
        """
        try:
            # Update the updated_at timestamp
            now = datetime.now(UTC).isoformat()
            updated_config = ProjectChannelConfig(
                projectId=config.project_id,
                companyId=config.company_id,
                approvers=config.approvers,
                channels=config.channels,
                escalation=config.escalation,
                urgencyDefault=config.urgency_default,
                createdAt=config.created_at,
                updatedAt=now,
                createdBy=config.created_by,
                updatedBy=config.updated_by,
            )

            item = updated_config.to_dynamodb_item()

            # Conditional write: verify item exists and company matches
            self.table.put_item(
                Item=item,
                ConditionExpression="attribute_exists(PK) AND company_id = :company_id",
                ExpressionAttributeValues={":company_id": config.company_id},
            )

            logger.info(f"Updated ProjectChannelConfig for project {config.project_id}")
            return updated_config

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Channel config not found for project {config.project_id}")
                raise ValueError(
                    f"Channel configuration for project {config.project_id} not found or access denied"
                ) from e
            logger.error(f"Failed to update channel config: {e}")
            raise

    def upsert(self, config: ProjectChannelConfig) -> ProjectChannelConfig:
        """
        Create or update a project channel configuration.

        Unlike create() and update(), this method does not check for existence.
        Useful for initializing configs when creating projects.

        Args:
            config: ProjectChannelConfig to persist

        Returns:
            The created/updated ProjectChannelConfig
        """
        try:
            now = datetime.now(UTC).isoformat()

            # Update timestamps
            config_dict = config.model_dump(by_alias=True)
            config_dict["updatedAt"] = now
            if not config_dict.get("createdAt"):
                config_dict["createdAt"] = now

            updated_config = ProjectChannelConfig(**config_dict)
            item = updated_config.to_dynamodb_item()

            # Unconditional write - create or replace
            self.table.put_item(Item=item)

            logger.info(f"Upserted ProjectChannelConfig for project {config.project_id}")
            return updated_config

        except ClientError as e:
            logger.error(f"Failed to upsert channel config: {e}")
            raise

    def delete(self, project_id: str, company_id: str) -> bool:
        """
        Delete a project channel configuration.

        Args:
            project_id: Project ID
            company_id: Company ID for multi-tenancy validation

        Returns:
            True if deleted successfully

        Raises:
            ValueError: If config doesn't exist or access denied
            Exception: If delete operation fails
        """
        try:
            self.table.delete_item(
                Key={
                    "PK": f"PROJECT#{project_id}",
                    "SK": "CHANNEL_CONFIG",
                },
                ConditionExpression="attribute_exists(PK) AND company_id = :company_id",
                ExpressionAttributeValues={":company_id": company_id},
            )

            logger.info(f"Deleted ProjectChannelConfig for project {project_id}")
            return True

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Channel config not found for project {project_id}")
                raise ValueError(
                    f"Channel configuration for project {project_id} not found or access denied"
                ) from e
            logger.error(f"Failed to delete channel config for {project_id}: {e}")
            raise

    def exists(self, project_id: str, company_id: str) -> bool:
        """
        Check if a channel configuration exists for a project.

        Args:
            project_id: Project ID
            company_id: Company ID for multi-tenancy validation

        Returns:
            True if config exists and belongs to the company
        """
        return self.get_by_project_id(project_id, company_id) is not None
