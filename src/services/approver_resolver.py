"""
Approver Resolver Service

Resolve approvers from Portal's Approver Directory.

Reads approver configurations from Portal's DynamoDB table to get
notification channels (email, Slack user, Slack channel) for each approver.

Gateway reads Portal's Approver Directory for approver resolution.

DynamoDB Schema (Portal table):
- PK: COMPANY#{company_id}
- SK: APPROVER#{approver_id}

Channel Types:
- email: { type: "email", email: "user@example.com", status: "verified" }
- slack_user: { type: "slack_user", slackUserId: "U123", slackWorkspaceId: "T456", status: "verified" }
- slack_channel: { type: "slack_channel", slackChannelId: "C789", slackWorkspaceId: "T456", status: "verified" }
"""

import logging
from dataclasses import dataclass, field
from typing import Any

import boto3
from botocore.exceptions import ClientError

from src.utils.config import get_settings

logger = logging.getLogger(__name__)


@dataclass
class ApproverChannel:
    """Notification channel for an approver."""

    channel_type: str  # email, slack_user, slack_channel
    status: str  # pending, verified, bounced, failed

    # Email fields
    email: str | None = None

    # Slack fields
    slack_user_id: str | None = None
    slack_channel_id: str | None = None
    slack_workspace_id: str | None = None

    # Primary channel designation for ordered delivery
    is_primary: bool = False


@dataclass
class ResolvedApprover:
    """Approver data resolved from Portal's Approver Directory."""

    approver_id: str
    company_id: str
    display_name: str
    status: str  # draft, pending_verify, verified, expired, declined, removed
    channels: list[ApproverChannel] = field(default_factory=list)

    # System approvers (webhook notification)
    approver_type: str = "person"  # "person" or "system"
    webhook_id: str | None = None  # For system approvers

    def is_verified(self) -> bool:
        """Check if approver is verified and can receive notifications."""
        return self.status == "verified"

    def is_system_approver(self) -> bool:
        """Check if this is a system approver (notified via webhook)."""
        return self.approver_type == "system"

    def get_verified_channels(self) -> list[ApproverChannel]:
        """Get only verified channels."""
        return [c for c in self.channels if c.status == "verified"]

    def get_verified_channels_ordered(self) -> list[ApproverChannel]:
        """
        Get verified channels ordered by priority (primary first).

        Returns list with primary channel first, then other channels.
        If no channel is marked as primary, first channel is treated as primary.
        """
        verified = self.get_verified_channels()
        if not verified:
            return []

        # Sort: primary channels first
        primary = [c for c in verified if c.is_primary]
        secondary = [c for c in verified if not c.is_primary]

        # If no explicit primary, treat first as primary
        if not primary and secondary:
            return secondary  # First is implicitly primary

        return primary + secondary

    def get_notification_targets(self) -> list[str]:
        """
        Get notification targets in Gateway's format.

        Returns list of strings in format:
        - "email:user@example.com" (or just email for backward compat)
        - "slack_user:U123456789"
        - "slack:C123456789" (for channels)
        - "webhook:{webhook_id}" (for system approvers)
        """
        # System approvers return webhook as notification target
        if self.is_system_approver() and self.webhook_id:
            return [f"webhook:{self.webhook_id}"]

        # Person approvers return their channels
        targets = []
        for channel in self.get_verified_channels():
            if channel.channel_type == "email" and channel.email:
                targets.append(channel.email)  # Email without prefix for backward compat
            elif channel.channel_type == "slack_user" and channel.slack_user_id:
                targets.append(f"slack_user:{channel.slack_user_id}")
            elif channel.channel_type == "slack_channel" and channel.slack_channel_id:
                targets.append(f"slack:{channel.slack_channel_id}")
        return targets

    def get_notification_targets_with_priority(self) -> list[tuple[str, bool]]:
        """
        Get notification targets with priority info for ordered delivery.

        Returns list of (target, is_primary) tuples, ordered by priority.
        Primary channels come first.

        Returns:
            List of (target_string, is_primary) tuples
        """
        # System approvers return webhook as notification target (always primary)
        if self.is_system_approver() and self.webhook_id:
            return [(f"webhook:{self.webhook_id}", True)]

        # Person approvers return their channels
        targets = []
        for channel in self.get_verified_channels_ordered():
            if channel.channel_type == "email" and channel.email:
                targets.append((channel.email, channel.is_primary))
            elif channel.channel_type == "slack_user" and channel.slack_user_id:
                targets.append((f"slack_user:{channel.slack_user_id}", channel.is_primary))
            elif channel.channel_type == "slack_channel" and channel.slack_channel_id:
                targets.append((f"slack:{channel.slack_channel_id}", channel.is_primary))
        return targets


class ApproverNotFoundError(Exception):
    """Raised when approver is not found in Portal table."""

    pass


class ApproverNotVerifiedError(Exception):
    """Raised when approver exists but is not verified."""

    pass


class ApproverResolver:
    """
    Resolves approvers from Portal's DynamoDB table.

    Gateway uses this to look up approver notification channels
    when processing decision requests.
    """

    # DynamoDB key patterns (matching Portal's constants.py)
    COMPANY_PK_PREFIX = "COMPANY#"
    APPROVER_SK_PREFIX = "APPROVER#"

    def __init__(self, dynamodb_client: Any | None = None) -> None:
        """
        Initialize ApproverResolver.

        Args:
            dynamodb_client: Optional DynamoDB client for testing
        """
        self.settings = get_settings()
        self._dynamodb = dynamodb_client or boto3.client("dynamodb")
        self._table_name = self.settings.portal_table_name

    def resolve_approver(
        self,
        company_id: str,
        approver_id: str,
        require_verified: bool = True,
    ) -> ResolvedApprover:
        """
        Resolve a single approver from Portal's Approver Directory.

        Args:
            company_id: Company ID
            approver_id: Approver ID (e.g., "john-cfo", "finance-team")
            require_verified: If True, raise error if approver not verified

        Returns:
            ResolvedApprover with channels

        Raises:
            ApproverNotFoundError: If approver not found
            ApproverNotVerifiedError: If approver not verified and require_verified=True
        """
        try:
            response = self._dynamodb.get_item(
                TableName=self._table_name,
                Key={
                    "PK": {"S": f"{self.COMPANY_PK_PREFIX}{company_id}"},
                    "SK": {"S": f"{self.APPROVER_SK_PREFIX}{approver_id}"},
                },
            )

            item = response.get("Item")
            if not item:
                logger.warning(
                    f"Approver not found: {approver_id} in company {company_id}",
                    extra={"company_id": company_id, "approver_id": approver_id},
                )
                raise ApproverNotFoundError(f"Approver not found: {approver_id}")

            approver = self._parse_approver_item(item)

            # Check verification status
            if require_verified and not approver.is_verified():
                logger.warning(
                    f"Approver not verified: {approver_id} (status: {approver.status})",
                    extra={
                        "company_id": company_id,
                        "approver_id": approver_id,
                        "status": approver.status,
                    },
                )
                raise ApproverNotVerifiedError(
                    f"Approver not verified: {approver_id} (status: {approver.status})"
                )

            return approver

        except ClientError as e:
            logger.error(
                f"DynamoDB error resolving approver {approver_id}: {e}",
                extra={"company_id": company_id, "approver_id": approver_id},
                exc_info=True,
            )
            raise

    def resolve_approvers(
        self,
        company_id: str,
        approver_ids: list[str],
        require_verified: bool = True,
        skip_invalid: bool = False,
    ) -> list[ResolvedApprover]:
        """
        Resolve multiple approvers from Portal's Approver Directory.

        Args:
            company_id: Company ID
            approver_ids: List of approver IDs
            require_verified: If True, skip unverified approvers
            skip_invalid: If True, skip not-found approvers instead of raising

        Returns:
            List of ResolvedApprovers (may be shorter than input if skip_invalid=True)

        Raises:
            ApproverNotFoundError: If any approver not found and skip_invalid=False
            ApproverNotVerifiedError: If any approver not verified and require_verified=True
        """
        approvers = []
        errors = []

        for approver_id in approver_ids:
            try:
                approver = self.resolve_approver(
                    company_id=company_id,
                    approver_id=approver_id,
                    require_verified=require_verified,
                )
                approvers.append(approver)
            except (ApproverNotFoundError, ApproverNotVerifiedError) as e:
                if skip_invalid:
                    logger.warning(
                        f"Skipping invalid approver {approver_id}: {e}",
                        extra={"company_id": company_id, "approver_id": approver_id},
                    )
                else:
                    errors.append(str(e))

        if errors:
            raise ApproverNotFoundError(f"Approver resolution failed: {'; '.join(errors)}")

        return approvers

    def resolve_notification_targets(
        self,
        company_id: str,
        approver_ids: list[str],
        skip_invalid: bool = True,
    ) -> list[str]:
        """
        Resolve approver IDs to notification targets.

        Convenience method that returns flat list of notification targets
        in Gateway's expected format.

        Args:
            company_id: Company ID
            approver_ids: List of approver IDs
            skip_invalid: If True, skip invalid approvers

        Returns:
            List of notification targets (emails, slack_user:U123, slack:C456)
        """
        approvers = self.resolve_approvers(
            company_id=company_id,
            approver_ids=approver_ids,
            require_verified=True,
            skip_invalid=skip_invalid,
        )

        targets = []
        for approver in approvers:
            targets.extend(approver.get_notification_targets())

        return targets

    def resolve_notification_targets_with_priority(
        self,
        company_id: str,
        approver_ids: list[str],
        skip_invalid: bool = True,
    ) -> list[dict[str, Any]]:
        """
        Resolve approvers to notification targets with priority info.

        Returns targets in format suitable for creating HumanApprover records
        with is_primary and approver_id fields.

        Args:
            company_id: Company ID
            approver_ids: List of approver IDs
            skip_invalid: If True, skip invalid approvers

        Returns:
            List of dicts with: user_id, approver_id, is_primary
        """
        approvers = self.resolve_approvers(
            company_id=company_id,
            approver_ids=approver_ids,
            require_verified=True,
            skip_invalid=skip_invalid,
        )

        targets = []
        for approver in approvers:
            for target, is_primary in approver.get_notification_targets_with_priority():
                targets.append({
                    "user_id": target,
                    "approver_id": approver.approver_id,
                    "is_primary": is_primary,
                })

        return targets

    def _parse_approver_item(self, item: dict[str, Any]) -> ResolvedApprover:
        """
        Parse DynamoDB item to ResolvedApprover.

        Args:
            item: DynamoDB item (with type descriptors)

        Returns:
            ResolvedApprover
        """
        # Extract channels
        channels = []
        if "channels" in item and "L" in item["channels"]:
            for channel_item in item["channels"]["L"]:
                if "M" in channel_item:
                    channel = self._parse_channel(channel_item["M"])
                    if channel:
                        channels.append(channel)

        return ResolvedApprover(
            approver_id=item.get("approver_id", {}).get("S", ""),
            company_id=item.get("company_id", {}).get("S", ""),
            display_name=item.get("display_name", {}).get("S", ""),
            status=item.get("status", {}).get("S", "draft"),
            channels=channels,
            # Parse system approver fields
            approver_type=item.get("approver_type", {}).get("S", "person"),
            webhook_id=item.get("webhook_id", {}).get("S"),
        )

    def _parse_channel(self, channel_map: dict[str, Any]) -> ApproverChannel | None:
        """
        Parse a channel map to ApproverChannel.

        Args:
            channel_map: DynamoDB map (with type descriptors)

        Returns:
            ApproverChannel or None if invalid
        """
        channel_type = channel_map.get("type", {}).get("S")
        if not channel_type:
            return None

        status = channel_map.get("status", {}).get("S", "pending")

        # Parse isPrimary field (supports both camelCase and snake_case)
        is_primary = (
            channel_map.get("isPrimary", {}).get("BOOL", False)
            or channel_map.get("is_primary", {}).get("BOOL", False)
        )

        if channel_type == "email":
            return ApproverChannel(
                channel_type=channel_type,
                status=status,
                email=channel_map.get("email", {}).get("S"),
                is_primary=is_primary,
            )
        elif channel_type == "slack_user":
            return ApproverChannel(
                channel_type=channel_type,
                status=status,
                slack_user_id=channel_map.get("slackUserId", {}).get("S")
                or channel_map.get("slack_user_id", {}).get("S"),
                slack_workspace_id=channel_map.get("slackWorkspaceId", {}).get("S")
                or channel_map.get("slack_workspace_id", {}).get("S"),
                is_primary=is_primary,
            )
        elif channel_type == "slack_channel":
            return ApproverChannel(
                channel_type=channel_type,
                status=status,
                slack_channel_id=channel_map.get("slackChannelId", {}).get("S")
                or channel_map.get("slack_channel_id", {}).get("S"),
                slack_workspace_id=channel_map.get("slackWorkspaceId", {}).get("S")
                or channel_map.get("slack_workspace_id", {}).get("S"),
                is_primary=is_primary,
            )

        return None


# Singleton instance
_approver_resolver: ApproverResolver | None = None


def get_approver_resolver() -> ApproverResolver:
    """Get singleton ApproverResolver instance."""
    global _approver_resolver
    if _approver_resolver is None:
        _approver_resolver = ApproverResolver()
    return _approver_resolver
