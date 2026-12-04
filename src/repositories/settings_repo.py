"""
Settings Repository

Data access layer for CompanySettings and ProjectSettings entities in DynamoDB.

- CompanySettings repository (get by company_id, create with default_timezone)
- ProjectSettings repository
- Multi-tenancy: All operations scoped to company_id

Data Model:
CompanySettings:
- PK: COMP#{company_id}
- SK: SETTINGS
- EntityType: CompanySettings

ProjectSettings:
- PK: PROJ#{project_id}
- SK: SETTINGS
- GSI1PK: COMP#{company_id}
- GSI1SK: PROJ#{project_id}
- EntityType: ProjectSettings
"""

from datetime import UTC, datetime
from typing import Any

from boto3.dynamodb.conditions import Key

from src.models.company_settings import CompanySettings
from src.models.project_settings import ProjectSettings
from src.repositories.dynamodb_base import DynamoDBBaseRepository
from src.repositories.dynamodb_schema import EntityType
from src.utils.exceptions import ConflictError, NotFoundError, RepositoryError


class CompanySettingsRepository(DynamoDBBaseRepository[CompanySettings]):
    """Repository for managing CompanySettings entities in DynamoDB."""

    @property
    def entity_type(self) -> EntityType:
        """Entity type for CompanySettings."""
        return EntityType.COMPANY_SETTINGS

    def _serialize(self, model: CompanySettings) -> dict[str, Any]:
        """Convert CompanySettings model to DynamoDB item."""
        item = {
            "PK": f"COMP#{model.company_id}",
            "SK": "SETTINGS",
            "EntityType": "CompanySettings",
            "company_id": model.company_id,
            "default_channels": model.default_channels,
            "default_timezone": model.default_timezone,
            "created_at": model.created_at,
            "updated_at": model.updated_at,
        }

        # Optional Phase 4 fields
        if model.default_escalation_policy:
            item["default_escalation_policy"] = model.default_escalation_policy.model_dump(by_alias=False)
        if model.default_language:
            item["default_language"] = model.default_language

        # Log verbosity (Lassare ops setting)
        if model.log_verbosity:
            item["log_verbosity"] = model.log_verbosity

        return item

    def _deserialize(self, item: dict[str, Any]) -> CompanySettings:
        """Convert DynamoDB item to CompanySettings model."""
        return self._item_to_company_settings(item)

    def create(self, settings: CompanySettings) -> CompanySettings:
        """
        Create company settings.

        Args:
            settings: CompanySettings to persist

        Returns:
            Created CompanySettings

        Raises:
            ConflictError: If company settings already exist
            RepositoryError: If create fails
        """
        try:
            item = {
                "PK": f"COMP#{settings.company_id}",
                "SK": "SETTINGS",
                "EntityType": "CompanySettings",
                # Phase 3 MVP fields
                "company_id": settings.company_id,
                "default_channels": settings.default_channels,
                "default_timezone": settings.default_timezone,
                "created_at": settings.created_at,
                "updated_at": settings.updated_at,
            }

            # Phase 4 fields (optional)
            if settings.default_escalation_policy:
                # Serialize EscalationPolicy to dict
                item["default_escalation_policy"] = settings.default_escalation_policy.model_dump(by_alias=False)
            if settings.default_language:
                item["default_language"] = settings.default_language

            # Log verbosity (Lassare ops setting)
            if settings.log_verbosity:
                item["log_verbosity"] = settings.log_verbosity

            # Conditional write: fail if company settings already exist
            self.table.put_item(Item=item, ConditionExpression="attribute_not_exists(PK)")
            return settings

        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            raise ConflictError(f"Company settings for {settings.company_id} already exist") from None
        except Exception as e:
            raise RepositoryError(f"Failed to create company settings: {e}") from e

    def get(self, company_id: str) -> CompanySettings:
        """
        Get company settings by company ID.

        Args:
            company_id: Company ID

        Returns:
            CompanySettings object

        Raises:
            NotFoundError: If company settings not found
        """
        try:
            response = self.table.get_item(Key={"PK": f"COMP#{company_id}", "SK": "SETTINGS"})

            item = response.get("Item")
            if not item:
                raise NotFoundError(f"Company settings for {company_id} not found") from None

            return self._item_to_company_settings(item)

        except NotFoundError:
            raise
        except Exception as e:
            raise RepositoryError(f"Failed to get company settings for {company_id}: {e}") from e

    def update(self, company_id: str, updates: dict[str, Any]) -> CompanySettings:
        """
        Update company settings fields.

        Args:
            company_id: Company ID
            updates: Fields to update (default_channels, default_timezone, etc.)

        Returns:
            Updated CompanySettings

        Raises:
            NotFoundError: If company settings not found
        """
        try:
            # Build update expression
            update_expr_parts = []
            expr_attr_names = {}
            expr_attr_values = {}

            # Always update updated_at timestamp
            updates["updated_at"] = datetime.now(UTC).isoformat()

            # Serialize escalation_policy if present
            if "default_escalation_policy" in updates and updates["default_escalation_policy"]:
                from src.models.escalation_policy import EscalationPolicy

                if isinstance(updates["default_escalation_policy"], EscalationPolicy):
                    updates["default_escalation_policy"] = updates["default_escalation_policy"].model_dump(
                        by_alias=False
                    )

            for i, (key, value) in enumerate(updates.items()):
                placeholder_name = f"#attr{i}"
                placeholder_value = f":val{i}"
                update_expr_parts.append(f"{placeholder_name} = {placeholder_value}")
                expr_attr_names[placeholder_name] = key
                expr_attr_values[placeholder_value] = value

            update_expr = "SET " + ", ".join(update_expr_parts)

            response = self.table.update_item(
                Key={"PK": f"COMP#{company_id}", "SK": "SETTINGS"},
                UpdateExpression=update_expr,
                ExpressionAttributeNames=expr_attr_names,
                ExpressionAttributeValues=expr_attr_values,
                ConditionExpression="attribute_exists(PK)",
                ReturnValues="ALL_NEW",
            )

            return self._item_to_company_settings(response["Attributes"])

        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            raise NotFoundError(f"Company settings for {company_id} not found") from None
        except Exception as e:
            raise RepositoryError(f"Failed to update company settings for {company_id}: {e}") from e

    def delete(self, company_id: str) -> None:
        """
        Delete company settings.

        Args:
            company_id: Company ID

        Raises:
            NotFoundError: If company settings not found
        """
        try:
            self.table.delete_item(
                Key={"PK": f"COMP#{company_id}", "SK": "SETTINGS"}, ConditionExpression="attribute_exists(PK)"
            )

        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            raise NotFoundError(f"Company settings for {company_id} not found") from None
        except Exception as e:
            raise RepositoryError(f"Failed to delete company settings for {company_id}: {e}") from e

    def _item_to_company_settings(self, item: dict[str, Any]) -> CompanySettings:
        """Convert DynamoDB item to CompanySettings model."""
        from src.models.escalation_policy import EscalationPolicy

        # Deserialize escalation_policy if present
        escalation_policy = None
        if "default_escalation_policy" in item and item["default_escalation_policy"]:
            escalation_policy = EscalationPolicy(**item["default_escalation_policy"])

        return CompanySettings(
            company_id=item["company_id"],
            default_channels=item["default_channels"],
            default_timezone=item["default_timezone"],
            created_at=item["created_at"],
            updated_at=item["updated_at"],
            default_escalation_policy=escalation_policy,
            default_language=item.get("default_language"),
            # Log verbosity (Lassare ops setting)
            log_verbosity=item.get("log_verbosity"),
        )


class ProjectSettingsRepository(DynamoDBBaseRepository[ProjectSettings]):
    """
    Repository for managing ProjectSettings entities in DynamoDB.

    Phase 4 implementation - provides project-level config overrides.
    """

    @property
    def entity_type(self) -> EntityType:
        """Entity type for ProjectSettings."""
        return EntityType.PROJECT_SETTINGS

    def _serialize(self, model: ProjectSettings) -> dict[str, Any]:
        """Convert ProjectSettings model to DynamoDB item."""
        return model.to_dynamodb_item()

    def _deserialize(self, item: dict[str, Any]) -> ProjectSettings:
        """Convert DynamoDB item to ProjectSettings model."""
        return self._item_to_project_settings(item)

    def create(self, settings: ProjectSettings) -> ProjectSettings:
        """
        Create project settings.

        Args:
            settings: ProjectSettings to persist

        Returns:
            Created ProjectSettings

        Raises:
            ConflictError: If project settings already exist
        """
        try:
            # Use model's to_dynamodb_item() method
            item = settings.to_dynamodb_item()

            self.table.put_item(Item=item, ConditionExpression="attribute_not_exists(PK)")
            return settings

        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            raise ConflictError(f"Project settings for {settings.project_id} already exist") from None
        except Exception as e:
            raise RepositoryError(f"Failed to create project settings: {e}") from e

    def get(self, project_id: str, company_id: str) -> ProjectSettings | None:
        """
        Get project settings by project ID (multi-tenancy filtered).

        Args:
            project_id: Project ID
            company_id: Company ID for tenant isolation

        Returns:
            ProjectSettings object or None if not found
        """
        try:
            response = self.table.get_item(Key={"PK": f"PROJ#{project_id}", "SK": "SETTINGS"})

            item = response.get("Item")
            if not item:
                return None

            # Multi-tenancy: Verify company_id matches
            if item.get("company_id") != company_id:
                return None

            return self._item_to_project_settings(item)

        except Exception as e:
            raise RepositoryError(f"Failed to get project settings for {project_id}: {e}") from e

    def get_by_company(self, company_id: str) -> list[ProjectSettings]:
        """
        Get all project settings for a company.

        Args:
            company_id: Company ID

        Returns:
            List of ProjectSettings objects
        """
        try:
            response = self.table.query(IndexName="GSI1", KeyConditionExpression=Key("GSI1PK").eq(f"COMP#{company_id}"))

            projects = []
            for item in response.get("Items", []):
                if item.get("EntityType") == "ProjectSettings":
                    projects.append(self._item_to_project_settings(item))

            return projects

        except Exception as e:
            raise RepositoryError(f"Failed to get project settings for company {company_id}: {e}") from e

    def update(self, project_id: str, company_id: str, updates: dict[str, Any]) -> ProjectSettings:
        """
        Update project settings fields.

        Args:
            project_id: Project ID
            company_id: Company ID (for multi-tenancy)
            updates: Fields to update (notification_channels, escalation_policy, etc.)

        Returns:
            Updated ProjectSettings

        Raises:
            NotFoundError: If project settings not found
        """
        try:
            # Build update expression
            update_expr_parts = []
            expr_attr_names = {}
            expr_attr_values = {}

            # Always update updated_at timestamp
            updates["updated_at"] = datetime.now(UTC).isoformat()

            # Serialize escalation_policy if present
            if "escalation_policy" in updates and updates["escalation_policy"]:
                from src.models.escalation_policy import EscalationPolicy

                if isinstance(updates["escalation_policy"], EscalationPolicy):
                    updates["escalation_policy"] = updates["escalation_policy"].model_dump(by_alias=False)

            for i, (key, value) in enumerate(updates.items()):
                placeholder_name = f"#attr{i}"
                placeholder_value = f":val{i}"
                update_expr_parts.append(f"{placeholder_name} = {placeholder_value}")
                expr_attr_names[placeholder_name] = key
                expr_attr_values[placeholder_value] = value

            update_expr = "SET " + ", ".join(update_expr_parts)

            response = self.table.update_item(
                Key={"PK": f"PROJ#{project_id}", "SK": "SETTINGS"},
                UpdateExpression=update_expr,
                ExpressionAttributeNames=expr_attr_names,
                # Multi-tenancy: Verify company_id matches
                ConditionExpression="attribute_exists(PK) AND company_id = :company_id",
                ExpressionAttributeValues={**expr_attr_values, ":company_id": company_id},
                ReturnValues="ALL_NEW",
            )

            return self._item_to_project_settings(response["Attributes"])

        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            raise NotFoundError(f"Project settings for {project_id} not found or access denied") from None
        except Exception as e:
            raise RepositoryError(f"Failed to update project settings for {project_id}: {e}") from e

    def delete(self, project_id: str, company_id: str) -> None:
        """
        Delete project settings.

        Args:
            project_id: Project ID
            company_id: Company ID (for multi-tenancy)

        Raises:
            NotFoundError: If project settings not found
        """
        try:
            self.table.delete_item(
                Key={"PK": f"PROJ#{project_id}", "SK": "SETTINGS"},
                # Multi-tenancy: Verify company_id matches
                ConditionExpression="attribute_exists(PK) AND company_id = :company_id",
                ExpressionAttributeValues={":company_id": company_id},
            )

        except self.table.meta.client.exceptions.ConditionalCheckFailedException:
            raise NotFoundError(f"Project settings for {project_id} not found or access denied") from None
        except Exception as e:
            raise RepositoryError(f"Failed to delete project settings for {project_id}: {e}") from e

    def _item_to_project_settings(self, item: dict[str, Any]) -> ProjectSettings:
        """Convert DynamoDB item to ProjectSettings model."""
        return ProjectSettings.from_dynamodb_item(item)
