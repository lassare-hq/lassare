"""
Project Repository

CRUD operations for Projects in DynamoDB.

Table Design (per data-model.md Entity #4):
- PK: COMPANY#{company_id}
- SK: ENV#{environment_id}#PROJECT#{project_id}

Configuration Inheritance:
- Project.config → Environment.config → Company.config
- Null values in Project config inherit from parent levels

Uniqueness Constraint:
- project_name must be unique per company+environment combination
"""

import logging
from datetime import UTC, datetime

import boto3
from boto3.dynamodb.conditions import Attr, Key
from botocore.exceptions import ClientError
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.project import Project

logger = logging.getLogger(__name__)

settings = get_portal_settings()


class ProjectRepository:
    """Repository for Project CRUD operations"""

    def __init__(self):
        self.dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = self.dynamodb.Table(settings.dynamodb_table_name)
        self.table_name = settings.dynamodb_table_name

    def create(self, project: Project) -> Project:
        """
        Create new Project record.

        Validates project_name uniqueness per company+environment.

        Args:
            project: Project model instance

        Returns:
            Created project

        Raises:
            ValueError: If project already exists or name is duplicate
            RuntimeError: If DynamoDB operation fails
        """
        try:
            # Check for duplicate project_name in same company+environment
            if self._name_exists(project.company_id, project.environment_id, project.project_name):
                raise ValueError(
                    f"Project name '{project.project_name}' already exists in {project.environment_id} environment"
                )

            # Convert to DynamoDB item (per data-model.md)
            item = {
                "PK": f"COMPANY#{project.company_id}",
                "SK": f"ENV#{project.environment_id}#PROJECT#{project.project_id}",
                "entity_type": "project",
                "project_id": project.project_id,
                "company_id": project.company_id,
                "environment_id": project.environment_id,
                "project_name": project.project_name,
                "created_at": project.created_at,
                "updated_at": project.updated_at,
                "config": project.config,  # Project-specific config
                "total_requests": project.total_requests,
                "active_requests": project.active_requests,
            }

            # Add optional fields
            if project.description:
                item["description"] = project.description
            if project.created_by:
                item["created_by"] = project.created_by
            if project.linked_project_id:
                item["linked_project_id"] = project.linked_project_id

            # Put item with condition (prevent overwrites)
            self.table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(PK) AND attribute_not_exists(SK)"
            )

            logger.info(
                f"Created project: {project.project_id}",
                extra={
                    "company_id": project.company_id,
                    "environment_id": project.environment_id,
                    "project_id": project.project_id,
                    "project_name": project.project_name,
                }
            )

            return project

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Project already exists: {project.project_id}")
                raise ValueError(f"Project {project.project_id} already exists")
            else:
                logger.error(f"Failed to create project: {e}", exc_info=True)
                raise RuntimeError(f"Failed to create project: {e}")

    def get_by_id(self, company_id: str, environment_id: str, project_id: str) -> Project | None:
        """
        Get Project by ID.

        Args:
            company_id: Company ID (partition key)
            environment_id: Environment ID ("staging" | "production")
            project_id: Project ID

        Returns:
            Project if found, None otherwise
        """
        try:
            response = self.table.get_item(
                Key={
                    "PK": f"COMPANY#{company_id}",
                    "SK": f"ENV#{environment_id}#PROJECT#{project_id}"
                }
            )

            item = response.get("Item")
            if not item:
                return None

            return self._item_to_model(item)

        except ClientError as e:
            logger.error(f"Failed to get project {project_id}: {e}", exc_info=True)
            raise RuntimeError(f"Failed to get project: {e}")

    def list_by_environment(self, company_id: str, environment_id: str) -> list[Project]:
        """
        List all projects for a company's environment.

        Args:
            company_id: Company ID
            environment_id: Environment ID ("staging" | "production")

        Returns:
            List of projects in the environment
        """
        try:
            # Query by company_id (PK) and SK begins_with "ENV#{environment_id}#PROJECT#"
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(f"COMPANY#{company_id}") &
                Key("SK").begins_with(f"ENV#{environment_id}#PROJECT#")
            )

            items = response.get("Items", [])
            return [self._item_to_model(item) for item in items]

        except ClientError as e:
            logger.error(
                f"Failed to list projects for company {company_id}, environment {environment_id}: {e}",
                exc_info=True
            )
            raise RuntimeError(f"Failed to list projects: {e}")

    def find_by_project_id(self, company_id: str, project_id: str) -> Project | None:
        """
        Find a project by project_id within a company (checks both environments).

        Uses direct get_item calls (O(1)) instead of partition scan.

        Args:
            company_id: Company ID (partition key)
            project_id: Project ID to find

        Returns:
            Project if found, None otherwise
        """
        try:
            # Try both environments with direct get_item (1-2 point reads)
            for env in ("staging", "production"):
                response = self.table.get_item(
                    Key={
                        "PK": f"COMPANY#{company_id}",
                        "SK": f"ENV#{env}#PROJECT#{project_id}",
                    }
                )
                item = response.get("Item")
                if item:
                    return self._item_to_model(item)

            return None

        except ClientError as e:
            logger.error(f"Failed to find project {project_id}: {e}", exc_info=True)
            raise RuntimeError(f"Failed to find project: {e}")

    def list_by_company(self, company_id: str) -> list[Project]:
        """
        List all projects for a company (across all environments).

        Uses 2 efficient SK prefix queries instead of partition scan.

        Args:
            company_id: Company ID

        Returns:
            List of all projects
        """
        try:
            projects = []
            # Query each environment with SK prefix (2 efficient queries)
            for env in ("staging", "production"):
                response = self.table.query(
                    KeyConditionExpression=Key("PK").eq(f"COMPANY#{company_id}")
                    & Key("SK").begins_with(f"ENV#{env}#PROJECT#")
                )
                for item in response.get("Items", []):
                    projects.append(self._item_to_model(item))

            return projects

        except ClientError as e:
            logger.error(f"Failed to list projects for company {company_id}: {e}", exc_info=True)
            raise RuntimeError(f"Failed to list projects: {e}")

    def update(self, project: Project) -> Project:
        """
        Update Project record.

        Validates project_name uniqueness if name changed.

        Args:
            project: Project model with updated values

        Returns:
            Updated project

        Raises:
            ValueError: If project not found or name is duplicate
            RuntimeError: If DynamoDB operation fails
        """
        try:
            # Get current project to check if name changed
            current = self.get_by_id(project.company_id, project.environment_id, project.project_id)
            if not current:
                raise ValueError(f"Project {project.project_id} not found")

            # If name changed, validate uniqueness
            if project.project_name != current.project_name:
                if self._name_exists(
                    project.company_id,
                    project.environment_id,
                    project.project_name,
                    exclude_project_id=project.project_id
                ):
                    raise ValueError(
                        f"Project name '{project.project_name}' already exists in {project.environment_id} environment"
                    )

            # Build update expression
            update_expr = """
                SET project_name = :name,
                    updated_at = :timestamp,
                    config = :config,
                    total_requests = :total_requests,
                    active_requests = :active_requests
            """
            expr_values = {
                ":name": project.project_name,
                ":timestamp": datetime.now(UTC).isoformat(),
                ":config": project.config,
                ":total_requests": project.total_requests,
                ":active_requests": project.active_requests,
            }

            # Handle optional description
            if project.description is not None:
                update_expr += ", description = :description"
                expr_values[":description"] = project.description

            # Handle linked_project_id (for promotion tracking)
            if project.linked_project_id is not None:
                update_expr += ", linked_project_id = :linked_project_id"
                expr_values[":linked_project_id"] = project.linked_project_id

            response = self.table.update_item(
                Key={
                    "PK": f"COMPANY#{project.company_id}",
                    "SK": f"ENV#{project.environment_id}#PROJECT#{project.project_id}"
                },
                UpdateExpression=update_expr,
                ExpressionAttributeValues=expr_values,
                ConditionExpression="attribute_exists(PK)",
                ReturnValues="ALL_NEW",
            )

            logger.info(
                f"Updated project: {project.project_id}",
                extra={
                    "company_id": project.company_id,
                    "environment_id": project.environment_id,
                    "project_id": project.project_id,
                }
            )

            return self._item_to_model(response["Attributes"])

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Project not found: {project.project_id}")
                raise ValueError(f"Project {project.project_id} not found")
            else:
                logger.error(f"Failed to update project {project.project_id}: {e}", exc_info=True)
                raise RuntimeError(f"Failed to update project: {e}")

    def delete(self, company_id: str, environment_id: str, project_id: str) -> None:
        """
        Delete a Project (hard delete).

        Note: Should validate no active requests exist before deletion.

        Args:
            company_id: Company ID
            environment_id: Environment ID
            project_id: Project ID

        Raises:
            ValueError: If project not found
            RuntimeError: If DynamoDB operation fails
        """
        try:
            self.table.delete_item(
                Key={
                    "PK": f"COMPANY#{company_id}",
                    "SK": f"ENV#{environment_id}#PROJECT#{project_id}"
                },
                ConditionExpression="attribute_exists(PK)",
            )

            logger.info(
                f"Deleted project: {project_id}",
                extra={
                    "company_id": company_id,
                    "environment_id": environment_id,
                    "project_id": project_id
                }
            )

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Project not found: {project_id}")
                raise ValueError(f"Project {project_id} not found")
            else:
                logger.error(f"Failed to delete project {project_id}: {e}", exc_info=True)
                raise RuntimeError(f"Failed to delete project: {e}")

    def _name_exists(
        self,
        company_id: str,
        environment_id: str,
        project_name: str,
        exclude_project_id: str | None = None
    ) -> bool:
        """
        Check if project_name already exists in company+environment.

        Args:
            company_id: Company ID
            environment_id: Environment ID
            project_name: Project name to check
            exclude_project_id: Project ID to exclude from check (for updates)

        Returns:
            True if name exists, False otherwise
        """
        try:
            # Query all projects in this environment
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(f"COMPANY#{company_id}") &
                Key("SK").begins_with(f"ENV#{environment_id}#PROJECT#"),
                FilterExpression=Attr("project_name").eq(project_name)
            )

            items = response.get("Items", [])

            # If excluding a project_id, filter it out
            if exclude_project_id:
                items = [item for item in items if item["project_id"] != exclude_project_id]

            return len(items) > 0

        except ClientError as e:
            logger.error(f"Failed to check project name existence: {e}", exc_info=True)
            # Return False to allow operation to proceed (will fail with unique constraint if needed)
            return False

    def get_project_names_by_ids(self, company_id: str, project_ids: list[str]) -> dict[str, dict]:
        """
        Get project names and environment IDs for a list of project IDs.

        Uses BatchGetItem with direct key lookups for efficiency.

        Args:
            company_id: Company ID
            project_ids: List of project IDs to look up

        Returns:
            Dict mapping project_id to {"project_name": str, "environment_id": str}
        """
        if not project_ids:
            return {}

        try:
            # Build keys for batch_get - try both environments for each project_id
            unique_ids = list(set(project_ids))
            keys = []
            for project_id in unique_ids:
                for env in ("staging", "production"):
                    keys.append({
                        "PK": f"COMPANY#{company_id}",
                        "SK": f"ENV#{env}#PROJECT#{project_id}",
                    })

            # BatchGetItem supports up to 100 keys per request
            project_info: dict[str, dict] = {}
            for i in range(0, len(keys), 100):
                batch_keys = keys[i : i + 100]
                response = self.dynamodb.batch_get_item(
                    RequestItems={self.table_name: {"Keys": batch_keys}}
                )

                for item in response.get("Responses", {}).get(self.table_name, []):
                    pid = item.get("project_id")
                    if pid and pid not in project_info:
                        project_info[pid] = {
                            "project_name": item.get("project_name", pid),
                            "environment_id": item.get("environment_id", "unknown"),
                        }

            logger.debug(
                f"Looked up {len(project_info)} project names out of {len(unique_ids)} requested",
                extra={"company_id": company_id, "requested": len(unique_ids), "found": len(project_info)},
            )

            return project_info

        except ClientError as e:
            logger.error(f"Failed to get project names: {e}", exc_info=True)
            return {}

    def _item_to_model(self, item: dict) -> Project:
        """
        Convert DynamoDB item to Project model.

        Args:
            item: DynamoDB item dict

        Returns:
            Project instance
        """
        return Project(
            project_id=item["project_id"],
            company_id=item["company_id"],
            environment_id=item["environment_id"],
            project_name=item["project_name"],
            description=item.get("description"),  # Optional
            created_at=item["created_at"],
            updated_at=item["updated_at"],
            created_by=item.get("created_by"),  # Optional - added for audit display
            config=item.get("config", {}),  # Default to empty dict
            linked_project_id=item.get("linked_project_id"),  # Promotion tracking
            total_requests=item.get("total_requests", 0),
            active_requests=item.get("active_requests", 0),
        )
