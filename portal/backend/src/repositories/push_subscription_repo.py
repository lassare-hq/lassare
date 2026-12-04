"""
Push Subscription Repository

Handles DynamoDB operations for Web Push subscriptions.
Part of Phase 43: Notification Bell Optimization.

DynamoDB Schema:
- PK: USER#{user_id}
- SK: PUSH_SUBSCRIPTION#{endpoint_hash}
"""

import logging
from datetime import datetime, timedelta
from typing import Any

from botocore.exceptions import ClientError
from portal.backend.src.models.push_subscription import PushSubscription
from portal.backend.src.repositories.base import DynamoDBBaseRepository

logger = logging.getLogger(__name__)


class PushSubscriptionRepository(DynamoDBBaseRepository[PushSubscription]):
    """
    Repository for Web Push subscription operations.

    Supports:
    - Create/delete subscriptions
    - Get all subscriptions for a user
    - Update last used timestamp
    - Automatic TTL cleanup for stale subscriptions
    """

    @property
    def entity_type(self) -> str:
        return "PUSH_SUBSCRIPTION"

    def _serialize(self, model: PushSubscription) -> dict[str, Any]:
        """Convert PushSubscription to DynamoDB item."""
        return model.to_dynamo_item()

    def _deserialize(self, item: dict[str, Any]) -> PushSubscription:
        """Convert DynamoDB item to PushSubscription."""
        return PushSubscription.from_dynamo_item(item)

    def save(
        self,
        user_id: str,
        company_id: str,
        endpoint: str,
        keys: dict[str, str],
        user_agent: str | None = None,
        ttl_days: int = 90,
    ) -> PushSubscription:
        """
        Save a push subscription for a user.

        If a subscription with the same endpoint already exists, it will be updated.

        Args:
            user_id: User ID
            company_id: Company ID for multi-tenancy
            endpoint: Push service endpoint URL
            keys: Dictionary with p256dh and auth keys
            user_agent: Optional browser user agent
            ttl_days: Days until subscription expires (default: 90)

        Returns:
            Created/updated PushSubscription
        """
        subscription = PushSubscription.create(
            user_id=user_id,
            company_id=company_id,
            endpoint=endpoint,
            keys=keys,
            user_agent=user_agent,
        )

        # Set TTL for automatic cleanup
        ttl_timestamp = int((datetime.utcnow() + timedelta(days=ttl_days)).timestamp())
        item = subscription.to_dynamo_item()
        item["TTL"] = ttl_timestamp

        try:
            self.table.put_item(Item=item)
            logger.info(
                f"Saved push subscription for user {user_id}, "
                f"endpoint_hash={subscription.endpoint_hash}"
            )
            return subscription
        except ClientError as e:
            logger.error(f"Failed to save push subscription: {e}")
            raise

    def delete(self, user_id: str, endpoint_hash: str) -> bool:
        """
        Delete a push subscription.

        Args:
            user_id: User ID
            endpoint_hash: Hash of the endpoint to delete

        Returns:
            True if deleted, False if not found
        """
        pk = f"USER#{user_id}"
        sk = f"PUSH_SUBSCRIPTION#{endpoint_hash}"

        try:
            self.table.delete_item(
                Key={"PK": pk, "SK": sk},
                ConditionExpression="attribute_exists(PK)",
            )
            logger.info(f"Deleted push subscription {endpoint_hash} for user {user_id}")
            return True
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(
                    f"Push subscription {endpoint_hash} not found for user {user_id}"
                )
                return False
            logger.error(f"Failed to delete push subscription: {e}")
            raise

    def delete_by_endpoint(self, user_id: str, endpoint: str) -> bool:
        """
        Delete a push subscription by full endpoint URL.

        Args:
            user_id: User ID
            endpoint: Full endpoint URL

        Returns:
            True if deleted, False if not found
        """
        import hashlib

        endpoint_hash = hashlib.sha256(endpoint.encode()).hexdigest()[:16]
        return self.delete(user_id, endpoint_hash)

    def get_by_user(self, user_id: str) -> list[PushSubscription]:
        """
        Get all push subscriptions for a user.

        Args:
            user_id: User ID

        Returns:
            List of PushSubscription objects
        """
        pk = f"USER#{user_id}"

        try:
            response = self.table.query(
                KeyConditionExpression="PK = :pk AND begins_with(SK, :sk_prefix)",
                ExpressionAttributeValues={
                    ":pk": pk,
                    ":sk_prefix": "PUSH_SUBSCRIPTION#",
                },
            )

            subscriptions = []
            for item in response.get("Items", []):
                try:
                    subscriptions.append(self._deserialize(item))
                except Exception as e:
                    logger.warning(f"Failed to deserialize subscription: {e}")

            logger.debug(f"Found {len(subscriptions)} subscriptions for user {user_id}")
            return subscriptions

        except ClientError as e:
            logger.error(f"Failed to query subscriptions for user {user_id}: {e}")
            raise

    def update_last_used(self, user_id: str, endpoint_hash: str) -> bool:
        """
        Update the last_used_at timestamp for a subscription.

        Also extends the TTL by 90 days from now.

        Args:
            user_id: User ID
            endpoint_hash: Hash of the endpoint

        Returns:
            True if updated, False if not found
        """
        pk = f"USER#{user_id}"
        sk = f"PUSH_SUBSCRIPTION#{endpoint_hash}"
        now = datetime.utcnow()
        new_ttl = int((now + timedelta(days=90)).timestamp())

        try:
            self.table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression="SET lastUsedAt = :last_used, #ttl = :new_ttl",
                ExpressionAttributeNames={"#ttl": "TTL"},
                ExpressionAttributeValues={
                    ":last_used": now.isoformat() + "Z",
                    ":new_ttl": new_ttl,
                },
                ConditionExpression="attribute_exists(PK)",
            )
            return True
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            logger.error(f"Failed to update last_used for subscription: {e}")
            raise

    def delete_all_for_user(self, user_id: str) -> int:
        """
        Delete all push subscriptions for a user.

        Used when user signs out or account is deleted.

        Args:
            user_id: User ID

        Returns:
            Number of subscriptions deleted
        """
        subscriptions = self.get_by_user(user_id)
        deleted_count = 0

        for sub in subscriptions:
            if self.delete(user_id, sub.endpoint_hash):
                deleted_count += 1

        logger.info(f"Deleted {deleted_count} subscriptions for user {user_id}")
        return deleted_count
