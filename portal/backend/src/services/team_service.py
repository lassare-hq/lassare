"""
Team Service

Business logic for team invitations and validation.

Key Features:
- Invitation token validation (JWT with 7-day expiration)
- Email notification sending (via SES)
- Invitation acceptance workflow
"""

import logging
from datetime import UTC, datetime

from portal.backend.src.config import get_portal_settings
from portal.backend.src.repositories.team_invitation_repository import TeamInvitationRepository
from portal.backend.src.repositories.user_repo import UserRepository
from portal.backend.src.services.email_service import (
    send_invitation_email as _send_invitation_email,
)
from portal.backend.src.services.email_service import (
    send_role_change_notification as _send_role_change_notification,
)

logger = logging.getLogger(__name__)
settings = get_portal_settings()


class TeamService:
    """
    Team collaboration service.

    Handles invitation validation, email notifications, and team member management.
    Idempotent operations using idempotency keys.
    """

    def __init__(self):
        self.invitation_repo = TeamInvitationRepository()
        self.user_repo = UserRepository()
        # In-memory idempotency cache (24-hour TTL in production via Redis/DynamoDB)
        self._idempotency_cache: dict[str, dict] = {}

    # ========================================================================
    # Idempotency Support
    # ========================================================================

    def check_idempotency_key(self, operation: str, idempotency_key: str) -> dict | None:
        """
        Check if operation already executed with this idempotency key.

        Prevents duplicate invitations/removals when requests are retried.

        Args:
            operation: Operation type (e.g., "invite", "remove")
            idempotency_key: Unique key from client (UUID)

        Returns:
            Previous operation result if key exists, None otherwise
        """
        cache_key = f"{operation}:{idempotency_key}"

        if cache_key in self._idempotency_cache:
            cached_result = self._idempotency_cache[cache_key]
            logger.info(
                f"Idempotency key hit: {idempotency_key}",
                extra={
                    "operation": operation,
                    "idempotency_key": idempotency_key,
                    "cached_at": cached_result.get("timestamp"),
                },
            )
            return cached_result.get("result")

        return None

    def store_idempotency_result(
        self, operation: str, idempotency_key: str, result: dict
    ) -> None:
        """
        Store operation result with idempotency key.

        Args:
            operation: Operation type
            idempotency_key: Unique key from client
            result: Operation result to cache
        """
        cache_key = f"{operation}:{idempotency_key}"

        self._idempotency_cache[cache_key] = {
            "result": result,
            "timestamp": datetime.now(UTC).isoformat(),
        }

        logger.debug(
            f"Stored idempotency result: {idempotency_key}",
            extra={"operation": operation, "idempotency_key": idempotency_key},
        )

        # TODO: In production, store in DynamoDB with TTL=24 hours instead of memory
        # This ensures idempotency works across Lambda invocations

    # ========================================================================
    # Invitation Token Validation
    # ========================================================================

    def validate_invitation_token(self, token: str) -> dict | None:
        """
        Validate invitation token and return invitation details.

        Checks:
        - Token exists in database
        - Invitation is still pending
        - Not expired (7-day window)

        Args:
            token: Invitation token from email link

        Returns:
            Invitation details if valid, None otherwise
        """
        try:
            # Look up invitation by token
            invitation = self.invitation_repo.get_by_token(token)

            if not invitation:
                logger.warning(f"Invalid invitation token: {token[:10]}...")
                return None

            # Check if already accepted
            if invitation.status != "pending":
                logger.warning(
                    f"Invitation already {invitation.status}: {invitation.invitation_id}",
                    extra={"invitation_id": invitation.invitation_id, "status": invitation.status},
                )
                return None

            # Check expiration
            now = datetime.now(UTC)
            expires_at = datetime.fromisoformat(invitation.expires_at.replace("Z", "+00:00"))

            if now > expires_at:
                logger.warning(
                    f"Invitation expired: {invitation.invitation_id}",
                    extra={
                        "invitation_id": invitation.invitation_id,
                        "expires_at": invitation.expires_at,
                    },
                )
                # Update status to expired
                self.invitation_repo.mark_expired(invitation.company_id, invitation.invitation_id)
                return None

            # Valid invitation
            logger.info(
                f"Valid invitation token: {invitation.invitation_id}",
                extra={
                    "invitation_id": invitation.invitation_id,
                    "email": invitation.email,
                    "role": invitation.role,
                },
            )

            return {
                "invitation_id": invitation.invitation_id,
                "company_id": invitation.company_id,
                "email": invitation.email,
                "role": invitation.role,
                "environment_access": invitation.environment_access,
                "invited_by": invitation.invited_by,
                "expires_at": invitation.expires_at,
            }

        except Exception as e:
            logger.error(f"Failed to validate invitation token: {e}", exc_info=True)
            return None

    def accept_invitation(self, invitation_id: str, company_id: str, user_id: str) -> bool:
        """
        Mark invitation as accepted after user signs up.

        Called by Cognito post-confirmation trigger.

        Args:
            invitation_id: Invitation ID
            company_id: Company ID
            user_id: New user's Cognito user ID

        Returns:
            True if successful, False otherwise
        """
        try:
            # Mark invitation as accepted
            updated = self.invitation_repo.mark_accepted(
                company_id=company_id,
                invitation_id=invitation_id,
                accepted_at=datetime.now(UTC).isoformat(),
            )

            if updated:
                logger.info(
                    f"Invitation accepted: {invitation_id}",
                    extra={
                        "invitation_id": invitation_id,
                        "company_id": company_id,
                        "user_id": user_id,
                    },
                )

            return updated

        except Exception as e:
            logger.error(f"Failed to accept invitation: {e}", exc_info=True)
            return False

    # ========================================================================
    # Email Notifications
    # ========================================================================

    async def send_invitation_email(
        self,
        email: str,
        invitation_link: str,
        inviter_email: str,
        role: str,
        environment_access: list[str],
    ) -> bool:
        """
        Send invitation email via AWS SES.

        Delegates to email_service.send_invitation_email().

        Args:
            email: Recipient email address
            invitation_link: Link to accept invitation
            inviter_email: Who sent the invitation
            role: Role being assigned (admin/developer)
            environment_access: List of environments user will access

        Returns:
            True if sent successfully, False on error
        """
        try:
            message_id = _send_invitation_email(
                email=email,
                invitation_link=invitation_link,
                inviter_email=inviter_email,
                role=role,
                environment_access=environment_access,
            )
            logger.info(
                f"Invitation email sent to {email}",
                extra={
                    "email": email,
                    "inviter_email": inviter_email,
                    "message_id": message_id,
                },
            )
            return True
        except Exception as e:
            logger.error(f"Failed to send invitation email to {email}: {e}", exc_info=True)
            return False

    async def send_role_change_notification(
        self,
        email: str,
        old_role: str | None,
        new_role: str | None,
        old_environment_access: list[str] | None,
        new_environment_access: list[str] | None,
        changed_by_email: str,
    ) -> bool:
        """
        Send role/access change notification via AWS SES.

        Delegates to email_service.send_role_change_notification().

        Args:
            email: User email whose role/access changed
            old_role: Previous role (None if not changed)
            new_role: New role (None if not changed)
            old_environment_access: Previous environments (None if not changed)
            new_environment_access: New environments (None if not changed)
            changed_by_email: Admin who made the change

        Returns:
            True if sent successfully, False on error
        """
        try:
            message_id = _send_role_change_notification(
                email=email,
                old_role=old_role,
                new_role=new_role,
                old_environment_access=old_environment_access,
                new_environment_access=new_environment_access,
                changed_by_email=changed_by_email,
            )
            logger.info(
                f"Role change notification sent to {email}",
                extra={
                    "email": email,
                    "changed_by": changed_by_email,
                    "message_id": message_id,
                },
            )
            return True
        except Exception as e:
            logger.error(f"Failed to send role change notification to {email}: {e}", exc_info=True)
            return False
