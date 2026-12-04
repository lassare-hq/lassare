"""
User Session Repository (Session Management)

Manages user session data in DynamoDB.

Operations:
- Create session on signin
- List sessions for a user
- Update last activity
- Revoke session(s)

"""

import logging
from datetime import UTC, datetime

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.user_session import UserSession

logger = logging.getLogger(__name__)

settings = get_portal_settings()


class UserSessionRepository:
    """Repository for user session CRUD operations."""

    MAX_SESSIONS_PER_USER = 5  # Session limit

    def __init__(self):
        """Initialize DynamoDB connection."""
        self.dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = self.dynamodb.Table(settings.portal_table_name)

    def create(self, session: UserSession) -> UserSession:
        """
        Create a new session record.

        Automatically enforces max sessions limit.

        Args:
            session: UserSession to create

        Returns:
            Created session
        """
        try:
            self.table.put_item(Item=session.to_dynamodb_item())
            logger.info(f"Created session {session.session_id} for user {session.user_id}")

            # Enforce session limit after creation
            self._enforce_session_limit(session.user_id)

            return session
        except ClientError as e:
            logger.error(f"Failed to create session: {e}")
            raise

    def _enforce_session_limit(self, user_id: str) -> None:
        """
        Enforce max sessions per user limit (max 5).

        Deletes oldest sessions if limit exceeded.
        """
        sessions = self.list_by_user(user_id, active_only=True)

        if len(sessions) > self.MAX_SESSIONS_PER_USER:
            # Sessions are sorted by last_activity_at (newest first)
            # Delete the oldest excess sessions
            excess_count = len(sessions) - self.MAX_SESSIONS_PER_USER
            oldest_sessions = sessions[-excess_count:]  # Last N are oldest

            for old_session in oldest_sessions:
                self.table.delete_item(
                    Key={"PK": f"USER#{user_id}", "SK": f"SESSION#{old_session.session_id}"}
                )
                logger.info(
                    f"Deleted oldest session {old_session.session_id} for user {user_id} "
                    f"(over limit of {self.MAX_SESSIONS_PER_USER})"
                )

    def get(self, user_id: str, session_id: str) -> UserSession | None:
        """
        Get a specific session.

        Args:
            user_id: User ID
            session_id: Session ID

        Returns:
            UserSession if found, None otherwise
        """
        try:
            response = self.table.get_item(Key={"PK": f"USER#{user_id}", "SK": f"SESSION#{session_id}"})
            item = response.get("Item")
            if item:
                return UserSession.from_dynamodb_item(item)
            return None
        except ClientError as e:
            logger.error(f"Failed to get session {session_id}: {e}")
            raise

    def list_by_user(self, user_id: str, active_only: bool = True) -> list[UserSession]:
        """
        List all sessions for a user.

        Args:
            user_id: User ID
            active_only: Only return active sessions

        Returns:
            List of sessions
        """
        try:
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(f"USER#{user_id}") & Key("SK").begins_with("SESSION#")
            )

            sessions = []
            for item in response.get("Items", []):
                session = UserSession.from_dynamodb_item(item)
                if active_only and not session.is_active:
                    continue
                sessions.append(session)

            # Sort by last activity (most recent first)
            sessions.sort(key=lambda s: s.last_activity_at, reverse=True)

            return sessions
        except ClientError as e:
            logger.error(f"Failed to list sessions for user {user_id}: {e}")
            raise

    def update_last_activity(self, user_id: str, session_id: str) -> None:
        """
        Update session's last activity timestamp.

        Args:
            user_id: User ID
            session_id: Session ID
        """
        try:
            self.table.update_item(
                Key={"PK": f"USER#{user_id}", "SK": f"SESSION#{session_id}"},
                UpdateExpression="SET last_activity_at = :ts",
                ExpressionAttributeValues={":ts": datetime.now(UTC).isoformat()},
            )
        except ClientError as e:
            logger.warning(f"Failed to update last activity for session {session_id}: {e}")
            # Don't raise - non-critical operation

    def revoke(self, user_id: str, session_id: str) -> bool:
        """
        Revoke a specific session.

        Args:
            user_id: User ID
            session_id: Session ID

        Returns:
            True if revoked, False if not found
        """
        try:
            self.table.update_item(
                Key={"PK": f"USER#{user_id}", "SK": f"SESSION#{session_id}"},
                UpdateExpression="SET is_active = :inactive, revoked_at = :ts",
                ExpressionAttributeValues={":inactive": False, ":ts": datetime.now(UTC).isoformat()},
                ConditionExpression="attribute_exists(PK)",
            )
            logger.info(f"Revoked session {session_id} for user {user_id}")
            return True
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            logger.error(f"Failed to revoke session {session_id}: {e}")
            raise

    def revoke_all(self, user_id: str, except_session_id: str | None = None) -> int:
        """
        Revoke all sessions for a user.

        Args:
            user_id: User ID
            except_session_id: Session ID to keep active (current session)

        Returns:
            Number of sessions revoked
        """
        sessions = self.list_by_user(user_id, active_only=True)
        revoked_count = 0

        for session in sessions:
            if except_session_id and session.session_id == except_session_id:
                continue
            if self.revoke(user_id, session.session_id):
                revoked_count += 1

        logger.info(f"Revoked {revoked_count} sessions for user {user_id}")
        return revoked_count

    def cleanup_expired(self, user_id: str) -> int:
        """
        Clean up expired sessions (older than 7 days of inactivity).

        Args:
            user_id: User ID

        Returns:
            Number of sessions cleaned up
        """
        from datetime import timedelta

        sessions = self.list_by_user(user_id, active_only=False)
        cutoff = (datetime.now(UTC) - timedelta(days=7)).isoformat()
        cleaned = 0

        for session in sessions:
            if session.last_activity_at < cutoff:
                self.table.delete_item(Key={"PK": f"USER#{user_id}", "SK": f"SESSION#{session.session_id}"})
                cleaned += 1

        if cleaned > 0:
            logger.info(f"Cleaned up {cleaned} expired sessions for user {user_id}")

        return cleaned
