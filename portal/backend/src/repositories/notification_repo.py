"""
Notification Repository (In-App Notifications)

Manages notification data in DynamoDB.

Operations:
- Create notification
- List notifications for user
- Mark as read
- Mark all as read
- Delete/dismiss notification

"""

import logging
from datetime import UTC, datetime

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.notification import Notification

logger = logging.getLogger(__name__)

settings = get_portal_settings()


class NotificationRepository:
    """Repository for notification CRUD operations."""

    def __init__(self):
        """Initialize DynamoDB connection."""
        self.dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = self.dynamodb.Table(settings.portal_table_name)

    def create(self, notification: Notification) -> Notification:
        """
        Create a new notification.

        Args:
            notification: Notification to create

        Returns:
            Created notification
        """
        try:
            self.table.put_item(Item=notification.to_dynamodb_item())
            logger.info(f"Created notification {notification.notification_id} for user {notification.user_id}")
            return notification
        except ClientError as e:
            logger.error(f"Failed to create notification: {e}")
            raise

    def get(self, user_id: str, notification_id: str) -> Notification | None:
        """
        Get a specific notification.

        Args:
            user_id: User ID
            notification_id: Notification ID

        Returns:
            Notification if found, None otherwise
        """
        try:
            response = self.table.get_item(Key={"PK": f"USER#{user_id}", "SK": f"NOTIFICATION#{notification_id}"})
            item = response.get("Item")
            if item:
                return Notification.from_dynamodb_item(item)
            return None
        except ClientError as e:
            logger.error(f"Failed to get notification {notification_id}: {e}")
            raise

    def list_by_user(
        self, user_id: str, include_read: bool = True, include_dismissed: bool = False, limit: int = 50
    ) -> list[Notification]:
        """
        List notifications for a user.

        Args:
            user_id: User ID
            include_read: Include read notifications
            include_dismissed: Include dismissed notifications
            limit: Maximum number to return

        Returns:
            List of notifications (newest first)
        """
        try:
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(f"USER#{user_id}") & Key("SK").begins_with("NOTIFICATION#"),
                ScanIndexForward=False,  # Sort descending (newest first)
                Limit=limit * 2,  # Fetch extra to account for filtering
            )

            notifications = []
            for item in response.get("Items", []):
                notif = Notification.from_dynamodb_item(item)

                # Filter based on read/dismissed status
                if not include_dismissed and notif.dismissed:
                    continue
                if not include_read and notif.is_read:
                    continue

                notifications.append(notif)

                if len(notifications) >= limit:
                    break

            return notifications
        except ClientError as e:
            logger.error(f"Failed to list notifications for user {user_id}: {e}")
            raise

    def count_unread(self, user_id: str) -> int:
        """
        Count unread notifications for a user.

        Args:
            user_id: User ID

        Returns:
            Number of unread notifications
        """
        try:
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(f"USER#{user_id}") & Key("SK").begins_with("NOTIFICATION#"),
                Select="COUNT",
                FilterExpression="is_read = :false AND dismissed = :false",
                ExpressionAttributeValues={":false": False},
            )
            return response.get("Count", 0)
        except ClientError as e:
            logger.error(f"Failed to count unread notifications: {e}")
            return 0

    def mark_as_read(self, user_id: str, notification_id: str) -> bool:
        """
        Mark a notification as read.

        Args:
            user_id: User ID
            notification_id: Notification ID

        Returns:
            True if updated, False if not found
        """
        try:
            self.table.update_item(
                Key={"PK": f"USER#{user_id}", "SK": f"NOTIFICATION#{notification_id}"},
                UpdateExpression="SET is_read = :true, read_at = :ts",
                ExpressionAttributeValues={":true": True, ":ts": datetime.now(UTC).isoformat()},
                ConditionExpression="attribute_exists(PK)",
            )
            logger.info(f"Marked notification {notification_id} as read")
            return True
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            logger.error(f"Failed to mark notification as read: {e}")
            raise

    def mark_all_as_read(self, user_id: str) -> int:
        """
        Mark all notifications as read for a user.

        Args:
            user_id: User ID

        Returns:
            Number of notifications marked as read
        """
        notifications = self.list_by_user(user_id, include_read=False, include_dismissed=False, limit=100)
        marked_count = 0

        for notif in notifications:
            if not notif.is_read:
                if self.mark_as_read(user_id, notif.notification_id):
                    marked_count += 1

        logger.info(f"Marked {marked_count} notifications as read for user {user_id}")
        return marked_count

    def dismiss(self, user_id: str, notification_id: str) -> bool:
        """
        Dismiss a notification.

        Args:
            user_id: User ID
            notification_id: Notification ID

        Returns:
            True if dismissed, False if not found
        """
        try:
            self.table.update_item(
                Key={"PK": f"USER#{user_id}", "SK": f"NOTIFICATION#{notification_id}"},
                UpdateExpression="SET dismissed = :true, dismissed_at = :ts",
                ExpressionAttributeValues={":true": True, ":ts": datetime.now(UTC).isoformat()},
                ConditionExpression="attribute_exists(PK)",
            )
            logger.info(f"Dismissed notification {notification_id}")
            return True
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            logger.error(f"Failed to dismiss notification: {e}")
            raise

    def delete(self, user_id: str, notification_id: str) -> bool:
        """
        Delete a notification.

        Args:
            user_id: User ID
            notification_id: Notification ID

        Returns:
            True if deleted, False if not found
        """
        try:
            self.table.delete_item(
                Key={"PK": f"USER#{user_id}", "SK": f"NOTIFICATION#{notification_id}"},
                ConditionExpression="attribute_exists(PK)",
            )
            logger.info(f"Deleted notification {notification_id}")
            return True
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            logger.error(f"Failed to delete notification: {e}")
            raise

    def cleanup_old(self, user_id: str, days: int = 30) -> int:
        """
        Clean up old notifications (older than specified days).

        Args:
            user_id: User ID
            days: Number of days to keep

        Returns:
            Number of notifications cleaned up
        """
        from datetime import timedelta

        cutoff = (datetime.now(UTC) - timedelta(days=days)).isoformat()
        notifications = self.list_by_user(user_id, include_read=True, include_dismissed=True, limit=500)
        cleaned = 0

        for notif in notifications:
            if notif.created_at < cutoff:
                if self.delete(user_id, notif.notification_id):
                    cleaned += 1

        if cleaned > 0:
            logger.info(f"Cleaned up {cleaned} old notifications for user {user_id}")

        return cleaned
