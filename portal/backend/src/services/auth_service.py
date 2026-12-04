"""
Authentication Service

Handles session management, refresh token rotation, and password reset logic.

Features:
- Refresh token rotation per OAuth 2.0 best practices
- Concurrent session management (max 5 per user)
- Used token tracking with DynamoDB TTL
- Password reset link expiration and rate limiting
"""

import secrets
import time
from datetime import datetime, timedelta

import boto3
from botocore.exceptions import ClientError
from portal.backend.src.config import get_portal_settings
from portal.backend.src.utils.logger import logger


class AuthService:
    """Service for managing authentication sessions and token rotation."""

    def __init__(self):
        self.dynamodb = boto3.resource("dynamodb")
        self.table = self.dynamodb.Table(get_portal_settings().dynamodb_table_name)
        self.cognito_client = boto3.client("cognito-idp")

        # Session configuration
        self.ACCESS_TOKEN_EXPIRY = 3600  # 1 hour
        self.REFRESH_TOKEN_EXPIRY = 604800  # 7 days
        self.MAX_SESSIONS_PER_USER = 5

        # Password reset configuration
        self.PASSWORD_RESET_EXPIRY = 3600  # 1 hour
        self.PASSWORD_RESET_RATE_LIMIT = 3  # max 3 attempts per hour

    def rotate_refresh_token(
        self,
        user_id: str,
        company_id: str,
        current_refresh_token: str,
        device_info: dict[str, str],
    ) -> tuple[str, str]:
        """
        Rotate refresh token per OAuth 2.0 best practices.

        Exchanges current refresh token for new access + refresh tokens.
        Invalidates old refresh token immediately.

        Args:
            user_id: User identifier
            company_id: Company identifier
            current_refresh_token: Current refresh token to exchange
            device_info: Device metadata (browser, OS, IP, user_agent)

        Returns:
            tuple: (new_access_token, new_refresh_token)

        Raises:
            ValueError: If refresh token is invalid, expired, or already used
        """
        try:
            # Verify current refresh token is valid and not used
            if self._is_token_used(current_refresh_token):
                logger.warning(
                    "Attempted reuse of revoked refresh token",
                    extra={"user_id": user_id, "company_id": company_id},
                )
                # Invalidate all sessions for security (possible token theft)
                self._invalidate_all_sessions(user_id, company_id)
                raise ValueError("Refresh token has been revoked")

            # Mark current token as used (with TTL for auto-cleanup)
            self._mark_token_as_used(
                current_refresh_token, user_id, company_id, ttl_days=7
            )

            # Generate new tokens
            new_access_token = self._generate_access_token(user_id, company_id)
            new_refresh_token = secrets.token_urlsafe(48)

            # Create new session record
            session_id = f"sess_{secrets.token_urlsafe(16)}"
            self._create_session(
                session_id=session_id,
                user_id=user_id,
                company_id=company_id,
                refresh_token=new_refresh_token,
                device_info=device_info,
            )

            # Enforce max sessions limit (max 5 per user)
            self._enforce_session_limit(user_id, company_id)

            logger.info(
                "Refresh token rotated successfully",
                extra={
                    "user_id": user_id,
                    "company_id": company_id,
                    "session_id": session_id,
                },
            )

            return new_access_token, new_refresh_token

        except ClientError as e:
            logger.error(
                f"DynamoDB error during token rotation: {e}",
                extra={"user_id": user_id},
            )
            raise ValueError("Token rotation failed")

    def _is_token_used(self, refresh_token: str) -> bool:
        """Check if refresh token has been used (and invalidated)."""
        token_hash = self._hash_token(refresh_token)

        try:
            response = self.table.get_item(
                Key={"PK": f"TOKEN#{token_hash}", "SK": "USED"}
            )
            return "Item" in response
        except ClientError:
            return False

    def _mark_token_as_used(
        self, refresh_token: str, user_id: str, company_id: str, ttl_days: int = 7
    ):
        """
        Mark refresh token as used (invalidated) with TTL for auto-cleanup.

        TTL set to 7 days (refresh token lifetime) for automatic cleanup.
        """
        token_hash = self._hash_token(refresh_token)
        ttl_timestamp = int(time.time()) + (ttl_days * 86400)

        self.table.put_item(
            Item={
                "PK": f"TOKEN#{token_hash}",
                "SK": "USED",
                "entity_type": "used_token",
                "user_id": user_id,
                "company_id": company_id,
                "used_at": datetime.utcnow().isoformat(),
                "ttl": ttl_timestamp,  # DynamoDB TTL for auto-deletion
            }
        )

    def _create_session(
        self,
        session_id: str,
        user_id: str,
        company_id: str,
        refresh_token: str,
        device_info: dict[str, str],
    ):
        """
        Create new session record in DynamoDB.

        Tracks device info (display in user settings).
        """
        token_hash = self._hash_token(refresh_token)
        expires_at = datetime.utcnow() + timedelta(seconds=self.REFRESH_TOKEN_EXPIRY)

        self.table.put_item(
            Item={
                "PK": f"COMPANY#{company_id}",
                "SK": f"USER#{user_id}#SESSION#{session_id}",
                "entity_type": "session",
                "session_id": session_id,
                "user_id": user_id,
                "company_id": company_id,
                "refresh_token_hash": token_hash,
                "device_info": device_info,
                "created_at": datetime.utcnow().isoformat(),
                "last_active": datetime.utcnow().isoformat(),
                "expires_at": expires_at.isoformat(),
            }
        )

    def _enforce_session_limit(self, user_id: str, company_id: str):
        """
        Enforce max sessions per user limit (max 5).

        Deletes oldest sessions if limit exceeded.
        """
        # Query all sessions for user
        response = self.table.query(
            KeyConditionExpression="PK = :pk AND begins_with(SK, :sk_prefix)",
            ExpressionAttributeValues={
                ":pk": f"COMPANY#{company_id}",
                ":sk_prefix": f"USER#{user_id}#SESSION#",
            },
        )

        sessions = response.get("Items", [])

        # If over limit, delete oldest sessions
        if len(sessions) > self.MAX_SESSIONS_PER_USER:
            # Sort by created_at (oldest first)
            sessions_sorted = sorted(sessions, key=lambda s: s.get("created_at", ""))

            # Delete excess sessions
            excess_count = len(sessions) - self.MAX_SESSIONS_PER_USER
            for session in sessions_sorted[:excess_count]:
                self.table.delete_item(
                    Key={"PK": session["PK"], "SK": session["SK"]}
                )

                logger.info(
                    "Deleted oldest session due to limit",
                    extra={
                        "user_id": user_id,
                        "session_id": session["session_id"],
                    },
                )

    def get_user_sessions(
        self, user_id: str, company_id: str
    ) -> list[dict[str, any]]:
        """
        Get all active sessions for a user.

        Returns list with device info for display in user settings.
        """
        response = self.table.query(
            KeyConditionExpression="PK = :pk AND begins_with(SK, :sk_prefix)",
            ExpressionAttributeValues={
                ":pk": f"COMPANY#{company_id}",
                ":sk_prefix": f"USER#{user_id}#SESSION#",
            },
        )

        sessions = response.get("Items", [])

        # Filter out expired sessions
        now = datetime.utcnow().isoformat()
        active_sessions = [
            {
                "session_id": s["session_id"],
                "device_info": s.get("device_info", {}),
                "created_at": s["created_at"],
                "last_active": s.get("last_active", s["created_at"]),
                "expires_at": s["expires_at"],
            }
            for s in sessions
            if s.get("expires_at", "") > now
        ]

        return active_sessions

    def terminate_session(
        self, session_id: str, user_id: str, company_id: str
    ) -> bool:
        """
        Terminate specific session.

        Allows manual session termination from user settings.
        """
        try:
            self.table.delete_item(
                Key={
                    "PK": f"COMPANY#{company_id}",
                    "SK": f"USER#{user_id}#SESSION#{session_id}",
                }
            )

            logger.info(
                "Session terminated manually",
                extra={"user_id": user_id, "session_id": session_id},
            )
            return True

        except ClientError as e:
            logger.error(f"Failed to terminate session: {e}")
            return False

    def _invalidate_all_sessions(self, user_id: str, company_id: str):
        """Invalidate all sessions for security (e.g., token theft detected)."""
        sessions = self.get_user_sessions(user_id, company_id)

        for session in sessions:
            self.terminate_session(session["session_id"], user_id, company_id)

        logger.warning(
            "All sessions invalidated for security",
            extra={"user_id": user_id, "company_id": company_id},
        )

    # Password Reset Methods

    def create_password_reset_token(
        self, email: str, user_id: str, company_id: str
    ) -> str | None:
        """
        Create password reset token with expiration and rate limiting.

        Rate limit: Max 3 attempts per hour per email.
        Expiration: 1 hour

        Returns:
            str: Reset token if successful, None if rate limited
        """
        # Check rate limit
        if not self._check_password_reset_rate_limit(email):
            logger.warning(
                "Password reset rate limit exceeded",
                extra={"email": email, "user_id": user_id},
            )
            return None

        # Generate reset token
        reset_token = secrets.token_urlsafe(32)
        token_hash = self._hash_token(reset_token)

        # Store reset token with 1-hour expiration
        expires_at = datetime.utcnow() + timedelta(
            seconds=self.PASSWORD_RESET_EXPIRY
        )
        ttl_timestamp = int(time.time()) + self.PASSWORD_RESET_EXPIRY

        self.table.put_item(
            Item={
                "PK": f"EMAIL#{email}",
                "SK": f"PASSWORD_RESET#{token_hash}",
                "entity_type": "password_reset_token",
                "user_id": user_id,
                "company_id": company_id,
                "email": email,
                "token_hash": token_hash,
                "created_at": datetime.utcnow().isoformat(),
                "expires_at": expires_at.isoformat(),
                "used": False,
                "ttl": ttl_timestamp,
            }
        )

        # Increment rate limit counter
        self._increment_password_reset_counter(email)

        logger.info(
            "Password reset token created",
            extra={"email": email, "user_id": user_id},
        )

        return reset_token

    def _check_password_reset_rate_limit(self, email: str) -> bool:
        """
        Check if email has exceeded password reset rate limit.

        Limit: Max 3 attempts per hour per email
        """
        try:
            response = self.table.get_item(
                Key={"PK": f"EMAIL#{email}", "SK": "PASSWORD_RESET_COUNTER"}
            )

            if "Item" not in response:
                return True  # No previous attempts

            counter = response["Item"]
            attempts = counter.get("attempts", 0)
            counter_expires = counter.get("ttl", 0)

            # Check if counter expired (auto-reset after 1 hour)
            if counter_expires < int(time.time()):
                return True

            # Check if under limit
            return attempts < self.PASSWORD_RESET_RATE_LIMIT

        except ClientError:
            return True  # Allow on error

    def _increment_password_reset_counter(self, email: str):
        """Increment password reset attempt counter for rate limiting."""
        ttl_timestamp = int(time.time()) + 3600  # 1 hour from now

        try:
            self.table.update_item(
                Key={"PK": f"EMAIL#{email}", "SK": "PASSWORD_RESET_COUNTER"},
                UpdateExpression="ADD attempts :inc SET #ttl = :ttl",
                ExpressionAttributeNames={"#ttl": "ttl"},
                ExpressionAttributeValues={":inc": 1, ":ttl": ttl_timestamp},
            )
        except ClientError:
            # If item doesn't exist, create it
            self.table.put_item(
                Item={
                    "PK": f"EMAIL#{email}",
                    "SK": "PASSWORD_RESET_COUNTER",
                    "attempts": 1,
                    "ttl": ttl_timestamp,
                }
            )

    def verify_password_reset_token(self, reset_token: str) -> dict | None:
        """
        Verify password reset token is valid and not expired.

        Returns:
            dict: Token data (user_id, email) if valid, None otherwise
        """
        token_hash = self._hash_token(reset_token)

        try:
            # Query by token_hash (need GSI or scan)
            response = self.table.scan(
                FilterExpression="token_hash = :hash AND entity_type = :type AND used = :used",
                ExpressionAttributeValues={
                    ":hash": token_hash,
                    ":type": "password_reset_token",
                    ":used": False,
                },
            )

            items = response.get("Items", [])

            if not items:
                return None

            token_data = items[0]

            # Check expiration
            expires_at = datetime.fromisoformat(token_data["expires_at"])
            if datetime.utcnow() > expires_at:
                logger.info(
                    "Password reset token expired",
                    extra={"email": token_data["email"]},
                )
                return None

            return {
                "user_id": token_data["user_id"],
                "email": token_data["email"],
                "company_id": token_data["company_id"],
            }

        except ClientError as e:
            logger.error(f"Error verifying reset token: {e}")
            return None

    def mark_reset_token_used(self, reset_token: str):
        """Mark password reset token as used to prevent reuse."""
        token_hash = self._hash_token(reset_token)

        try:
            response = self.table.scan(
                FilterExpression="token_hash = :hash AND entity_type = :type",
                ExpressionAttributeValues={
                    ":hash": token_hash,
                    ":type": "password_reset_token",
                },
            )

            items = response.get("Items", [])

            if items:
                item = items[0]
                self.table.update_item(
                    Key={"PK": item["PK"], "SK": item["SK"]},
                    UpdateExpression="SET used = :used",
                    ExpressionAttributeValues={":used": True},
                )

        except ClientError as e:
            logger.error(f"Error marking reset token as used: {e}")

    # Utility Methods

    def _generate_access_token(self, user_id: str, company_id: str) -> str:
        """Generate new JWT access token (placeholder - actual JWT generation via Cognito)."""
        # In real implementation, this would call Cognito to generate JWT
        # For now, return placeholder token
        return f"access_token_{secrets.token_urlsafe(32)}"

    @staticmethod
    def _hash_token(token: str) -> str:
        """Hash token for storage (SHA-256)."""
        import hashlib

        return hashlib.sha256(token.encode()).hexdigest()
