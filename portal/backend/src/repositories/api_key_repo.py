"""
API Key Repository

CRUD operations for API keys in DynamoDB.

Table Design (per data-model.md Entity #6):
- PK: COMPANY#{company_id}
- SK: APIKEY#{key_id}
- GSI1 (APIKeyPrefixLookup): PK=apikey#{key_prefix}, SK=METADATA (for fast Gateway auth)
- GSI2 (APIKeyHashLookup): DEPRECATED - PK=APIKEY#{key_hash}, SK=METADATA (legacy)

Key Security:
- Full API key format: lsk_{64 random alphanumeric characters}
- Stored as bcrypt hash (hashed_key) with cost factor 12 (~100ms per hash)
- Only prefix (first 8 chars) shown in UI
- Actual key shown ONCE on creation
- Gateway validates via GSI1 prefix lookup + bcrypt verification + in-memory cache
"""

import logging
from datetime import UTC, datetime

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.api_key import APIKey

logger = logging.getLogger(__name__)

settings = get_portal_settings()


class APIKeyRepository:
    """Repository for API Key CRUD operations"""

    def __init__(self):
        dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = dynamodb.Table(settings.dynamodb_table_name)
        self.table_name = settings.dynamodb_table_name

    def create(self, api_key: APIKey) -> APIKey:
        """
        Create new API key record.

        Args:
            api_key: APIKey model instance

        Returns:
            Created API key

        Raises:
            ValueError: If key already exists
            RuntimeError: If DynamoDB operation fails
        """
        try:
            # Convert to DynamoDB item (per data-model.md)
            # GSI1 is used by Gateway for fast prefix lookup + bcrypt verification
            item = {
                "PK": f"COMPANY#{api_key.company_id}",
                "SK": f"APIKEY#{api_key.key_id}",
                "GSI1PK": f"apikey#{api_key.key_prefix}",  # For fast Gateway auth lookup
                "GSI1SK": "METADATA",
                "entity_type": "api_key",
                "key_id": api_key.key_id,
                "company_id": api_key.company_id,
                "hashed_key": api_key.hashed_key,  # bcrypt hash for secure validation
                "key_prefix": api_key.key_prefix,  # First 8 chars for UI
                "active": api_key.status == "active",  # Boolean for Gateway filter
                "status": api_key.status,  # "active" | "revoked" (for UI)
                "created_at": api_key.created_at,  # Already ISO 8601 string
            }

            # Add optional fields
            if api_key.name:
                item["name"] = api_key.name
            if api_key.description:
                item["description"] = api_key.description
            if api_key.environment:
                item["environment"] = api_key.environment
            if api_key.created_by:
                item["created_by"] = api_key.created_by
            if api_key.expires_at:
                item["expires_at"] = api_key.expires_at
            if api_key.last_used_at:
                item["last_used_at"] = api_key.last_used_at
            if api_key.revoked_at:
                item["revoked_at"] = api_key.revoked_at
            if api_key.revoked_reason:
                item["revoked_reason"] = api_key.revoked_reason

            # Put item with condition (prevent overwrites)
            self.table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(PK) AND attribute_not_exists(SK)"
            )

            logger.info(
                f"Created API key: {api_key.key_id}",
                extra={"company_id": api_key.company_id, "key_id": api_key.key_id}
            )

            return api_key

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"API key already exists: {api_key.key_id}")
                raise ValueError(f"API key {api_key.key_id} already exists")
            else:
                logger.error(f"Failed to create API key: {e}", exc_info=True)
                raise RuntimeError(f"Failed to create API key: {e}")

    def get_by_id(self, company_id: str, key_id: str) -> APIKey | None:
        """
        Get API key by ID.

        Args:
            company_id: Company ID (partition key)
            key_id: API key ID (part of sort key)

        Returns:
            APIKey if found, None otherwise
        """
        try:
            response = self.table.get_item(
                Key={
                    "PK": f"COMPANY#{company_id}",
                    "SK": f"APIKEY#{key_id}"
                }
            )

            item = response.get("Item")
            if not item:
                return None

            return self._item_to_model(item)

        except ClientError as e:
            logger.error(f"Failed to get API key {key_id}: {e}", exc_info=True)
            raise RuntimeError(f"Failed to get API key: {e}")

    def get_by_prefix(self, key_prefix: str) -> APIKey | None:
        """
        Get API key by prefix using GSI1 (APIKeyPrefixLookup).

        Primary method for API key validation. Gateway uses this for fast lookup,
        then verifies full key with bcrypt.

        Args:
            key_prefix: First 8 characters of the API key (e.g., "lsk_abc1")

        Returns:
            APIKey if found and active, None otherwise
        """
        try:
            response = self.table.query(
                IndexName="GSI1",
                KeyConditionExpression=Key("GSI1PK").eq(f"apikey#{key_prefix}"),
                FilterExpression="#active = :active_true",
                ExpressionAttributeNames={"#active": "active"},
                ExpressionAttributeValues={":active_true": True},
                Limit=1,  # Should only be one active key with this prefix
            )

            items = response.get("Items", [])
            if not items:
                return None

            return self._item_to_model(items[0])

        except ClientError as e:
            logger.error(f"Failed to get API key by prefix: {e}", exc_info=True)
            raise RuntimeError(f"Failed to get API key by prefix: {e}")

    def get_by_hash(self, key_hash: str) -> APIKey | None:
        """
        DEPRECATED: Get API key by hash using GSI2 (APIKeyHashLookup).

        This method is deprecated. Use get_by_prefix() for new code.
        Kept for backward compatibility with legacy keys.

        Args:
            key_hash: SHA-256 hash of the full API key

        Returns:
            APIKey if found and active, None otherwise
        """
        try:
            response = self.table.query(
                IndexName="GSI2",
                KeyConditionExpression=Key("GSI2PK").eq(f"APIKEY#{key_hash}"),
                FilterExpression="#status = :active_status",
                ExpressionAttributeNames={"#status": "status"},  # status is a reserved word
                ExpressionAttributeValues={":active_status": "active"},
            )

            items = response.get("Items", [])
            if not items:
                return None

            # Should only be one active key with this hash
            return self._item_to_model(items[0])

        except ClientError as e:
            logger.error(f"Failed to get API key by hash: {e}", exc_info=True)
            raise RuntimeError(f"Failed to get API key by hash: {e}")

    def list_by_company(
        self, company_id: str, active_only: bool = True
    ) -> list[APIKey]:
        """
        List all API keys for a company.

        Args:
            company_id: Company ID
            active_only: Only return active keys (default: True)

        Returns:
            List of API keys
        """
        try:
            # Query by company_id (PK) and SK begins_with "APIKEY#"
            key_condition = Key("PK").eq(f"COMPANY#{company_id}") & Key("SK").begins_with("APIKEY#")

            # Build filter expression
            filter_parts = []
            expression_values = {}
            expression_names = {}

            if active_only:
                filter_parts.append("#status = :active_status")
                expression_names["#status"] = "status"  # Reserved word
                expression_values[":active_status"] = "active"

            # Execute query
            query_kwargs = {"KeyConditionExpression": key_condition}
            if filter_parts:
                query_kwargs["FilterExpression"] = " AND ".join(filter_parts)
                query_kwargs["ExpressionAttributeValues"] = expression_values
                query_kwargs["ExpressionAttributeNames"] = expression_names

            response = self.table.query(**query_kwargs)

            items = response.get("Items", [])
            return [self._item_to_model(item) for item in items]

        except ClientError as e:
            logger.error(f"Failed to list API keys for company {company_id}: {e}", exc_info=True)
            raise RuntimeError(f"Failed to list API keys: {e}")

    def update_last_used(self, company_id: str, key_id: str) -> None:
        """
        Update last_used_at timestamp for an API key.

        Called on each successful API request using this key.

        Args:
            company_id: Company ID
            key_id: API key ID
        """
        try:
            self.table.update_item(
                Key={
                    "PK": f"COMPANY#{company_id}",
                    "SK": f"APIKEY#{key_id}"
                },
                UpdateExpression="SET last_used_at = :timestamp",
                ExpressionAttributeValues={":timestamp": datetime.now(UTC).isoformat()},
            )

            logger.debug(f"Updated last_used_at for API key {key_id}")

        except ClientError as e:
            # Don't raise - this is a non-critical update
            logger.warning(f"Failed to update last_used_at for key {key_id}: {e}")

    def update_personal_fields(
        self,
        company_id: str,
        key_id: str,
        user_id: str,
        is_personal: bool,
        scopes: list[str],
    ) -> None:
        """
        Update personal API key specific fields.

        Args:
            company_id: Company ID
            key_id: API key ID
            user_id: User ID who owns this personal key
            is_personal: Whether this is a personal key
            scopes: Permission scopes
        """
        try:
            self.table.update_item(
                Key={
                    "PK": f"COMPANY#{company_id}",
                    "SK": f"APIKEY#{key_id}"
                },
                UpdateExpression="SET user_id = :uid, is_personal = :personal, scopes = :scopes",
                ExpressionAttributeValues={
                    ":uid": user_id,
                    ":personal": is_personal,
                    ":scopes": scopes,
                },
            )

            logger.info(
                f"Updated personal fields for API key {key_id}",
                extra={"key_id": key_id, "user_id": user_id, "is_personal": is_personal},
            )

        except ClientError as e:
            logger.error(f"Failed to update personal fields for key {key_id}: {e}", exc_info=True)
            raise RuntimeError(f"Failed to update personal fields: {e}")

    def revoke(self, company_id: str, key_id: str, reason: str | None = None) -> None:
        """
        Revoke an API key (cannot un-revoke per data-model.md).

        Args:
            company_id: Company ID
            key_id: API key ID
            reason: Optional reason for revocation

        Raises:
            ValueError: If key not found
            RuntimeError: If DynamoDB operation fails
        """
        try:
            # Set both status (for UI) and active (for Gateway GSI1 filter)
            update_expr = "SET #status = :revoked_status, #active = :active_false, revoked_at = :revoked_at"
            expr_values = {
                ":revoked_status": "revoked",
                ":active_false": False,  # Boolean for Gateway filter
                ":revoked_at": datetime.now(UTC).isoformat(),
            }
            expr_names = {
                "#status": "status",  # Reserved word
                "#active": "active",
            }

            if reason:
                update_expr += ", revoked_reason = :reason"
                expr_values[":reason"] = reason

            self.table.update_item(
                Key={
                    "PK": f"COMPANY#{company_id}",
                    "SK": f"APIKEY#{key_id}"
                },
                UpdateExpression=update_expr,
                ExpressionAttributeNames=expr_names,
                ExpressionAttributeValues=expr_values,
                ConditionExpression="attribute_exists(PK)",
                ReturnValues="ALL_NEW",
            )

            logger.info(
                f"Revoked API key: {key_id}",
                extra={"company_id": company_id, "key_id": key_id, "reason": reason}
            )

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"API key not found: {key_id}")
                raise ValueError(f"API key {key_id} not found")
            else:
                logger.error(f"Failed to revoke API key {key_id}: {e}", exc_info=True)
                raise RuntimeError(f"Failed to revoke API key: {e}")

    def delete(self, company_id: str, key_id: str) -> None:
        """
        Hard delete an API key (use revoke() instead for soft delete).

        Args:
            company_id: Company ID
            key_id: API key ID

        Raises:
            ValueError: If key not found
            RuntimeError: If DynamoDB operation fails
        """
        try:
            self.table.delete_item(
                Key={
                    "PK": f"COMPANY#{company_id}",
                    "SK": f"APIKEY#{key_id}"
                },
                ConditionExpression="attribute_exists(PK)",
            )

            logger.info(f"Deleted API key: {key_id}", extra={"company_id": company_id, "key_id": key_id})

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"API key not found: {key_id}")
                raise ValueError(f"API key {key_id} not found")
            else:
                logger.error(f"Failed to delete API key {key_id}: {e}", exc_info=True)
                raise RuntimeError(f"Failed to delete API key: {e}")

    def _item_to_model(self, item: dict) -> APIKey:
        """
        Convert DynamoDB item to APIKey model.

        Handles both new (bcrypt) and legacy (SHA-256) keys.

        Args:
            item: DynamoDB item dict

        Returns:
            APIKey instance
        """
        # Handle both new (hashed_key) and legacy (key_hash) keys
        hashed_key = item.get("hashed_key")
        if not hashed_key:
            # Legacy key - use key_hash as placeholder (won't validate via bcrypt)
            hashed_key = item.get("key_hash", "")
            logger.warning(
                f"Legacy API key found without bcrypt hash: {item.get('key_id')}. "
                "Re-create this key for improved security."
            )

        return APIKey(
            key_id=item["key_id"],
            company_id=item["company_id"],
            hashed_key=hashed_key,  # bcrypt hash (or legacy SHA-256 as fallback)
            key_prefix=item["key_prefix"],  # First 8 chars for UI
            key_hash=item.get("key_hash"),  # DEPRECATED: SHA-256 hash (legacy)
            name=item.get("name"),  # Optional
            description=item.get("description"),  # Optional
            environment=item.get("environment", "all"),  # Default "all" for legacy keys
            created_by=item.get("created_by"),  # Optional
            expires_at=item.get("expires_at"),  # Optional
            created_at=item["created_at"],  # Already ISO 8601 string
            last_used_at=item.get("last_used_at"),  # Optional
            status=item.get("status", "active"),  # "active" | "revoked"
            revoked_at=item.get("revoked_at"),  # Optional
            revoked_reason=item.get("revoked_reason"),  # Optional
            # Personal API key fields (Feature 004)
            user_id=item.get("user_id"),  # Optional
            is_personal=item.get("is_personal", False),  # Default False for regular keys
            scopes=item.get("scopes", []),  # Optional
        )
