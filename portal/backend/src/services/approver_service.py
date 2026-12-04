"""
Approver Service

Business logic for approver lifecycle management.
Checks company-level verified emails when creating approvers.
Microsoft Teams channel validation and normalization.

Key Features:
- Approver creation with validation
- Status transition management
- Channel verification coordination
- Policy assignment validation
- Soft delete with cascade handling
- Company-level email verification check
- Microsoft Teams channel support

"""

import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.approver import (
    Approver,
    ApproverStatus,
    ApproverType,
    ChannelStatus,
    ChannelType,
)
from portal.backend.src.repositories.approver_repository import ApproverRepository
from portal.backend.src.repositories.company_repo import CompanyRepository
from portal.backend.src.repositories.verified_email_repo import VerifiedEmailRepository

logger = logging.getLogger(__name__)
settings = get_portal_settings()

# Verification expires after 7 days
VERIFICATION_EXPIRY_DAYS = 7


class ApproverServiceError(Exception):
    """Base exception for ApproverService errors."""

    pass


class ApproverNotFoundError(ApproverServiceError):
    """Raised when approver is not found."""

    pass


class ApproverExistsError(ApproverServiceError):
    """Raised when approver already exists."""

    pass


class InvalidStatusTransitionError(ApproverServiceError):
    """Raised when status transition is not allowed."""

    pass


class ApproverInUseError(ApproverServiceError):
    """Raised when trying to delete an approver that's in use."""

    def __init__(self, message: str, policies: list[str] | None = None, pending_requests: int = 0):
        super().__init__(message)
        self.policies = policies or []
        self.pending_requests = pending_requests


class ApproverService:
    """
    Approver lifecycle management service.

    Handles approver CRUD operations, status transitions, and verification coordination.
    Checks company-level verified emails when creating approvers.
    """

    def __init__(self) -> None:
        self.repo = ApproverRepository()
        self.verified_email_repo = VerifiedEmailRepository()

    # ========================================================================
    # Approver CRUD Operations
    # ========================================================================

    def create_approver(
        self,
        company_id: str,
        approver_id: str,
        display_name: str,
        channels: list[dict[str, Any]],
        created_by: str,
        approver_type: ApproverType = ApproverType.PERSON,
        webhook_id: str | None = None,
        environment_id: str | None = None,
        auto_verify: bool = False,
    ) -> Approver:
        """
        Create a new approver in draft status (or verified if auto_verify=True).

        Args:
            company_id: Company ID
            approver_id: Unique approver ID (slug format)
            display_name: Human-readable name
            channels: List of notification channels (for person approvers)
            created_by: Email of admin creating the approver
            approver_type: 'person' (default) or 'system'
            webhook_id: Webhook ID (required for system approvers)
            environment_id: Phase 46 - Environment scope (for person approvers only;
                           system approvers inherit from webhook)
            auto_verify: If True, create approver with VERIFIED status (for promotion wizard)

        Returns:
            Created approver

        Raises:
            ApproverExistsError: If approver_id already exists
            ValueError: If validation fails
        """
        # Validate approver_id format
        self._validate_approver_id(approver_id)

        # Validate based on approver type
        if approver_type == ApproverType.SYSTEM:
            self._validate_system_approver(webhook_id, channels, company_id)
        else:
            # Validate channels for person approvers
            self._validate_channels(channels)

        # Check for duplicate - provide helpful message based on whether it's removed or active
        existing = self.repo.get_by_id(company_id, approver_id)
        if existing:
            if existing.status == ApproverStatus.REMOVED:
                raise ApproverExistsError(
                    f"The approver ID '{approver_id}' was previously used and removed. "
                    f"To preserve audit history, IDs cannot be reused. "
                    f"Please choose a different ID (e.g., '{approver_id}-2')."
                )
            else:
                raise ApproverExistsError(
                    f"An approver with ID '{approver_id}' already exists and is active. "
                    f"Please choose a different ID."
                )

        now = datetime.now(UTC).isoformat()

        # Handle system vs person approvers differently
        if approver_type == ApproverType.SYSTEM:
            # System approvers start as DRAFT, verified when webhook test passes
            # Exception: auto_verify=True (promotion wizard) sets VERIFIED immediately
            # Note: System approvers do NOT use environment_id - they inherit from webhook
            system_status = ApproverStatus.VERIFIED if auto_verify else ApproverStatus.DRAFT
            system_verified_at = now if auto_verify else None

            approver = Approver(
                approver_id=approver_id,
                company_id=company_id,
                display_name=display_name,
                approver_type=ApproverType.SYSTEM,
                webhook_id=webhook_id,
                status=system_status,
                channels=[],  # System approvers have no channels
                created_at=now,
                created_by=created_by,
                environment_id=environment_id,  # Inherited from webhook by API layer
                verified_at=system_verified_at,
            )
        else:
            # Person approver - existing logic
            # Get company's Slack workspace ID for validation
            company_repo = CompanyRepository()
            company = company_repo.get(company_id)
            slack_workspace_id = company.slack_workspace_id if company else None

            # Normalize and validate channels (Slack channels are validated via Gateway)
            # Pass company_id to check for already-verified emails
            normalized_channels = self._normalize_channels(channels, slack_workspace_id, company_id)

            # Determine initial status based on channel verification
            # If all channels are verified (Slack-only), set status to VERIFIED
            # If any channel is pending (has email), set status to DRAFT
            # Exception: auto_verify=True (promotion wizard) overrides and sets VERIFIED
            all_channels_verified = all(
                ch.get("status") == ChannelStatus.VERIFIED.value
                for ch in normalized_channels
            )

            if auto_verify:
                # Promotion wizard: Set VERIFIED regardless of channel status
                initial_status = ApproverStatus.VERIFIED
                verified_at = now
            else:
                # Normal flow: Check channel verification
                initial_status = ApproverStatus.VERIFIED if all_channels_verified else ApproverStatus.DRAFT
                verified_at = now if all_channels_verified else None

            approver = Approver(
                approver_id=approver_id,
                company_id=company_id,
                display_name=display_name,
                approver_type=ApproverType.PERSON,
                status=initial_status,
                channels=normalized_channels,
                created_at=now,
                created_by=created_by,
                verified_at=verified_at,
                environment_id=environment_id,  # Environment scope
            )

        created = self.repo.create(approver)

        logger.info(
            f"Created approver {approver_id}",
            extra={
                "company_id": company_id,
                "approver_id": approver_id,
                "approver_type": approver_type.value,
                "channel_count": len(approver.channels),
                "webhook_id": webhook_id,
                "created_by": created_by,
                "status": approver.status.value,
            },
        )

        return created

    def get_approver(self, company_id: str, approver_id: str) -> Approver:
        """
        Get approver by ID.

        Args:
            company_id: Company ID
            approver_id: Approver ID

        Returns:
            Approver

        Raises:
            ApproverNotFoundError: If approver not found
        """
        approver = self.repo.get_by_id(company_id, approver_id)
        if not approver:
            raise ApproverNotFoundError(f"Approver '{approver_id}' not found")
        return approver

    def list_approvers(
        self,
        company_id: str,
        status: ApproverStatus | None = None,
        include_removed: bool = False,
    ) -> list[Approver]:
        """
        List approvers for a company.

        Args:
            company_id: Company ID
            status: Optional status filter
            include_removed: Include soft-deleted approvers

        Returns:
            List of approvers
        """
        return self.repo.list_by_company(company_id, status, include_removed)

    def list_verified_approvers(self, company_id: str) -> list[Approver]:
        """
        List only verified approvers (for policy assignment).

        Args:
            company_id: Company ID

        Returns:
            List of verified approvers
        """
        return self.repo.list_verified(company_id)

    def update_approver(
        self,
        company_id: str,
        approver_id: str,
        display_name: str | None = None,
        channels: list[dict[str, Any]] | None = None,
        webhook_id: str | None = None,
        linked_approver_id: str | None = None,
        environment_id: str | None = None,
    ) -> Approver:
        """
        Update an approver.

        Only draft and verified approvers can be edited.
        Changing channels on a verified approver requires re-verification.

        Args:
            company_id: Company ID
            approver_id: Approver ID
            display_name: New display name (optional)
            channels: New channels (optional, triggers re-verification if changed)
            webhook_id: New webhook ID (for system approvers only)
            linked_approver_id: Phase 46 - ID of linked approver (for promotion tracking)
            environment_id: Phase 46 - Environment scope (for person approvers only)

        Returns:
            Updated approver

        Raises:
            ApproverNotFoundError: If approver not found
            InvalidStatusTransitionError: If approver cannot be edited
        """
        approver = self.get_approver(company_id, approver_id)

        if not approver.can_edit():
            raise InvalidStatusTransitionError(
                f"Cannot edit approver in status '{approver.status.value}'. "
                f"Only draft or verified approvers can be edited."
            )

        # Track if channels/webhook changed (requires re-verification)
        channels_changed = False
        webhook_changed = False

        if display_name:
            approver.display_name = display_name

        # Handle webhook_id update for system approvers
        if webhook_id is not None:
            if not approver.is_system():
                raise ValueError(
                    "Cannot set webhook_id on a person approver. "
                    "Only system approvers can have a webhook."
                )
            if approver.webhook_id != webhook_id:
                webhook_changed = True
                approver.webhook_id = webhook_id

        if channels is not None:
            self._validate_channels(channels)
            # Pass company_id to check for already-verified emails
            normalized_channels = self._normalize_channels(channels, company_id=company_id)

            # Preserve verified status from existing channels by matching identity (not index)
            # This handles reordering, adding, and removing channels correctly
            self._preserve_channel_verification(approver.channels, normalized_channels)

            # Check if any NEW unverified channels were added (requires re-verification)
            # Note: Removing a channel or reordering should NOT trigger re-verification
            channels_changed = self._has_new_unverified_channels(approver.channels, normalized_channels)

            approver.channels = normalized_channels

        # Update linked_approver_id (for promotion tracking)
        if linked_approver_id is not None:
            approver.linked_approver_id = linked_approver_id

        # Update environment_id (for person approvers only)
        if environment_id is not None:
            if approver.is_system():
                logger.warning(
                    f"Ignoring environment_id update for system approver {approver_id} - "
                    "system approvers inherit environment from their webhook"
                )
            else:
                approver.environment_id = environment_id

        approver.updated_at = datetime.now(UTC).isoformat()

        # If channels/webhook changed on verified approver, check if re-verification needed
        if (channels_changed or webhook_changed) and approver.status == ApproverStatus.VERIFIED:
            # Only reset to draft if there are unverified channels remaining
            # If all remaining channels are verified (e.g., only removed a channel), stay verified
            if not approver.all_channels_verified():
                approver.status = ApproverStatus.DRAFT
                approver.verified_at = None
                approver.verification_sent_at = None
                approver.verification_expires_at = None
                change_type = "webhook" if webhook_changed else "channel"
                logger.info(
                    f"Approver {approver_id} reset to draft due to {change_type} changes (unverified channels)",
                    extra={"company_id": company_id, "approver_id": approver_id},
                )
            else:
                logger.info(
                    f"Approver {approver_id} remains verified after channel changes (all channels verified)",
                    extra={"company_id": company_id, "approver_id": approver_id},
                )

        updated = self.repo.update(approver)

        logger.info(
            f"Updated approver {approver_id}",
            extra={
                "company_id": company_id,
                "approver_id": approver_id,
                "channels_changed": channels_changed,
                "webhook_changed": webhook_changed,
            },
        )

        return updated

    # ========================================================================
    # Verification Flow
    # ========================================================================

    def initiate_verification(self, company_id: str, approver_id: str) -> Approver:
        """
        Initiate verification for an approver.

        Transitions: draft → pending_verify, expired → pending_verify

        Args:
            company_id: Company ID
            approver_id: Approver ID

        Returns:
            Updated approver with pending_verify status

        Raises:
            ApproverNotFoundError: If approver not found
            InvalidStatusTransitionError: If verification cannot be initiated
        """
        approver = self.get_approver(company_id, approver_id)

        if not approver.can_send_verification():
            # Check if it's a cooldown issue
            minutes_remaining = approver.minutes_until_resend()
            if minutes_remaining > 0:
                raise InvalidStatusTransitionError(
                    f"Please wait {minutes_remaining} minute(s) before resending verification."
                )
            raise InvalidStatusTransitionError(
                f"Cannot send verification for approver in status '{approver.status.value}'. "
                f"Only draft, pending, or expired approvers can receive verification."
            )

        now = datetime.now(UTC)
        expires_at = now + timedelta(days=VERIFICATION_EXPIRY_DAYS)

        # Generate verification tokens for email channels
        channels_with_tokens = []
        for channel in approver.channels:
            channel_copy = dict(channel)
            channel_copy["status"] = ChannelStatus.PENDING.value
            channel_copy["verified_at"] = None

            # Generate token for email channels
            if channel.get("type") == ChannelType.EMAIL.value:
                channel_copy["verification_token"] = secrets.token_urlsafe(32)

            channels_with_tokens.append(channel_copy)

        # Update approver status
        updated = self.repo.update_status(
            company_id=company_id,
            approver_id=approver_id,
            new_status=ApproverStatus.PENDING_VERIFY,
            verification_sent_at=now.isoformat(),
            verification_expires_at=expires_at.isoformat(),
        )

        # Update channels with tokens
        updated.channels = channels_with_tokens
        self.repo.update(updated)

        logger.info(
            f"Initiated verification for approver {approver_id}",
            extra={
                "company_id": company_id,
                "approver_id": approver_id,
                "expires_at": expires_at.isoformat(),
            },
        )

        return updated

    def verify_channel(
        self,
        company_id: str,
        approver_id: str,
        channel_index: int,
    ) -> Approver:
        """
        Mark a channel as verified.

        If all channels are verified, transitions approver to verified status.

        Args:
            company_id: Company ID
            approver_id: Approver ID
            channel_index: Index of channel in channels array

        Returns:
            Updated approver

        Raises:
            ApproverNotFoundError: If approver not found
            InvalidStatusTransitionError: If approver is not pending verification
        """
        approver = self.get_approver(company_id, approver_id)

        if approver.status != ApproverStatus.PENDING_VERIFY:
            raise InvalidStatusTransitionError(
                f"Cannot verify channel for approver in status '{approver.status.value}'. "
                f"Approver must be in pending_verify status."
            )

        if channel_index < 0 or channel_index >= len(approver.channels):
            raise ValueError(f"Invalid channel index: {channel_index}")

        now = datetime.now(UTC).isoformat()

        # Update channel status
        updated = self.repo.update_channel_status(
            company_id=company_id,
            approver_id=approver_id,
            channel_index=channel_index,
            new_status=ChannelStatus.VERIFIED.value,
            verified_at=now,
        )

        logger.info(
            f"Verified channel {channel_index} for approver {approver_id}",
            extra={
                "company_id": company_id,
                "approver_id": approver_id,
                "channel_index": channel_index,
            },
        )

        # Check if all channels are now verified
        if updated.all_channels_verified():
            updated = self.repo.update_status(
                company_id=company_id,
                approver_id=approver_id,
                new_status=ApproverStatus.VERIFIED,
                verified_at=now,
            )
            logger.info(
                f"Approver {approver_id} is now fully verified",
                extra={"company_id": company_id, "approver_id": approver_id},
            )

        return updated

    def decline_verification(self, company_id: str, approver_id: str) -> Approver:
        """
        Mark approver as declined (approver explicitly refused).

        Args:
            company_id: Company ID
            approver_id: Approver ID

        Returns:
            Updated approver with declined status

        Raises:
            ApproverNotFoundError: If approver not found
            InvalidStatusTransitionError: If approver is not pending verification
        """
        approver = self.get_approver(company_id, approver_id)

        if approver.status != ApproverStatus.PENDING_VERIFY:
            raise InvalidStatusTransitionError(
                f"Cannot decline approver in status '{approver.status.value}'. "
                f"Approver must be in pending_verify status."
            )

        updated = self.repo.update_status(
            company_id=company_id,
            approver_id=approver_id,
            new_status=ApproverStatus.DECLINED,
        )

        logger.info(
            f"Approver {approver_id} declined verification",
            extra={"company_id": company_id, "approver_id": approver_id},
        )

        return updated

    def expire_verification(self, company_id: str, approver_id: str) -> Approver:
        """
        Mark approver verification as expired.

        Called by scheduled job when verification_expires_at has passed.

        Args:
            company_id: Company ID
            approver_id: Approver ID

        Returns:
            Updated approver with expired status
        """
        approver = self.get_approver(company_id, approver_id)

        if approver.status != ApproverStatus.PENDING_VERIFY:
            raise InvalidStatusTransitionError(
                f"Cannot expire approver in status '{approver.status.value}'. "
                f"Approver must be in pending_verify status."
            )

        updated = self.repo.update_status(
            company_id=company_id,
            approver_id=approver_id,
            new_status=ApproverStatus.EXPIRED,
        )

        logger.info(
            f"Approver {approver_id} verification expired",
            extra={"company_id": company_id, "approver_id": approver_id},
        )

        return updated

    def revoke_verification(self, company_id: str, approver_id: str) -> Approver:
        """
        Revoke a pending verification (admin action).

        Resets approver back to draft status, clearing verification data.
        Use case: verification sent to wrong person, need to cancel and re-send.

        Args:
            company_id: Company ID
            approver_id: Approver ID

        Returns:
            Updated approver with draft status

        Raises:
            ApproverNotFoundError: If approver not found
            InvalidStatusTransitionError: If approver is not pending verification
        """
        approver = self.get_approver(company_id, approver_id)

        if approver.status != ApproverStatus.PENDING_VERIFY:
            raise InvalidStatusTransitionError(
                f"Cannot revoke verification for approver in status '{approver.status.value}'. "
                f"Only pending_verify approvers can be revoked."
            )

        # Reset channels to pending status
        reset_channels = []
        for channel in approver.channels:
            channel_copy = dict(channel)
            channel_copy["status"] = ChannelStatus.PENDING.value
            channel_copy["verified_at"] = None
            channel_copy.pop("verification_token", None)
            reset_channels.append(channel_copy)

        # Update status back to draft
        updated = self.repo.update_status(
            company_id=company_id,
            approver_id=approver_id,
            new_status=ApproverStatus.DRAFT,
            verification_sent_at=None,
            verification_expires_at=None,
        )

        # Update channels
        updated.channels = reset_channels
        self.repo.update(updated)

        logger.info(
            f"Revoked verification for approver {approver_id}",
            extra={"company_id": company_id, "approver_id": approver_id},
        )

        return updated

    def resend_verification(self, company_id: str, approver_id: str) -> Approver:
        """
        Resend verification for an expired approver.

        Args:
            company_id: Company ID
            approver_id: Approver ID

        Returns:
            Updated approver with new pending_verify status
        """
        return self.initiate_verification(company_id, approver_id)

    # ========================================================================
    # Removal Flow
    # ========================================================================

    def check_removal_impact(
        self, company_id: str, approver_id: str
    ) -> dict[str, Any]:
        """
        Check the impact of removing an approver.

        Returns information about:
        - Policies that reference this approver
        - Pending requests assigned to this approver

        Args:
            company_id: Company ID
            approver_id: Approver ID

        Returns:
            Impact assessment dict with 'policies' and 'pending_requests'
        """
        # Check approver exists
        self.get_approver(company_id, approver_id)

        # TODO: Query policies that reference this approver
        # This would query the Gateway table for policies
        affected_policies: list[str] = []

        # TODO: Query pending requests assigned to this approver
        # This would query the Gateway table for pending requests
        pending_requests_count = 0

        return {
            "approver_id": approver_id,
            "affected_policies": affected_policies,
            "pending_requests_count": pending_requests_count,
            "can_remove": True,  # Always allow removal, but with warnings
        }

    def remove_approver(
        self,
        company_id: str,
        approver_id: str,
        removed_by: str,
        removal_reason: str | None = None,
        force: bool = False,
    ) -> Approver:
        """
        Soft delete an approver.

        Args:
            company_id: Company ID
            approver_id: Approver ID
            removed_by: Email of admin removing the approver
            removal_reason: Optional reason
            force: Skip impact check and force removal

        Returns:
            Updated approver with removed status

        Raises:
            ApproverNotFoundError: If approver not found
            ApproverInUseError: If approver is in use and force=False
        """
        approver = self.get_approver(company_id, approver_id)

        if approver.status == ApproverStatus.REMOVED:
            raise InvalidStatusTransitionError("Approver is already removed")

        # Check impact unless forced
        if not force:
            impact = self.check_removal_impact(company_id, approver_id)
            if impact["affected_policies"] or impact["pending_requests_count"] > 0:
                raise ApproverInUseError(
                    f"Approver '{approver_id}' is referenced by policies or has pending requests",
                    policies=impact["affected_policies"],
                    pending_requests=impact["pending_requests_count"],
                )

        updated = self.repo.soft_delete(
            company_id=company_id,
            approver_id=approver_id,
            removed_by=removed_by,
            removal_reason=removal_reason,
        )

        logger.info(
            f"Removed approver {approver_id}",
            extra={
                "company_id": company_id,
                "approver_id": approver_id,
                "removed_by": removed_by,
                "removal_reason": removal_reason,
            },
        )

        return updated

    # ========================================================================
    # Validation Helpers
    # ========================================================================

    def _validate_approver_id(self, approver_id: str) -> None:
        """Validate approver_id format."""
        import re

        if not approver_id:
            raise ValueError("Please enter an Approver ID")

        if len(approver_id) > 50:
            raise ValueError("Approver ID must be 50 characters or less")

        if not re.match(r"^[a-z0-9][a-z0-9-]*[a-z0-9]$|^[a-z0-9]$", approver_id):
            raise ValueError(
                f"Invalid Approver ID '{approver_id}'. "
                f"Use lowercase letters, numbers, and hyphens only (e.g., 'john-smith', 'finance-team'). "
                f"Cannot start or end with a hyphen."
            )

    def _validate_channels(self, channels: list[dict[str, Any]]) -> None:
        """Validate channels configuration."""
        if not channels:
            raise ValueError("Please add at least one notification channel (email or Slack)")

        for i, channel in enumerate(channels):
            channel_type = channel.get("type")
            channel_num = i + 1  # 1-based for user display

            if channel_type == ChannelType.EMAIL.value:
                email = channel.get("email", "").strip()
                if not email:
                    raise ValueError(
                        f"Email channel #{channel_num}: Please enter an email address, "
                        f"or change the channel type if you meant to add a Slack channel."
                    )
                if "@" not in email or "." not in email.split("@")[-1]:
                    raise ValueError(
                        f"Email channel #{channel_num}: '{email}' is not a valid email address. "
                        f"Please enter a valid email (e.g., approver@company.com)."
                    )

            elif channel_type == ChannelType.SLACK_USER.value:
                slack_user_id = channel.get("slackUserId") or channel.get("slack_user_id")
                slack_workspace_id = channel.get("slackWorkspaceId") or channel.get("slack_workspace_id")

                if not slack_user_id:
                    raise ValueError(
                        f"Slack DM channel #{channel_num}: Please enter a Slack user ID, "
                        f"or change the channel type if you meant to add an email."
                    )
                if not slack_user_id.startswith("U"):
                    raise ValueError(
                        f"Slack DM channel #{channel_num}: '{slack_user_id}' is not a valid Slack user ID. "
                        f"Slack user IDs start with 'U' (e.g., U0123456789). "
                        f"Find it in Slack: click the user's profile → More → Copy member ID."
                    )
                if not slack_workspace_id:
                    raise ValueError(
                        f"Slack DM channel #{channel_num}: Your company's Slack workspace is not configured. "
                        f"Please go to Settings → Company to configure Slack first."
                    )
                if not slack_workspace_id.startswith("T"):
                    raise ValueError(
                        f"Slack DM channel #{channel_num}: Invalid workspace configuration. "
                        f"Please go to Settings → Company to reconfigure Slack."
                    )

            elif channel_type == ChannelType.SLACK_CHANNEL.value:
                slack_channel_id = channel.get("slackChannelId") or channel.get("slack_channel_id")
                slack_workspace_id = channel.get("slackWorkspaceId") or channel.get("slack_workspace_id")

                if not slack_channel_id:
                    raise ValueError(
                        f"Slack channel #{channel_num}: Please enter a Slack channel ID, "
                        f"or change the channel type if you meant to add an email."
                    )
                if not slack_channel_id.startswith("C"):
                    raise ValueError(
                        f"Slack channel #{channel_num}: '{slack_channel_id}' is not a valid Slack channel ID. "
                        f"Slack channel IDs start with 'C' (e.g., C0123456789). "
                        f"Find it in Slack: right-click the channel → View channel details → scroll to bottom."
                    )
                if not slack_workspace_id:
                    raise ValueError(
                        f"Slack channel #{channel_num}: Your company's Slack workspace is not configured. "
                        f"Please go to Settings → Company to configure Slack first."
                    )
                if not slack_workspace_id.startswith("T"):
                    raise ValueError(
                        f"Slack channel #{channel_num}: Invalid workspace configuration. "
                        f"Please go to Settings → Company to reconfigure Slack."
                    )

            # Microsoft Teams channels
            elif channel_type == ChannelType.TEAMS_USER.value:
                teams_user_id = channel.get("teamsUserId") or channel.get("teams_user_id")
                teams_tenant_id = channel.get("teamsTenantId") or channel.get("teams_tenant_id")

                if not teams_user_id:
                    raise ValueError(
                        f"Teams DM channel #{channel_num}: Please enter a Teams user ID or email, "
                        f"or change the channel type if you meant to add an email."
                    )
                if not teams_tenant_id:
                    raise ValueError(
                        f"Teams DM channel #{channel_num}: Your company's Microsoft Teams tenant is not configured. "
                        f"Please go to Settings → Company to configure Microsoft Teams first."
                    )

            elif channel_type == ChannelType.TEAMS_CHANNEL.value:
                teams_channel_id = channel.get("teamsChannelId") or channel.get("teams_channel_id")
                teams_tenant_id = channel.get("teamsTenantId") or channel.get("teams_tenant_id")

                if not teams_channel_id:
                    raise ValueError(
                        f"Teams channel #{channel_num}: Please enter a Teams channel ID, "
                        f"or change the channel type if you meant to add an email."
                    )
                if not teams_channel_id.startswith("19:"):
                    raise ValueError(
                        f"Teams channel #{channel_num}: '{teams_channel_id}' is not a valid Teams channel ID. "
                        f"Teams channel IDs start with '19:' (e.g., 19:xxxxx@thread.tacv2)."
                    )
                if not teams_tenant_id:
                    raise ValueError(
                        f"Teams channel #{channel_num}: Your company's Microsoft Teams tenant is not configured. "
                        f"Please go to Settings → Company to configure Microsoft Teams first."
                    )

            else:
                raise ValueError(
                    f"Channel #{channel_num}: Unknown channel type. Please select Email, Slack DM, Slack Channel, Teams DM, or Teams Channel."
                )

    def _validate_system_approver(
        self, webhook_id: str | None, channels: list[dict[str, Any]], company_id: str
    ) -> None:
        """
        Validate system approver configuration.

        System approvers must have a webhook_id and cannot have channels.

        Args:
            webhook_id: The webhook ID to reference
            channels: Must be empty for system approvers
            company_id: Company ID for webhook validation

        Raises:
            ValueError: If validation fails
        """
        if not webhook_id:
            raise ValueError(
                "System approvers require a webhook. Please select a webhook or choose 'Person' type instead."
            )

        if channels and len(channels) > 0:
            raise ValueError(
                "System approvers cannot have notification channels. "
                "The webhook will receive notifications instead of email/Slack. "
                "Remove the channels or choose 'Person' type instead."
            )

        # Validate webhook exists and belongs to company
        # Import here to avoid circular import
        from portal.backend.src.repositories.webhook_repository import WebhookRepository
        webhook_repo = WebhookRepository()

        # Note: Webhooks are stored per-project, but we validate at company level
        # The webhook_id format is just the ID, we need to check it exists
        # For now, we just validate the format - full validation happens at runtime
        if not webhook_id.startswith("webhook_"):
            raise ValueError(
                f"Invalid webhook ID format: '{webhook_id}'. "
                f"Webhook IDs should start with 'webhook_'."
            )

    def _normalize_channels(
        self,
        channels: list[dict[str, Any]],
        slack_workspace_id: str | None = None,
        company_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Normalize channels to consistent format.

        - Email channels: Auto-verified if email already in company verified list
        - Email channels: Start as PENDING if not already verified
        - Slack channels are validated via Gateway API and auto-verified with display name

        Args:
            channels: Raw channel data from request
            slack_workspace_id: Company's Slack workspace ID (for validation)
            company_id: Company ID for checking verified emails
        """
        normalized = []
        now = datetime.now(UTC).isoformat()

        for channel in channels:
            channel_type = channel.get("type")

            # Preserve isPrimary flag if set
            is_primary = channel.get("isPrimary", channel.get("is_primary", False))

            if channel_type == ChannelType.EMAIL.value:
                email = channel["email"].lower().strip()

                # Check if email is already verified at company level
                email_already_verified = False
                if company_id:
                    try:
                        email_already_verified = self.verified_email_repo.is_verified(company_id, email)
                        if email_already_verified:
                            logger.info(
                                f"Email {email} is already verified for company {company_id}, auto-verifying channel",
                            )
                            # Increment usage count
                            self.verified_email_repo.increment_usage(company_id, email)
                    except Exception as e:
                        logger.warning(f"Failed to check verified email status: {e}")

                channel_dict = {
                    "type": ChannelType.EMAIL.value,
                    "email": email,
                    "status": ChannelStatus.VERIFIED.value if email_already_verified else ChannelStatus.PENDING.value,
                    "verified_at": now if email_already_verified else None,
                }
                if is_primary:
                    channel_dict["isPrimary"] = True
                normalized.append(channel_dict)

            elif channel_type == ChannelType.SLACK_USER.value:
                slack_user_id = channel.get("slackUserId") or channel.get("slack_user_id")
                workspace_id = channel.get("slackWorkspaceId") or channel.get("slack_workspace_id") or slack_workspace_id

                # Validate Slack ID and get display name from Gateway
                validation = self._validate_slack_id(slack_user_id, workspace_id)

                channel_dict = {
                    "type": ChannelType.SLACK_USER.value,
                    "slack_user_id": slack_user_id,
                    "slack_workspace_id": workspace_id,
                    "slack_display_name": validation.get("display_name"),
                    "slack_handle": validation.get("handle"),
                    "status": ChannelStatus.VERIFIED.value,
                    "verified_at": now,
                }
                if is_primary:
                    channel_dict["isPrimary"] = True
                normalized.append(channel_dict)

            elif channel_type == ChannelType.SLACK_CHANNEL.value:
                slack_channel_id = channel.get("slackChannelId") or channel.get("slack_channel_id")
                workspace_id = channel.get("slackWorkspaceId") or channel.get("slack_workspace_id") or slack_workspace_id

                # Validate Slack ID and get display name from Gateway
                validation = self._validate_slack_id(slack_channel_id, workspace_id)

                channel_dict = {
                    "type": ChannelType.SLACK_CHANNEL.value,
                    "slack_channel_id": slack_channel_id,
                    "slack_workspace_id": workspace_id,
                    "slack_display_name": validation.get("display_name"),
                    "slack_handle": validation.get("handle"),
                    "status": ChannelStatus.VERIFIED.value,
                    "verified_at": now,
                }
                if is_primary:
                    channel_dict["isPrimary"] = True
                normalized.append(channel_dict)

            # Microsoft Teams channels (auto-verified like Slack)
            elif channel_type == ChannelType.TEAMS_USER.value:
                teams_user_id = channel.get("teamsUserId") or channel.get("teams_user_id")
                teams_tenant_id = channel.get("teamsTenantId") or channel.get("teams_tenant_id")

                channel_dict = {
                    "type": ChannelType.TEAMS_USER.value,
                    "teams_user_id": teams_user_id,
                    "teams_tenant_id": teams_tenant_id,
                    # Teams channels are auto-verified when tenant is configured
                    "status": ChannelStatus.VERIFIED.value,
                    "verified_at": now,
                }
                if is_primary:
                    channel_dict["isPrimary"] = True
                normalized.append(channel_dict)

            elif channel_type == ChannelType.TEAMS_CHANNEL.value:
                teams_channel_id = channel.get("teamsChannelId") or channel.get("teams_channel_id")
                teams_tenant_id = channel.get("teamsTenantId") or channel.get("teams_tenant_id")
                teams_team_id = channel.get("teamsTeamId") or channel.get("teams_team_id")

                channel_dict = {
                    "type": ChannelType.TEAMS_CHANNEL.value,
                    "teams_channel_id": teams_channel_id,
                    "teams_tenant_id": teams_tenant_id,
                    # Teams channels are auto-verified when tenant is configured
                    "status": ChannelStatus.VERIFIED.value,
                    "verified_at": now,
                }
                if teams_team_id:
                    channel_dict["teams_team_id"] = teams_team_id
                if is_primary:
                    channel_dict["isPrimary"] = True
                normalized.append(channel_dict)

        return normalized

    def _validate_slack_id(self, slack_id: str, workspace_id: str) -> dict[str, Any]:
        """
        Validate Slack ID via Gateway API and return display name.

        Args:
            slack_id: Slack user ID (U...) or channel ID (C...)
            workspace_id: Slack workspace ID (T...)

        Returns:
            Dict with display_name and handle if valid

        Raises:
            ValueError: If Slack ID is invalid
        """
        import httpx
        from portal.backend.src.config import get_portal_settings
        settings = get_portal_settings()

        try:
            with httpx.Client(timeout=10.0) as client:
                gateway_url = f"{settings.gateway_api_url}/v1/slack/validate"

                headers = {}
                if settings.gateway_api_key:
                    headers["X-API-Key"] = settings.gateway_api_key

                response = client.post(
                    gateway_url,
                    json={
                        "slackId": slack_id,
                        "workspaceId": workspace_id,
                    },
                    headers=headers,
                )

                if response.status_code == 200:
                    data = response.json()
                    if data.get("valid"):
                        return {
                            "display_name": data.get("displayName"),
                            "handle": data.get("handle"),
                        }
                    else:
                        # Slack API returned invalid
                        error = data.get("error", "Invalid Slack ID")
                        raise ValueError(f"Slack validation failed: {error}")
                else:
                    logger.error(
                        f"Gateway Slack validation returned {response.status_code}",
                        extra={"slack_id": slack_id, "status_code": response.status_code},
                    )
                    raise ValueError("Failed to validate Slack ID. Please try again.")

        except httpx.TimeoutException:
            logger.error("Gateway Slack validation timed out", extra={"slack_id": slack_id})
            raise ValueError("Slack validation timed out. Please try again.")
        except httpx.RequestError as e:
            logger.error(f"Gateway connection error: {e}", extra={"slack_id": slack_id})
            raise ValueError("Could not connect to validation service. Please try again.")

    def _get_channel_identity(self, channel: dict[str, Any]) -> str:
        """Get a unique identity key for a channel (for matching across updates)."""
        channel_type = channel.get("type")

        if channel_type == ChannelType.EMAIL.value:
            return f"email:{channel.get('email', '').lower()}"
        elif channel_type == ChannelType.SLACK_USER.value:
            return f"slack_user:{channel.get('slack_user_id')}"
        elif channel_type == ChannelType.SLACK_CHANNEL.value:
            return f"slack_channel:{channel.get('slack_channel_id')}"
        # Microsoft Teams channels
        elif channel_type == ChannelType.TEAMS_USER.value:
            return f"teams_user:{channel.get('teams_user_id')}"
        elif channel_type == ChannelType.TEAMS_CHANNEL.value:
            return f"teams_channel:{channel.get('teams_channel_id')}"
        else:
            return f"unknown:{channel}"

    def _preserve_channel_verification(
        self,
        old_channels: list[dict[str, Any]],
        new_channels: list[dict[str, Any]],
    ) -> None:
        """
        Preserve verified status from old channels to matching new channels.

        Matches by channel identity (email address, slack ID) not by index position.
        This ensures reordering or removing channels doesn't lose verification status.
        """
        # Build lookup of old channels by identity
        old_by_identity: dict[str, dict[str, Any]] = {}
        for old_ch in old_channels:
            identity = self._get_channel_identity(old_ch)
            old_by_identity[identity] = old_ch

        # Update new channels with preserved verification from matching old channels
        for new_ch in new_channels:
            identity = self._get_channel_identity(new_ch)
            if identity in old_by_identity:
                old_ch = old_by_identity[identity]
                # Preserve verification status if it was verified
                if old_ch.get("status") == ChannelStatus.VERIFIED.value:
                    new_ch["status"] = ChannelStatus.VERIFIED.value
                    new_ch["verified_at"] = old_ch.get("verified_at")

    def _has_new_unverified_channels(
        self,
        old_channels: list[dict[str, Any]],
        new_channels: list[dict[str, Any]],
    ) -> bool:
        """
        Check if new channels contain unverified channels that weren't in old channels.

        Returns True only if:
        - A completely new channel was added AND it's unverified (email)

        Returns False if:
        - Only verified channels were added (Slack)
        - Channels were removed
        - Channels were reordered
        - Existing channels were modified (but same identity)
        """
        # Build set of old channel identities
        old_identities = {self._get_channel_identity(ch) for ch in old_channels}

        # Check if any new unverified channels were added
        for new_ch in new_channels:
            identity = self._get_channel_identity(new_ch)
            # Is this a new channel (not in old)?
            if identity not in old_identities:
                # Is it unverified?
                if new_ch.get("status") != ChannelStatus.VERIFIED.value:
                    return True

        return False

    def _single_channel_differs(self, old: dict[str, Any], new: dict[str, Any]) -> bool:
        """Check if a single channel's identity has changed (ignoring status/timestamps/isPrimary)."""
        if old.get("type") != new.get("type"):
            return True

        if old.get("type") == ChannelType.EMAIL.value:
            if old.get("email", "").lower() != new.get("email", "").lower():
                return True

        elif old.get("type") == ChannelType.SLACK_USER.value:
            if (
                old.get("slack_user_id") != new.get("slack_user_id")
                or old.get("slack_workspace_id") != new.get("slack_workspace_id")
            ):
                return True

        elif old.get("type") == ChannelType.SLACK_CHANNEL.value:
            if (
                old.get("slack_channel_id") != new.get("slack_channel_id")
                or old.get("slack_workspace_id") != new.get("slack_workspace_id")
            ):
                return True

        # Microsoft Teams channels
        elif old.get("type") == ChannelType.TEAMS_USER.value:
            if (
                old.get("teams_user_id") != new.get("teams_user_id")
                or old.get("teams_tenant_id") != new.get("teams_tenant_id")
            ):
                return True

        elif old.get("type") == ChannelType.TEAMS_CHANNEL.value:
            if (
                old.get("teams_channel_id") != new.get("teams_channel_id")
                or old.get("teams_tenant_id") != new.get("teams_tenant_id")
            ):
                return True

        return False

    def _channels_differ(
        self, old_channels: list[dict[str, Any]], new_channels: list[dict[str, Any]]
    ) -> bool:
        """Check if channels have changed (ignoring status/timestamps/isPrimary)."""
        if len(old_channels) != len(new_channels):
            return True

        for old, new in zip(old_channels, new_channels):
            if self._single_channel_differs(old, new):
                return True

        return False


# Singleton instance
_approver_service: ApproverService | None = None


def get_approver_service() -> ApproverService:
    """Get singleton ApproverService instance."""
    global _approver_service
    if _approver_service is None:
        _approver_service = ApproverService()
    return _approver_service
