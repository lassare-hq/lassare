"""
TeamInvitation Repository

CRUD operations for TeamInvitations in DynamoDB.

Table Design (per data-model.md Entity #7):
- PK: COMPANY#{company_id}
- SK: INVITATION#{email}
- GSI3: PK=INVITATION#{token}, SK=METADATA (for token validation)
- TTL: expires_at + 30 days (auto-cleanup)

Key Features:
- 7-day expiration
- Token-based lookup via GSI3
- Automatic cleanup after 30 days post-expiration
"""

import logging
from datetime import UTC, datetime

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.team_invitation import TeamInvitation

logger = logging.getLogger(__name__)

settings = get_portal_settings()


class TeamInvitationRepository:
    """Repository for TeamInvitation CRUD operations"""

    def __init__(self):
        dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = dynamodb.Table(settings.dynamodb_table_name)
        self.table_name = settings.dynamodb_table_name

    def create(self, invitation: TeamInvitation) -> TeamInvitation:
        """
        Create new invitation.

        Args:
            invitation: TeamInvitation model instance

        Returns:
            Created invitation

        Raises:
            ValueError: If invitation already exists for this email
            RuntimeError: If DynamoDB operation fails
        """
        try:
            # Convert to DynamoDB item
            item = {
                "PK": f"COMPANY#{invitation.company_id}",
                "SK": f"INVITATION#{invitation.email}",
                "entity_type": "team_invitation",
                # GSI3 for token lookup
                "GSI3PK": f"INVITATION#{invitation.token}",
                "GSI3SK": "METADATA",
                # Attributes
                "invitation_id": invitation.invitation_id,
                "company_id": invitation.company_id,
                "email": invitation.email,
                "token": invitation.token,
                "role": invitation.role,
                "environment_access": invitation.environment_access,
                "invited_by": invitation.invited_by,
                "invited_at": invitation.invited_at,
                "expires_at": invitation.expires_at,
                "status": invitation.status,
                "ttl": invitation.ttl,
            }

            # Optional fields
            if invitation.inviter_email:
                item["inviter_email"] = invitation.inviter_email
            if invitation.accepted_at:
                item["accepted_at"] = invitation.accepted_at

            # Put with condition (prevent duplicates)
            self.table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(PK) AND attribute_not_exists(SK)",
            )

            logger.info(
                f"Created invitation for {invitation.email}",
                extra={
                    "company_id": invitation.company_id,
                    "email": invitation.email,
                    "invitation_id": invitation.invitation_id,
                },
            )

            return invitation

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Invitation already exists for {invitation.email}")
                raise ValueError(f"Invitation already exists for {invitation.email}")
            else:
                logger.error(f"Failed to create invitation: {e}", exc_info=True)
                raise RuntimeError(f"Failed to create invitation: {e}")

    def get_by_email(self, company_id: str, email: str) -> TeamInvitation | None:
        """
        Get invitation by email.

        Args:
            company_id: Company ID
            email: Invited user email

        Returns:
            TeamInvitation if found, None otherwise
        """
        try:
            response = self.table.get_item(
                Key={"PK": f"COMPANY#{company_id}", "SK": f"INVITATION#{email}"}
            )

            item = response.get("Item")
            if not item:
                return None

            return self._item_to_model(item)

        except ClientError as e:
            logger.error(f"Failed to get invitation for {email}: {e}", exc_info=True)
            raise RuntimeError(f"Failed to get invitation: {e}")

    def get_by_token(self, token: str) -> TeamInvitation | None:
        """
        Get invitation by token (for email link validation).

        Uses GSI3 for token-based lookup.

        Args:
            token: Invitation token (UUID)

        Returns:
            TeamInvitation if found, None otherwise
        """
        try:
            response = self.table.query(
                IndexName="GSI3",
                KeyConditionExpression=Key("GSI3PK").eq(f"INVITATION#{token}")
                & Key("GSI3SK").eq("METADATA"),
            )

            items = response.get("Items", [])
            if not items:
                return None

            return self._item_to_model(items[0])

        except ClientError as e:
            logger.error(f"Failed to get invitation by token: {e}", exc_info=True)
            raise RuntimeError(f"Failed to get invitation by token: {e}")

    def get_by_id(self, company_id: str, invitation_id: str) -> TeamInvitation | None:
        """
        Get invitation by invitation_id (scans for invitation_id attribute).

        Args:
            company_id: Company ID
            invitation_id: Invitation ID (e.g., inv_abc123)

        Returns:
            TeamInvitation if found, None otherwise
        """
        try:
            # Query all invitations for company, then filter by invitation_id
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(f"COMPANY#{company_id}")
                & Key("SK").begins_with("INVITATION#")
            )

            items = response.get("Items", [])
            for item in items:
                if item.get("invitation_id") == invitation_id:
                    return self._item_to_model(item)

            return None

        except ClientError as e:
            logger.error(f"Failed to get invitation by ID: {e}", exc_info=True)
            raise RuntimeError(f"Failed to get invitation by ID: {e}")

    def update_expiration(
        self, company_id: str, invitation_id: str, new_expires_at: str
    ) -> TeamInvitation:
        """
        Update invitation expiration date (for resending).

        Args:
            company_id: Company ID
            invitation_id: Invitation ID
            new_expires_at: New expiration timestamp (ISO format)

        Returns:
            Updated TeamInvitation
        """
        try:
            # First get the invitation to find its email (SK key)
            invitation = self.get_by_id(company_id, invitation_id)
            if not invitation:
                raise ValueError(f"Invitation not found: {invitation_id}")

            # Update expiration
            response = self.table.update_item(
                Key={"PK": f"COMPANY#{company_id}", "SK": f"INVITATION#{invitation.email}"},
                UpdateExpression="SET expires_at = :expires_at",
                ExpressionAttributeValues={":expires_at": new_expires_at},
                ReturnValues="ALL_NEW",
            )

            logger.info(
                f"Updated expiration for invitation {invitation_id}",
                extra={"invitation_id": invitation_id, "new_expires_at": new_expires_at},
            )

            return self._item_to_model(response["Attributes"])

        except ClientError as e:
            logger.error(f"Failed to update invitation expiration: {e}", exc_info=True)
            raise RuntimeError(f"Failed to update invitation expiration: {e}")

    def list_by_company(self, company_id: str, status: str | None = None) -> list[TeamInvitation]:
        """
        List all invitations for a company.

        Args:
            company_id: Company ID
            status: Optional status filter ("pending", "accepted", "expired")

        Returns:
            List of invitations
        """
        try:
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(f"COMPANY#{company_id}")
                & Key("SK").begins_with("INVITATION#")
            )

            items = response.get("Items", [])
            invitations = [self._item_to_model(item) for item in items]
            now = datetime.now(UTC)

            # Filter by status if specified
            if status:
                if status == "expired":
                    # Include both explicitly expired AND pending invitations past their expiration date
                    invitations = [
                        inv for inv in invitations
                        if inv.status == "expired" or (
                            inv.status == "pending" and
                            datetime.fromisoformat(inv.expires_at.replace("Z", "+00:00")) < now
                        )
                    ]
                elif status == "pending":
                    # Only include pending invitations that haven't expired yet
                    invitations = [
                        inv for inv in invitations
                        if inv.status == "pending" and
                        datetime.fromisoformat(inv.expires_at.replace("Z", "+00:00")) >= now
                    ]
                else:
                    invitations = [inv for inv in invitations if inv.status == status]

            logger.info(
                f"Listed {len(invitations)} invitations for company {company_id}",
                extra={"company_id": company_id, "status_filter": status},
            )

            return invitations

        except ClientError as e:
            logger.error(f"Failed to list invitations: {e}", exc_info=True)
            raise RuntimeError(f"Failed to list invitations: {e}")

    def accept(self, company_id: str, email: str) -> TeamInvitation:
        """
        Mark invitation as accepted.

        Args:
            company_id: Company ID
            email: Invited user email

        Returns:
            Updated invitation

        Raises:
            ValueError: If invitation not found or already accepted
            RuntimeError: If DynamoDB operation fails
        """
        try:
            now = datetime.now(UTC).isoformat()

            response = self.table.update_item(
                Key={"PK": f"COMPANY#{company_id}", "SK": f"INVITATION#{email}"},
                UpdateExpression="SET #status = :accepted, accepted_at = :now",
                ExpressionAttributeNames={"#status": "status"},
                ExpressionAttributeValues={":accepted": "accepted", ":pending": "pending", ":now": now},
                ConditionExpression="attribute_exists(PK) AND attribute_exists(SK) AND #status = :pending",
                ReturnValues="ALL_NEW",
            )

            item = response["Attributes"]
            invitation = self._item_to_model(item)

            logger.info(
                f"Accepted invitation for {email}",
                extra={"company_id": company_id, "email": email},
            )

            return invitation

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Invitation not found or not pending for {email}")
                raise ValueError(f"Invitation not found or already processed for {email}")
            else:
                logger.error(f"Failed to accept invitation: {e}", exc_info=True)
                raise RuntimeError(f"Failed to accept invitation: {e}")

    def expire_old_invitations(self, company_id: str) -> int:
        """
        Mark expired invitations (>7 days old) as expired.

        This would typically run as a scheduled job.

        Args:
            company_id: Company ID

        Returns:
            Number of invitations expired
        """
        try:
            now = datetime.now(UTC)
            invitations = self.list_by_company(company_id, status="pending")

            expired_count = 0
            for invitation in invitations:
                expires_at = datetime.fromisoformat(invitation.expires_at.replace("Z", "+00:00"))
                if now > expires_at:
                    # Mark as expired
                    self.table.update_item(
                        Key={
                            "PK": f"COMPANY#{company_id}",
                            "SK": f"INVITATION#{invitation.email}",
                        },
                        UpdateExpression="SET #status = :expired",
                        ExpressionAttributeNames={"#status": "status"},
                        ExpressionAttributeValues={":expired": "expired"},
                    )
                    expired_count += 1

            if expired_count > 0:
                logger.info(
                    f"Expired {expired_count} invitations for company {company_id}",
                    extra={"company_id": company_id, "expired_count": expired_count},
                )

            return expired_count

        except ClientError as e:
            logger.error(f"Failed to expire invitations: {e}", exc_info=True)
            raise RuntimeError(f"Failed to expire invitations: {e}")

    def delete(self, company_id: str, email: str) -> None:
        """
        Delete invitation (admin cancellation).

        Args:
            company_id: Company ID
            email: Invited user email

        Raises:
            ValueError: If invitation not found
            RuntimeError: If DynamoDB operation fails
        """
        try:
            self.table.delete_item(
                Key={"PK": f"COMPANY#{company_id}", "SK": f"INVITATION#{email}"},
                ConditionExpression="attribute_exists(PK) AND attribute_exists(SK)",
            )

            logger.info(
                f"Deleted invitation for {email}",
                extra={"company_id": company_id, "email": email},
            )

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.warning(f"Invitation not found for {email}")
                raise ValueError(f"Invitation not found for {email}")
            else:
                logger.error(f"Failed to delete invitation: {e}", exc_info=True)
                raise RuntimeError(f"Failed to delete invitation: {e}")

    def _item_to_model(self, item: dict) -> TeamInvitation:
        """Convert DynamoDB item to TeamInvitation model"""
        return TeamInvitation(
            invitation_id=item["invitation_id"],
            company_id=item["company_id"],
            email=item["email"],
            token=item["token"],
            role=item["role"],
            environment_access=item["environment_access"],
            invited_by=item["invited_by"],
            inviter_email=item.get("inviter_email"),
            invited_at=item["invited_at"],
            expires_at=item["expires_at"],
            status=item.get("status", "pending"),
            accepted_at=item.get("accepted_at"),
            ttl=item["ttl"],
        )
