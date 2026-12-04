"""
Policy Repository

CRUD operations for Approval Policies in DynamoDB.

Table Design:
- PK: PROJECT#{project_id}
- SK: POLICY#{policy_id}

Key Features:
- Project-scoped policy management
- Soft delete support (status: removed)
- Policy listing with status filtering

"""

import logging
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.constants import (
    ENTITY_TYPE_POLICY,
    POLICY_SK_PREFIX,
    make_policy_sk,
    make_project_pk,
)
from portal.backend.src.models.policy import (
    EscalationConfig,
    Policy,
    PolicyStatus,
    UrgencyLevel,
)

logger = logging.getLogger(__name__)

settings = get_portal_settings()


class PolicyRepository:
    """Repository for Policy CRUD operations in DynamoDB."""

    def __init__(self) -> None:
        """Initialize repository with DynamoDB table connection."""
        dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = dynamodb.Table(settings.dynamodb_table_name)
        self.table_name = settings.dynamodb_table_name

    def create(self, policy: Policy) -> Policy:
        """
        Create a new policy.

        Args:
            policy: Policy model instance

        Returns:
            Created policy

        Raises:
            ValueError: If policy with same ID already exists in project
            RuntimeError: If DynamoDB operation fails
        """
        try:
            item = self._model_to_item(policy)

            # Prevent duplicates within project
            self.table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(PK) AND attribute_not_exists(SK)",
            )

            logger.info(
                f"Created policy {policy.policy_id}",
                extra={
                    "project_id": policy.project_id,
                    "policy_id": policy.policy_id,
                    "company_id": policy.company_id,
                },
            )

            return policy

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Policy already exists: {policy.policy_id}")
                raise ValueError(f"Policy already exists: {policy.policy_id}")
            logger.error(f"Failed to create policy: {e}", exc_info=True)
            raise RuntimeError(f"Failed to create policy: {e}")

    def get_by_id(self, project_id: str, policy_id: str) -> Policy | None:
        """
        Get policy by ID.

        Args:
            project_id: Project ID
            policy_id: Policy ID

        Returns:
            Policy if found, None otherwise
        """
        try:
            response = self.table.get_item(
                Key={
                    "PK": make_project_pk(project_id),
                    "SK": make_policy_sk(policy_id),
                }
            )

            item = response.get("Item")
            if not item:
                return None

            return self._item_to_model(item)

        except ClientError as e:
            logger.error(f"Failed to get policy: {e}", exc_info=True)
            raise RuntimeError(f"Failed to get policy: {e}")

    def list_by_project(
        self, project_id: str, include_removed: bool = False
    ) -> list[Policy]:
        """
        List all policies for a project.

        Args:
            project_id: Project ID
            include_removed: If True, include soft-deleted policies

        Returns:
            List of policies
        """
        try:
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(make_project_pk(project_id))
                & Key("SK").begins_with(POLICY_SK_PREFIX)
            )

            policies = []
            for item in response.get("Items", []):
                policy = self._item_to_model(item)
                if include_removed or policy.status == PolicyStatus.ACTIVE:
                    policies.append(policy)

            return policies

        except ClientError as e:
            logger.error(f"Failed to list policies: {e}", exc_info=True)
            raise RuntimeError(f"Failed to list policies: {e}")

    def update(self, policy: Policy) -> Policy:
        """
        Update an existing policy.

        Args:
            policy: Policy model with updated values

        Returns:
            Updated policy

        Raises:
            ValueError: If policy not found
            RuntimeError: If DynamoDB operation fails
        """
        try:
            item = self._model_to_item(policy)

            # Ensure policy exists
            self.table.put_item(
                Item=item,
                ConditionExpression="attribute_exists(PK) AND attribute_exists(SK)",
            )

            logger.info(
                f"Updated policy {policy.policy_id}",
                extra={
                    "project_id": policy.project_id,
                    "policy_id": policy.policy_id,
                },
            )

            return policy

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Policy not found: {policy.policy_id}")
                raise ValueError(f"Policy not found: {policy.policy_id}")
            logger.error(f"Failed to update policy: {e}", exc_info=True)
            raise RuntimeError(f"Failed to update policy: {e}")

    def delete(self, project_id: str, policy_id: str) -> None:
        """
        Hard delete a policy (use soft delete via update instead for audit trail).

        Args:
            project_id: Project ID
            policy_id: Policy ID
        """
        try:
            self.table.delete_item(
                Key={
                    "PK": make_project_pk(project_id),
                    "SK": make_policy_sk(policy_id),
                }
            )

            logger.info(
                f"Hard-deleted policy {policy_id}",
                extra={"project_id": project_id, "policy_id": policy_id},
            )

        except ClientError as e:
            logger.error(f"Failed to delete policy: {e}", exc_info=True)
            raise RuntimeError(f"Failed to delete policy: {e}")

    # ========================================================================
    # Model/Item Conversion
    # ========================================================================

    def _model_to_item(self, policy: Policy) -> dict[str, Any]:
        """Convert Policy model to DynamoDB item."""
        item = {
            "PK": make_project_pk(policy.project_id),
            "SK": make_policy_sk(policy.policy_id),
            "entityType": ENTITY_TYPE_POLICY,
            "policyId": policy.policy_id,
            "projectId": policy.project_id,
            "companyId": policy.company_id,
            "displayName": policy.display_name,
            "approvers": policy.approvers,
            "urgency": policy.urgency.value,
            "reminderEnabled": policy.reminder_enabled,
            "status": policy.status.value,
            "isDefault": policy.is_default,
            "createdAt": policy.created_at,
            "createdBy": policy.created_by,
        }

        if policy.description:
            item["description"] = policy.description

        if policy.escalation:
            # Escalation now only contains approvers (timing is percentage-based)
            item["escalation"] = {
                "approvers": policy.escalation.approvers,
            }

        if policy.updated_at:
            item["updatedAt"] = policy.updated_at

        if policy.removed_at:
            item["removedAt"] = policy.removed_at

        if policy.removed_by:
            item["removedBy"] = policy.removed_by

        return item

    def _item_to_model(self, item: dict[str, Any]) -> Policy:
        """Convert DynamoDB item to Policy model."""
        escalation = None
        if "escalation" in item:
            esc = item["escalation"]
            # Escalation now only contains approvers (timing is percentage-based)
            escalation = EscalationConfig(approvers=esc.get("approvers", []))

        return Policy(
            policy_id=item["policyId"],
            project_id=item["projectId"],
            company_id=item["companyId"],
            display_name=item["displayName"],
            description=item.get("description"),
            approvers=item["approvers"],
            escalation=escalation,
            urgency=UrgencyLevel(item.get("urgency", "standard")),
            reminder_enabled=item.get("reminderEnabled", True),  # Default True for existing policies
            status=PolicyStatus(item.get("status", "active")),
            is_default=item.get("isDefault", False),
            created_at=item["createdAt"],
            created_by=item["createdBy"],
            updated_at=item.get("updatedAt"),
            removed_at=item.get("removedAt"),
            removed_by=item.get("removedBy"),
        )


# Singleton instance
_policy_repository: PolicyRepository | None = None


def get_policy_repository() -> PolicyRepository:
    """Get singleton PolicyRepository instance."""
    global _policy_repository
    if _policy_repository is None:
        _policy_repository = PolicyRepository()
    return _policy_repository
