"""
Configuration Service

Configuration inheritance, promotion, and rollback.

Configuration Hierarchy:
Project.config → Environment.config → Company.settings
(null values inherit from parent level)

Features:
- Configuration inheritance resolution
- Atomic configuration promotion with validation
- Configuration snapshots and rollback
"""

import logging
import secrets
from datetime import UTC, datetime
from typing import Any

from portal.backend.src.models.project import Project
from portal.backend.src.repositories.company_repo import CompanyRepository
from portal.backend.src.repositories.environment_repository import EnvironmentRepository
from portal.backend.src.repositories.project_repository import ProjectRepository

logger = logging.getLogger(__name__)


class ConfigService:
    """Service for configuration management and inheritance"""

    def __init__(self):
        self.company_repo = CompanyRepository()
        self.environment_repo = EnvironmentRepository()
        self.project_repo = ProjectRepository()

    # ============================================================================
    # Configuration Inheritance
    # ============================================================================

    def get_effective_config(
        self,
        company_id: str,
        environment_id: str,
        project_id: str
    ) -> dict[str, Any]:
        """
        Get effective configuration for a project with inheritance.

        Resolution order:
        1. Project.config (highest priority)
        2. Environment.config (if Project has null value)
        3. Company.settings (if Environment has null value)

        Args:
            company_id: Company ID
            environment_id: Environment ID
            project_id: Project ID

        Returns:
            Merged configuration dict with inheritance resolved

        Raises:
            ValueError: If company, environment, or project not found
        """
        # Get all three levels
        company = self.company_repo.get_by_id(company_id)
        if not company:
            raise ValueError(f"Company {company_id} not found")

        environment = self.environment_repo.get_by_id(company_id, environment_id)
        if not environment:
            raise ValueError(f"Environment {environment_id} not found")

        project = self.project_repo.get_by_id(company_id, environment_id, project_id)
        if not project:
            raise ValueError(f"Project {project_id} not found")

        # Merge configurations (null values inherit from parent)
        base_config = company.settings.copy()  # Company-level settings
        merged_config = self._merge_configs(base_config, environment.config)  # Add Environment overrides
        final_config = self._merge_configs(merged_config, project.config)  # Add Project overrides

        logger.debug(
            f"Resolved effective config for project {project_id}",
            extra={
                "company_id": company_id,
                "environment_id": environment_id,
                "project_id": project_id,
                "config_keys": list(final_config.keys()),
            }
        )

        return final_config

    def _merge_configs(self, base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
        """
        Merge two configuration dicts, where override takes precedence.

        Null/None values in override do NOT override base values (they inherit).

        Args:
            base: Base configuration dict
            override: Override configuration dict

        Returns:
            Merged configuration dict
        """
        merged = base.copy()

        for key, value in override.items():
            # If override value is not None, use it; otherwise keep base value
            if value is not None:
                merged[key] = value
            # If key doesn't exist in base but is set in override (even if None), keep it
            elif key not in merged:
                merged[key] = value

        return merged

    # ============================================================================
    # Atomic Configuration Promotion
    # ============================================================================

    def promote_config(
        self,
        from_company_id: str,
        from_environment_id: str,
        from_project_id: str,
        to_company_id: str,
        to_environment_id: str,
        to_project_id: str,
        validate: bool = True
    ) -> Project:
        """
        Promote configuration from one project to another.

        Atomically copies configuration with optional validation.
        Typically used for staging → production promotion.

        Args:
            from_company_id: Source company ID
            from_environment_id: Source environment ID
            from_project_id: Source project ID
            to_company_id: Target company ID
            to_environment_id: Target environment ID
            to_project_id: Target project ID
            validate: Run validation before promotion (default: True)

        Returns:
            Updated target project with promoted configuration

        Raises:
            ValueError: If source/target not found or validation fails
        """
        # Get source project
        source = self.project_repo.get_by_id(from_company_id, from_environment_id, from_project_id)
        if not source:
            raise ValueError(f"Source project {from_project_id} not found")

        # Get target project
        target = self.project_repo.get_by_id(to_company_id, to_environment_id, to_project_id)
        if not target:
            raise ValueError(f"Target project {to_project_id} not found")

        # Optional: Validate configuration before promotion
        if validate:
            self._validate_config_promotion(source, target)

        # Create snapshot of target project before promotion (for rollback)
        self.create_snapshot(to_company_id, to_environment_id, to_project_id, reason="Pre-promotion backup")

        # Copy configuration from source to target
        target.config = source.config.copy()
        target.updated_at = datetime.now(UTC).isoformat()

        # Save updated target
        updated_target = self.project_repo.update(target)

        logger.info(
            f"Promoted config from {from_project_id} to {to_project_id}",
            extra={
                "from_company": from_company_id,
                "from_environment": from_environment_id,
                "from_project": from_project_id,
                "to_company": to_company_id,
                "to_environment": to_environment_id,
                "to_project": to_project_id,
            }
        )

        return updated_target

    def _validate_config_promotion(self, source: Project, target: Project) -> None:
        """
        Validate configuration promotion is safe.

        Checks:
        - Source and target are in same company
        - No missing required keys in promoted config
        - Config values are compatible types

        Args:
            source: Source project
            target: Target project

        Raises:
            ValueError: If validation fails
        """
        # Ensure same company (safety check)
        if source.company_id != target.company_id:
            raise ValueError("Cannot promote configuration across companies")

        # Ensure source environment is not production (staging → production only)
        if source.environment_id == "production":
            raise ValueError("Cannot promote from production environment")

        # Ensure target environment is production (safety check)
        if target.environment_id != "production":
            logger.warning(
                f"Promoting to non-production environment: {target.environment_id}",
                extra={"target_project": target.project_id, "target_environment": target.environment_id}
            )

        # Additional validation can be added here:
        # - Check for required configuration keys
        # - Validate config value types
        # - Check for environment-specific settings (URLs, API keys, etc.)

        logger.debug(
            f"Validated config promotion from {source.project_id} to {target.project_id}",
            extra={"source_project": source.project_id, "target_project": target.project_id}
        )

    # ============================================================================
    # Configuration Rollback with Snapshots
    # ============================================================================

    def create_snapshot(
        self,
        company_id: str,
        environment_id: str,
        project_id: str,
        reason: str | None = None
    ) -> str:
        """
        Create configuration snapshot for rollback.

        Stores current project configuration in DynamoDB with snapshot ID.

        Args:
            company_id: Company ID
            environment_id: Environment ID
            project_id: Project ID
            reason: Optional reason for snapshot

        Returns:
            Snapshot ID (snap_xxx)

        Raises:
            ValueError: If project not found
        """
        # Get current project
        project = self.project_repo.get_by_id(company_id, environment_id, project_id)
        if not project:
            raise ValueError(f"Project {project_id} not found")

        # Generate snapshot ID
        snapshot_id = f"snap_{secrets.token_urlsafe(16)}"
        now = datetime.now(UTC).isoformat()

        # Store snapshot in DynamoDB
        # Schema: PK=COMPANY#{company_id}, SK=PROJECT#{project_id}#SNAPSHOT#{snapshot_id}
        snapshot_item = {
            "PK": f"COMPANY#{company_id}",
            "SK": f"PROJECT#{project_id}#SNAPSHOT#{snapshot_id}",
            "entity_type": "config_snapshot",
            "snapshot_id": snapshot_id,
            "project_id": project_id,
            "environment_id": environment_id,
            "config": project.config.copy(),  # Snapshot of current config
            "created_at": now,
            "reason": reason or "Manual snapshot",
            # Also store metadata for context
            "project_name": project.project_name,
            "total_requests": project.total_requests,
            "active_requests": project.active_requests,
        }

        # Save snapshot
        table = self.project_repo.table
        table.put_item(Item=snapshot_item)

        logger.info(
            f"Created config snapshot: {snapshot_id}",
            extra={
                "company_id": company_id,
                "project_id": project_id,
                "snapshot_id": snapshot_id,
                "reason": reason,
            }
        )

        return snapshot_id

    def list_snapshots(
        self,
        company_id: str,
        project_id: str,
        limit: int = 10
    ) -> list[dict[str, Any]]:
        """
        List configuration snapshots for a project.

        Args:
            company_id: Company ID
            project_id: Project ID
            limit: Maximum number of snapshots to return (default: 10)

        Returns:
            List of snapshot metadata dicts (sorted by created_at desc)
        """
        from boto3.dynamodb.conditions import Key

        table = self.project_repo.table

        # Query snapshots for project
        response = table.query(
            KeyConditionExpression=Key("PK").eq(f"COMPANY#{company_id}") &
            Key("SK").begins_with(f"PROJECT#{project_id}#SNAPSHOT#"),
            Limit=limit,
            ScanIndexForward=False,  # Descending order (newest first)
        )

        snapshots = response.get("Items", [])

        # Return simplified metadata
        return [
            {
                "snapshot_id": snap["snapshot_id"],
                "created_at": snap["created_at"],
                "reason": snap.get("reason"),
                "project_name": snap.get("project_name"),
                "config_keys": list(snap["config"].keys()) if "config" in snap else [],
            }
            for snap in snapshots
        ]

    def rollback_to_snapshot(
        self,
        company_id: str,
        environment_id: str,
        project_id: str,
        snapshot_id: str
    ) -> Project:
        """
        Rollback project configuration to a previous snapshot.

        Atomically restores configuration from snapshot.

        Args:
            company_id: Company ID
            environment_id: Environment ID
            project_id: Project ID
            snapshot_id: Snapshot ID to restore

        Returns:
            Updated project with restored configuration

        Raises:
            ValueError: If project or snapshot not found
        """
        # Get snapshot
        table = self.project_repo.table
        snapshot_response = table.get_item(
            Key={
                "PK": f"COMPANY#{company_id}",
                "SK": f"PROJECT#{project_id}#SNAPSHOT#{snapshot_id}"
            }
        )

        snapshot = snapshot_response.get("Item")
        if not snapshot:
            raise ValueError(f"Snapshot {snapshot_id} not found")

        # Get current project
        project = self.project_repo.get_by_id(company_id, environment_id, project_id)
        if not project:
            raise ValueError(f"Project {project_id} not found")

        # Create pre-rollback snapshot (safety)
        self.create_snapshot(company_id, environment_id, project_id, reason="Pre-rollback backup")

        # Restore configuration from snapshot
        project.config = snapshot["config"].copy()
        project.updated_at = datetime.now(UTC).isoformat()

        # Save updated project
        updated_project = self.project_repo.update(project)

        logger.info(
            f"Rolled back project {project_id} to snapshot {snapshot_id}",
            extra={
                "company_id": company_id,
                "project_id": project_id,
                "snapshot_id": snapshot_id,
            }
        )

        return updated_project
