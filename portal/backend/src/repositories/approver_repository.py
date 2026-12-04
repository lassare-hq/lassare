"""
Approver Repository

CRUD operations for Approvers in DynamoDB.

Table design:
- PK: COMPANY#{company_id}
- SK: APPROVER#{approver_id}
- GSI4PK: APPROVER#STATUS#{status} (for querying by status)
- GSI4SK: COMPANY#{company_id}#{approver_id}

Key Features:
- Company-scoped approver management
- Status-based queries via GSI4
- Soft delete with removal tracking
- Channel verification status tracking

"""

import logging
from datetime import UTC, datetime
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.approver import Approver, ApproverStatus, ApproverType
from portal.backend.src.models.constants import (
    APPROVER_SK_PREFIX,
    ENTITY_TYPE_APPROVER,
    GSI4_PK,
    GSI4_SK,
    make_approver_sk,
    make_approver_status_gsi_pk,
    make_approver_status_gsi_sk,
    make_company_pk,
)

logger = logging.getLogger(__name__)

settings = get_portal_settings()


class ApproverRepository:
    """Repository for Approver CRUD operations in DynamoDB."""

    def __init__(self) -> None:
        """Initialize repository with DynamoDB table connection."""
        dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = dynamodb.Table(settings.dynamodb_table_name)
        self.table_name = settings.dynamodb_table_name

    def create(self, approver: Approver) -> Approver:
        """
        Create a new approver in the directory.

        Args:
            approver: Approver model instance

        Returns:
            Created approver

        Raises:
            ValueError: If approver with same ID already exists in company
            RuntimeError: If DynamoDB operation fails
        """
        try:
            item = self._model_to_item(approver)

            # Prevent duplicates within company
            self.table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(PK) AND attribute_not_exists(SK)",
            )

            logger.info(
                f"Created approver {approver.approver_id}",
                extra={
                    "company_id": approver.company_id,
                    "approver_id": approver.approver_id,
                    "status": approver.status.value,
                },
            )

            return approver

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Approver already exists: {approver.approver_id}")
                raise ValueError(f"Approver already exists: {approver.approver_id}")
            logger.error(f"Failed to create approver: {e}", exc_info=True)
            raise RuntimeError(f"Failed to create approver: {e}")

    def get_by_id(self, company_id: str, approver_id: str) -> Approver | None:
        """
        Get approver by ID within a company.

        Args:
            company_id: Company ID
            approver_id: Approver ID

        Returns:
            Approver if found, None otherwise
        """
        try:
            response = self.table.get_item(
                Key={
                    "PK": make_company_pk(company_id),
                    "SK": make_approver_sk(approver_id),
                }
            )

            item = response.get("Item")
            if not item:
                return None

            return self._item_to_model(item)

        except ClientError as e:
            logger.error(f"Failed to get approver {approver_id}: {e}", exc_info=True)
            raise RuntimeError(f"Failed to get approver: {e}")

    def list_by_company(
        self,
        company_id: str,
        status: ApproverStatus | None = None,
        include_removed: bool = False,
    ) -> list[Approver]:
        """
        List all approvers for a company.

        Args:
            company_id: Company ID
            status: Optional status filter
            include_removed: Include soft-deleted approvers (default: False)

        Returns:
            List of approvers
        """
        try:
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(make_company_pk(company_id))
                & Key("SK").begins_with(APPROVER_SK_PREFIX)
            )

            items = response.get("Items", [])
            approvers = [self._item_to_model(item) for item in items]

            # Filter by status if specified
            if status:
                approvers = [a for a in approvers if a.status == status]

            # Exclude removed unless explicitly requested
            if not include_removed:
                approvers = [a for a in approvers if a.status != ApproverStatus.REMOVED]

            logger.info(
                f"Listed {len(approvers)} approvers for company {company_id}",
                extra={"company_id": company_id, "status_filter": status.value if status else None},
            )

            return approvers

        except ClientError as e:
            logger.error(f"Failed to list approvers: {e}", exc_info=True)
            raise RuntimeError(f"Failed to list approvers: {e}")

    def list_verified(self, company_id: str) -> list[Approver]:
        """
        List only verified approvers for a company.

        Convenience method for getting approvers that can be assigned to policies.

        Args:
            company_id: Company ID

        Returns:
            List of verified approvers
        """
        return self.list_by_company(company_id, status=ApproverStatus.VERIFIED)

    def update(self, approver: Approver) -> Approver:
        """
        Update an existing approver.

        Args:
            approver: Updated approver model

        Returns:
            Updated approver

        Raises:
            ValueError: If approver not found
            RuntimeError: If DynamoDB operation fails
        """
        try:
            # Set updated_at timestamp
            approver.updated_at = datetime.now(UTC).isoformat()

            item = self._model_to_item(approver)

            self.table.put_item(
                Item=item,
                ConditionExpression="attribute_exists(PK) AND attribute_exists(SK)",
            )

            logger.info(
                f"Updated approver {approver.approver_id}",
                extra={
                    "company_id": approver.company_id,
                    "approver_id": approver.approver_id,
                    "status": approver.status.value,
                },
            )

            return approver

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Approver not found: {approver.approver_id}")
                raise ValueError(f"Approver not found: {approver.approver_id}")
            logger.error(f"Failed to update approver: {e}", exc_info=True)
            raise RuntimeError(f"Failed to update approver: {e}")

    def update_status(
        self,
        company_id: str,
        approver_id: str,
        new_status: ApproverStatus,
        **extra_fields: Any,
    ) -> Approver:
        """
        Update approver status and optionally other fields.

        Args:
            company_id: Company ID
            approver_id: Approver ID
            new_status: New status value
            **extra_fields: Additional fields to update (e.g., verified_at, removed_by)

        Returns:
            Updated approver

        Raises:
            ValueError: If approver not found
            RuntimeError: If DynamoDB operation fails
        """
        try:
            # Build update expression
            update_parts = ["#status = :status", "updated_at = :updated_at"]
            expr_names = {"#status": "status"}
            expr_values = {
                ":status": new_status.value,
                ":updated_at": datetime.now(UTC).isoformat(),
            }

            # Add GSI4 keys for status lookup
            update_parts.append(f"{GSI4_PK} = :gsi4pk")
            update_parts.append(f"{GSI4_SK} = :gsi4sk")
            expr_values[":gsi4pk"] = make_approver_status_gsi_pk(new_status.value)
            expr_values[":gsi4sk"] = make_approver_status_gsi_sk(company_id, approver_id)

            # Add extra fields
            for field_name, field_value in extra_fields.items():
                if field_value is not None:
                    # Convert camelCase to snake_case for DynamoDB storage
                    db_field = field_name
                    update_parts.append(f"{db_field} = :{db_field}")
                    expr_values[f":{db_field}"] = field_value

            update_expression = "SET " + ", ".join(update_parts)

            response = self.table.update_item(
                Key={
                    "PK": make_company_pk(company_id),
                    "SK": make_approver_sk(approver_id),
                },
                UpdateExpression=update_expression,
                ExpressionAttributeNames=expr_names,
                ExpressionAttributeValues=expr_values,
                ConditionExpression="attribute_exists(PK) AND attribute_exists(SK)",
                ReturnValues="ALL_NEW",
            )

            logger.info(
                f"Updated approver status to {new_status.value}",
                extra={
                    "company_id": company_id,
                    "approver_id": approver_id,
                    "new_status": new_status.value,
                },
            )

            return self._item_to_model(response["Attributes"])

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Approver not found: {approver_id}")
                raise ValueError(f"Approver not found: {approver_id}")
            logger.error(f"Failed to update approver status: {e}", exc_info=True)
            raise RuntimeError(f"Failed to update approver status: {e}")

    def update_channel_status(
        self,
        company_id: str,
        approver_id: str,
        channel_index: int,
        new_status: str,
        verified_at: str | None = None,
    ) -> Approver:
        """
        Update a specific channel's verification status.

        Args:
            company_id: Company ID
            approver_id: Approver ID
            channel_index: Index of channel in channels array
            new_status: New channel status (pending, verified, bounced, failed)
            verified_at: Timestamp when verified (optional)

        Returns:
            Updated approver

        Raises:
            ValueError: If approver not found
            RuntimeError: If DynamoDB operation fails
        """
        try:
            update_expression = f"SET channels[{channel_index}].#status = :status, updated_at = :updated_at"
            expr_names = {"#status": "status"}
            expr_values = {
                ":status": new_status,
                ":updated_at": datetime.now(UTC).isoformat(),
            }

            if verified_at:
                update_expression += f", channels[{channel_index}].verified_at = :verified_at"
                expr_values[":verified_at"] = verified_at

            response = self.table.update_item(
                Key={
                    "PK": make_company_pk(company_id),
                    "SK": make_approver_sk(approver_id),
                },
                UpdateExpression=update_expression,
                ExpressionAttributeNames=expr_names,
                ExpressionAttributeValues=expr_values,
                ConditionExpression="attribute_exists(PK) AND attribute_exists(SK)",
                ReturnValues="ALL_NEW",
            )

            logger.info(
                f"Updated channel {channel_index} status to {new_status}",
                extra={
                    "company_id": company_id,
                    "approver_id": approver_id,
                    "channel_index": channel_index,
                    "new_status": new_status,
                },
            )

            return self._item_to_model(response["Attributes"])

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Approver not found: {approver_id}")
                raise ValueError(f"Approver not found: {approver_id}")
            logger.error(f"Failed to update channel status: {e}", exc_info=True)
            raise RuntimeError(f"Failed to update channel status: {e}")

    def set_primary_channel(
        self,
        company_id: str,
        approver_id: str,
        channel_index: int,
    ) -> Approver:
        """
        Set a channel as the primary notification channel.

        Clears isPrimary on all other channels and sets it on the specified channel.

        Args:
            company_id: Company ID
            approver_id: Approver ID
            channel_index: Index of channel to set as primary

        Returns:
            Updated approver

        Raises:
            ValueError: If approver not found or channel_index out of bounds
            RuntimeError: If DynamoDB operation fails
        """
        # First fetch the approver to update channels in memory
        approver = self.get_by_id(company_id, approver_id)
        if not approver:
            raise ValueError(f"Approver not found: {approver_id}")

        if channel_index < 0 or channel_index >= len(approver.channels):
            raise ValueError(f"Channel index {channel_index} out of bounds")

        # Update channels in memory
        for i, channel in enumerate(approver.channels):
            channel["isPrimary"] = (i == channel_index)

        # Persist the update
        return self.update(approver)

    def soft_delete(
        self,
        company_id: str,
        approver_id: str,
        removed_by: str,
        removal_reason: str | None = None,
    ) -> Approver:
        """
        Soft delete an approver (set status to removed).

        Args:
            company_id: Company ID
            approver_id: Approver ID
            removed_by: Email of admin who removed
            removal_reason: Optional reason for removal

        Returns:
            Updated approver with removed status

        Raises:
            ValueError: If approver not found
            RuntimeError: If DynamoDB operation fails
        """
        now = datetime.now(UTC).isoformat()

        return self.update_status(
            company_id=company_id,
            approver_id=approver_id,
            new_status=ApproverStatus.REMOVED,
            removed_at=now,
            removed_by=removed_by,
            removal_reason=removal_reason,
        )

    def hard_delete(self, company_id: str, approver_id: str) -> None:
        """
        Permanently delete an approver (for cleanup jobs).

        Args:
            company_id: Company ID
            approver_id: Approver ID

        Raises:
            ValueError: If approver not found
            RuntimeError: If DynamoDB operation fails
        """
        try:
            self.table.delete_item(
                Key={
                    "PK": make_company_pk(company_id),
                    "SK": make_approver_sk(approver_id),
                },
                ConditionExpression="attribute_exists(PK) AND attribute_exists(SK)",
            )

            logger.info(
                f"Hard deleted approver {approver_id}",
                extra={"company_id": company_id, "approver_id": approver_id},
            )

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Approver not found: {approver_id}")
                raise ValueError(f"Approver not found: {approver_id}")
            logger.error(f"Failed to hard delete approver: {e}", exc_info=True)
            raise RuntimeError(f"Failed to hard delete approver: {e}")

    def check_approver_id_exists(self, company_id: str, approver_id: str) -> bool:
        """
        Check if an approver_id already exists in the company.

        Args:
            company_id: Company ID
            approver_id: Approver ID to check

        Returns:
            True if exists, False otherwise
        """
        try:
            response = self.table.get_item(
                Key={
                    "PK": make_company_pk(company_id),
                    "SK": make_approver_sk(approver_id),
                },
                ProjectionExpression="PK",
            )

            return "Item" in response

        except ClientError as e:
            logger.error(f"Failed to check approver existence: {e}", exc_info=True)
            raise RuntimeError(f"Failed to check approver existence: {e}")

    def _model_to_item(self, approver: Approver) -> dict[str, Any]:
        """Convert Approver model to DynamoDB item."""
        pk = make_company_pk(approver.company_id)
        sk = make_approver_sk(approver.approver_id)

        item = {
            "PK": pk,
            "SK": sk,
            "entity_type": ENTITY_TYPE_APPROVER,
            # GSI4 for status queries
            GSI4_PK: make_approver_status_gsi_pk(approver.status.value),
            GSI4_SK: make_approver_status_gsi_sk(approver.company_id, approver.approver_id),
            # Core fields
            "approver_id": approver.approver_id,
            "company_id": approver.company_id,
            "display_name": approver.display_name,
            # Approver type (person or system)
            "approver_type": approver.approver_type.value,
            "status": approver.status.value,
            "channels": approver.channels,
            # Timestamps
            "created_at": approver.created_at,
            "created_by": approver.created_by,
        }

        # webhook_id for system approvers
        if approver.webhook_id:
            item["webhook_id"] = approver.webhook_id

        # environment_id for person approvers (can be null for global)
        # Always save the field, even if None, to distinguish between unset and global
        item["environment_id"] = approver.environment_id

        # Optional fields
        if approver.updated_at:
            item["updated_at"] = approver.updated_at
        if approver.verification_sent_at:
            item["verification_sent_at"] = approver.verification_sent_at
        if approver.verification_expires_at:
            item["verification_expires_at"] = approver.verification_expires_at
        if approver.verified_at:
            item["verified_at"] = approver.verified_at
        if approver.removed_at:
            item["removed_at"] = approver.removed_at
        if approver.removed_by:
            item["removed_by"] = approver.removed_by
        if approver.removal_reason:
            item["removal_reason"] = approver.removal_reason
        # Promotion tracking - link between staging/production approvers
        if approver.linked_approver_id:
            item["linked_approver_id"] = approver.linked_approver_id

        return item

    def _item_to_model(self, item: dict[str, Any]) -> Approver:
        """Convert DynamoDB item to Approver model."""
        # Parse approver_type, default to PERSON for backwards compatibility
        approver_type_str = item.get("approver_type", "person")
        approver_type = ApproverType(approver_type_str)

        return Approver(
            approver_id=item["approver_id"],
            company_id=item["company_id"],
            display_name=item["display_name"],
            approver_type=approver_type,
            webhook_id=item.get("webhook_id"),
            status=ApproverStatus(item["status"]),
            channels=item.get("channels", []),
            created_at=item["created_at"],
            created_by=item["created_by"],
            updated_at=item.get("updated_at"),
            verification_sent_at=item.get("verification_sent_at"),
            verification_expires_at=item.get("verification_expires_at"),
            verified_at=item.get("verified_at"),
            removed_at=item.get("removed_at"),
            removed_by=item.get("removed_by"),
            removal_reason=item.get("removal_reason"),
            environment_id=item.get("environment_id"),
            linked_approver_id=item.get("linked_approver_id"),  # Promotion tracking
        )
