"""
AdminAction Repository

CRUD operations for AdminActions in DynamoDB.

Table Design (per data-model.md Entity #9):
- PK: ADMIN#AUDIT (shared partition for all admin actions)
- SK: ACTION#{timestamp}#{company_id} (sorted by time for chronological access)

Key Features:
- Immutable audit log (no updates/deletes)
- Time-sorted access patterns
- Company-filtered queries
"""

import logging
from datetime import UTC, datetime

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.admin_action import AdminAction

logger = logging.getLogger(__name__)

settings = get_portal_settings()


class AdminActionRepository:
    """Repository for AdminAction audit log operations"""

    def __init__(self):
        dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = dynamodb.Table(settings.dynamodb_table_name)
        self.table_name = settings.dynamodb_table_name

    def create(self, action: AdminAction) -> AdminAction:
        """
        Create new admin action log entry (append-only, immutable).

        Args:
            action: AdminAction model instance

        Returns:
            Created action

        Raises:
            ValueError: If action already exists (duplicate action_id)
            RuntimeError: If DynamoDB operation fails
        """
        try:
            # Convert to DynamoDB item
            item = {
                "PK": "ADMIN#AUDIT",  # Shared partition
                "SK": f"ACTION#{action.performed_at}#{action.company_id}",  # Time-sorted
                "entity_type": "admin_action",
                "action_id": action.action_id,
                "company_id": action.company_id,
                "admin_user_id": action.admin_user_id,
                "action_type": action.action_type,
                "action_details": action.action_details,
                "performed_at": action.performed_at,
                "ip_address": action.ip_address,
            }

            # Put with condition (prevent duplicate action_id)
            # Note: SK is timestamp-based so duplicates are unlikely
            self.table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(PK) AND attribute_not_exists(SK)",
            )

            logger.info(
                f"Logged admin action: {action.action_type} on company {action.company_id}",
                extra={
                    "action_id": action.action_id,
                    "company_id": action.company_id,
                    "action_type": action.action_type,
                    "admin_user_id": action.admin_user_id,
                },
            )

            return action

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Admin action already exists: {action.action_id}")
                raise ValueError(f"Admin action {action.action_id} already exists")
            else:
                logger.error(f"Failed to create admin action: {e}", exc_info=True)
                raise RuntimeError(f"Failed to create admin action: {e}")

    def list_all(self, limit: int = 100, start_key: dict | None = None) -> tuple[list[AdminAction], dict | None]:
        """
        List all admin actions in chronological order (most recent first).

        Args:
            limit: Maximum number of items to return (default: 100)
            start_key: Pagination token from previous response

        Returns:
            Tuple of (actions list, next pagination token)
        """
        try:
            query_params = {
                "KeyConditionExpression": Key("PK").eq("ADMIN#AUDIT"),
                "Limit": limit,
                "ScanIndexForward": False,  # Descending order (newest first)
            }

            if start_key:
                query_params["ExclusiveStartKey"] = start_key

            response = self.table.query(**query_params)

            items = response.get("Items", [])
            actions = [self._item_to_model(item) for item in items]
            next_key = response.get("LastEvaluatedKey")

            logger.info(
                f"Listed {len(actions)} admin actions",
                extra={"count": len(actions), "has_more": next_key is not None},
            )

            return actions, next_key

        except ClientError as e:
            logger.error(f"Failed to list admin actions: {e}", exc_info=True)
            raise RuntimeError(f"Failed to list admin actions: {e}")

    def list_by_company(
        self, company_id: str, limit: int = 50, start_key: dict | None = None
    ) -> tuple[list[AdminAction], dict | None]:
        """
        List admin actions for a specific company.

        Uses filter expression on top of chronological query.

        Args:
            company_id: Company ID to filter by
            limit: Maximum number of items to return (default: 50)
            start_key: Pagination token from previous response

        Returns:
            Tuple of (actions list, next pagination token)
        """
        try:
            query_params = {
                "KeyConditionExpression": Key("PK").eq("ADMIN#AUDIT"),
                "FilterExpression": "company_id = :cid",
                "ExpressionAttributeValues": {":cid": company_id},
                "Limit": limit,
                "ScanIndexForward": False,  # Newest first
            }

            if start_key:
                query_params["ExclusiveStartKey"] = start_key

            response = self.table.query(**query_params)

            items = response.get("Items", [])
            actions = [self._item_to_model(item) for item in items]
            next_key = response.get("LastEvaluatedKey")

            logger.info(
                f"Listed {len(actions)} admin actions for company {company_id}",
                extra={"company_id": company_id, "count": len(actions)},
            )

            return actions, next_key

        except ClientError as e:
            logger.error(f"Failed to list admin actions for company: {e}", exc_info=True)
            raise RuntimeError(f"Failed to list admin actions for company: {e}")

    def list_by_time_range(
        self,
        start_time: str,
        end_time: str,
        limit: int = 100,
        start_key: dict | None = None,
    ) -> tuple[list[AdminAction], dict | None]:
        """
        List admin actions within a time range.

        Args:
            start_time: Start timestamp (ISO 8601, inclusive)
            end_time: End timestamp (ISO 8601, inclusive)
            limit: Maximum number of items to return
            start_key: Pagination token from previous response

        Returns:
            Tuple of (actions list, next pagination token)
        """
        try:
            query_params = {
                "KeyConditionExpression": Key("PK").eq("ADMIN#AUDIT")
                & Key("SK").between(f"ACTION#{start_time}#", f"ACTION#{end_time}#~"),  # ~ is after all chars
                "Limit": limit,
                "ScanIndexForward": False,  # Newest first
            }

            if start_key:
                query_params["ExclusiveStartKey"] = start_key

            response = self.table.query(**query_params)

            items = response.get("Items", [])
            actions = [self._item_to_model(item) for item in items]
            next_key = response.get("LastEvaluatedKey")

            logger.info(
                f"Listed {len(actions)} admin actions between {start_time} and {end_time}",
                extra={"count": len(actions), "start_time": start_time, "end_time": end_time},
            )

            return actions, next_key

        except ClientError as e:
            logger.error(f"Failed to list admin actions by time range: {e}", exc_info=True)
            raise RuntimeError(f"Failed to list admin actions by time range: {e}")

    def list_by_action_type(
        self, action_type: str, limit: int = 50, start_key: dict | None = None
    ) -> tuple[list[AdminAction], dict | None]:
        """
        List admin actions of a specific type.

        Uses filter expression on top of chronological query.

        Args:
            action_type: Action type to filter by
            limit: Maximum number of items to return
            start_key: Pagination token from previous response

        Returns:
            Tuple of (actions list, next pagination token)
        """
        try:
            query_params = {
                "KeyConditionExpression": Key("PK").eq("ADMIN#AUDIT"),
                "FilterExpression": "action_type = :at",
                "ExpressionAttributeValues": {":at": action_type},
                "Limit": limit,
                "ScanIndexForward": False,  # Newest first
            }

            if start_key:
                query_params["ExclusiveStartKey"] = start_key

            response = self.table.query(**query_params)

            items = response.get("Items", [])
            actions = [self._item_to_model(item) for item in items]
            next_key = response.get("LastEvaluatedKey")

            logger.info(
                f"Listed {len(actions)} admin actions of type {action_type}",
                extra={"action_type": action_type, "count": len(actions)},
            )

            return actions, next_key

        except ClientError as e:
            logger.error(f"Failed to list admin actions by type: {e}", exc_info=True)
            raise RuntimeError(f"Failed to list admin actions by type: {e}")

    def list_actions(
        self,
        start_date: str,
        end_date: str,
        admin_user_id: str | None = None,
        action_type: str | None = None,
        company_id: str | None = None,
        limit: int = 100,
    ) -> list[AdminAction]:
        """
        List admin actions with optional filters.

        Combines time range query with optional filters for admin user, action type, and company.

        Args:
            start_date: Start timestamp (ISO 8601, inclusive)
            end_date: End timestamp (ISO 8601, inclusive)
            admin_user_id: Optional filter by admin user ID
            action_type: Optional filter by action type
            company_id: Optional filter by company ID
            limit: Maximum number of items to return

        Returns:
            List of admin actions matching all filters
        """
        try:
            # Build filter expression for optional filters
            filter_expressions = []
            expression_attribute_values = {}

            if admin_user_id:
                filter_expressions.append("admin_user_id = :admin_user_id")
                expression_attribute_values[":admin_user_id"] = admin_user_id

            if action_type:
                filter_expressions.append("action_type = :action_type")
                expression_attribute_values[":action_type"] = action_type

            if company_id:
                filter_expressions.append("company_id = :company_id")
                expression_attribute_values[":company_id"] = company_id

            # Base query with time range
            query_params = {
                "KeyConditionExpression": Key("PK").eq("ADMIN#AUDIT")
                & Key("SK").between(f"ACTION#{start_date}#", f"ACTION#{end_date}#~"),
                "Limit": limit,
                "ScanIndexForward": False,  # Newest first
            }

            # Add filter expression if any filters specified
            if filter_expressions:
                query_params["FilterExpression"] = " AND ".join(filter_expressions)
                query_params["ExpressionAttributeValues"] = expression_attribute_values

            response = self.table.query(**query_params)

            items = response.get("Items", [])
            actions = [self._item_to_model(item) for item in items]

            logger.info(
                f"Listed {len(actions)} admin actions with filters",
                extra={
                    "count": len(actions),
                    "start_date": start_date,
                    "end_date": end_date,
                    "admin_user_id": admin_user_id,
                    "action_type": action_type,
                    "company_id": company_id,
                },
            )

            return actions

        except ClientError as e:
            logger.error(f"Failed to list admin actions: {e}", exc_info=True)
            raise RuntimeError(f"Failed to list admin actions: {e}")

    def create_action(
        self,
        admin_user_id: str,
        action_type: str,
        target_type: str,
        target_id: str,
        metadata: dict,
        ip_address: str,
        admin_email: str | None = None,
    ) -> AdminAction:
        """
        Helper method to create an admin action from individual fields.

        Args:
            admin_user_id: Admin user ID performing the action
            action_type: Type of action (e.g., "company_suspend", "limits_adjust")
            target_type: Type of target resource (e.g., "company", "webhook")
            target_id: ID of the target resource
            metadata: Action-specific metadata (reason, before/after values, etc.)
            ip_address: IP address of the admin
            admin_email: Optional admin email address

        Returns:
            Created AdminAction
        """
        import uuid

        # Build action_details with standard fields
        action_details = {
            "target_type": target_type,
            "target_id": target_id,
            **metadata,
        }

        if admin_email:
            action_details["admin_email"] = admin_email

        # Create AdminAction model
        action = AdminAction(
            action_id=f"act_{uuid.uuid4().hex[:16]}",
            company_id=target_id if target_type == "company" else metadata.get("company_id", "unknown"),
            admin_user_id=admin_user_id,
            action_type=action_type,
            action_details=action_details,
            performed_at=datetime.now(UTC).isoformat(),
            ip_address=ip_address,
        )

        # Save to DynamoDB
        return self.create(action)

    def _item_to_model(self, item: dict) -> AdminAction:
        """Convert DynamoDB item to AdminAction model"""
        return AdminAction(
            action_id=item["action_id"],
            company_id=item["company_id"],
            admin_user_id=item["admin_user_id"],
            action_type=item["action_type"],
            action_details=item["action_details"],
            performed_at=item["performed_at"],
            ip_address=item["ip_address"],
        )
