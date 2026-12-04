"""
Verified Email Repository

CRUD operations for VerifiedEmails in DynamoDB.

Table design:
- PK: COMPANY#{company_id}
- SK: VERIFIED_EMAIL#{email_hash}

Key Features:
- Company-scoped email verification lookup
- Efficient lookup by email hash
- Usage tracking for analytics
- No GSI needed (queries by company PK + email hash SK)

Addresses: Phase 48 - Company-level email verification
"""

import logging
from datetime import UTC, datetime
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.constants import (
    ENTITY_TYPE_VERIFIED_EMAIL,
    VERIFIED_EMAIL_SK_PREFIX,
    make_company_pk,
    make_verified_email_sk,
)
from portal.backend.src.models.verified_email import (
    VerificationMethod,
    VerifiedEmail,
    create_verified_email,
)

logger = logging.getLogger(__name__)

settings = get_portal_settings()


class VerifiedEmailRepository:
    """Repository for VerifiedEmail CRUD operations in DynamoDB."""

    def __init__(self) -> None:
        """Initialize repository with DynamoDB table connection."""
        dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = dynamodb.Table(settings.dynamodb_table_name)
        self.table_name = settings.dynamodb_table_name

    def get(self, company_id: str, email: str) -> VerifiedEmail | None:
        """
        Get verified email record by company and email address.

        Args:
            company_id: Company ID
            email: Email address (will be hashed for lookup)

        Returns:
            VerifiedEmail if found, None otherwise
        """
        try:
            email_hash = VerifiedEmail.compute_email_hash(email)

            response = self.table.get_item(
                Key={
                    "PK": make_company_pk(company_id),
                    "SK": make_verified_email_sk(email_hash),
                }
            )

            item = response.get("Item")
            if not item:
                return None

            return self._item_to_model(item)

        except ClientError as e:
            logger.error(f"Failed to get verified email {email}: {e}", exc_info=True)
            raise RuntimeError(f"Failed to get verified email: {e}")

    def get_by_hash(self, company_id: str, email_hash: str) -> VerifiedEmail | None:
        """
        Get verified email record by company and email hash.

        Args:
            company_id: Company ID
            email_hash: SHA256 hash of the email

        Returns:
            VerifiedEmail if found, None otherwise
        """
        try:
            response = self.table.get_item(
                Key={
                    "PK": make_company_pk(company_id),
                    "SK": make_verified_email_sk(email_hash),
                }
            )

            item = response.get("Item")
            if not item:
                return None

            return self._item_to_model(item)

        except ClientError as e:
            logger.error(f"Failed to get verified email by hash: {e}", exc_info=True)
            raise RuntimeError(f"Failed to get verified email: {e}")

    def is_verified(self, company_id: str, email: str) -> bool:
        """
        Check if an email is verified for a company.

        This is the primary lookup method for checking email verification
        before creating approvers.

        Args:
            company_id: Company ID
            email: Email address to check

        Returns:
            True if email is verified, False otherwise
        """
        return self.get(company_id, email) is not None

    def create(
        self,
        company_id: str,
        email: str,
        verified_by: str,
        verification_method: VerificationMethod = VerificationMethod.LINK_CLICK,
        first_approver_id: str | None = None,
    ) -> VerifiedEmail:
        """
        Create a new verified email record.

        Args:
            company_id: Company ID
            email: Email address
            verified_by: Email of user who initiated verification
            verification_method: How the email was verified
            first_approver_id: Optional ID of first approver using this email

        Returns:
            Created VerifiedEmail

        Raises:
            ValueError: If email is already verified for this company
            RuntimeError: If DynamoDB operation fails
        """
        try:
            verified_email = create_verified_email(
                email=email,
                company_id=company_id,
                verified_by=verified_by,
                verification_method=verification_method,
                first_approver_id=first_approver_id,
            )

            item = self._model_to_item(verified_email)

            # Prevent duplicates
            self.table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(PK) AND attribute_not_exists(SK)",
            )

            logger.info(
                "Created verified email record",
                extra={
                    "company_id": company_id,
                    "email_hash": verified_email.email_hash[:16] + "...",  # Log partial hash
                    "verification_method": verification_method.value,
                },
            )

            return verified_email

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.info(f"Email already verified for company {company_id}")
                raise ValueError("Email already verified for this company")
            logger.error(f"Failed to create verified email: {e}", exc_info=True)
            raise RuntimeError(f"Failed to create verified email: {e}")

    def create_if_not_exists(
        self,
        company_id: str,
        email: str,
        verified_by: str,
        verification_method: VerificationMethod = VerificationMethod.LINK_CLICK,
        first_approver_id: str | None = None,
    ) -> tuple[VerifiedEmail, bool]:
        """
        Create a verified email record if it doesn't exist.

        This is useful during migration and when multiple approvers
        might use the same email.

        Args:
            company_id: Company ID
            email: Email address
            verified_by: Email of user who initiated verification
            verification_method: How the email was verified
            first_approver_id: Optional ID of first approver using this email

        Returns:
            Tuple of (VerifiedEmail, created: bool)
            - created=True if new record was created
            - created=False if record already existed
        """
        existing = self.get(company_id, email)
        if existing:
            return existing, False

        try:
            verified_email = self.create(
                company_id=company_id,
                email=email,
                verified_by=verified_by,
                verification_method=verification_method,
                first_approver_id=first_approver_id,
            )
            return verified_email, True
        except ValueError:
            # Race condition - another process created it
            existing = self.get(company_id, email)
            if existing:
                return existing, False
            raise

    def list_by_company(self, company_id: str) -> list[VerifiedEmail]:
        """
        List all verified emails for a company.

        Args:
            company_id: Company ID

        Returns:
            List of verified emails
        """
        try:
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(make_company_pk(company_id))
                & Key("SK").begins_with(VERIFIED_EMAIL_SK_PREFIX)
            )

            items = response.get("Items", [])
            return [self._item_to_model(item) for item in items]

        except ClientError as e:
            logger.error(f"Failed to list verified emails: {e}", exc_info=True)
            raise RuntimeError(f"Failed to list verified emails: {e}")

    def increment_usage(self, company_id: str, email: str) -> VerifiedEmail | None:
        """
        Increment usage count for a verified email.

        Called when email is assigned to a new approver.

        Args:
            company_id: Company ID
            email: Email address

        Returns:
            Updated VerifiedEmail, or None if not found
        """
        try:
            email_hash = VerifiedEmail.compute_email_hash(email)
            now = datetime.now(UTC).isoformat()

            response = self.table.update_item(
                Key={
                    "PK": make_company_pk(company_id),
                    "SK": make_verified_email_sk(email_hash),
                },
                UpdateExpression="SET usageCount = usageCount + :inc, lastUsedAt = :now, updatedAt = :now",
                ExpressionAttributeValues={
                    ":inc": 1,
                    ":now": now,
                },
                ConditionExpression="attribute_exists(PK)",
                ReturnValues="ALL_NEW",
            )

            return self._item_to_model(response.get("Attributes", {}))

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return None
            logger.error(f"Failed to increment usage: {e}", exc_info=True)
            raise RuntimeError(f"Failed to increment usage: {e}")

    def delete(self, company_id: str, email: str) -> bool:
        """
        Delete a verified email record.

        Note: This does NOT invalidate existing approver channels that
        use this email - they remain verified. This is by design.

        Args:
            company_id: Company ID
            email: Email address

        Returns:
            True if deleted, False if not found
        """
        try:
            email_hash = VerifiedEmail.compute_email_hash(email)

            self.table.delete_item(
                Key={
                    "PK": make_company_pk(company_id),
                    "SK": make_verified_email_sk(email_hash),
                },
                ConditionExpression="attribute_exists(PK)",
            )

            logger.info(
                "Deleted verified email record",
                extra={
                    "company_id": company_id,
                    "email_hash": email_hash[:16] + "...",
                },
            )

            return True

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            logger.error(f"Failed to delete verified email: {e}", exc_info=True)
            raise RuntimeError(f"Failed to delete verified email: {e}")

    def _model_to_item(self, model: VerifiedEmail) -> dict[str, Any]:
        """Convert VerifiedEmail model to DynamoDB item."""
        return {
            "PK": make_company_pk(model.company_id),
            "SK": make_verified_email_sk(model.email_hash),
            "entityType": ENTITY_TYPE_VERIFIED_EMAIL,
            "email": model.email,
            "emailHash": model.email_hash,
            "companyId": model.company_id,
            "verifiedAt": model.verified_at,
            "verifiedBy": model.verified_by,
            "verificationMethod": model.verification_method.value,
            "firstApproverId": model.first_approver_id,
            "usageCount": model.usage_count,
            "lastUsedAt": model.last_used_at,
            "createdAt": model.created_at,
            "updatedAt": model.updated_at,
        }

    def _item_to_model(self, item: dict[str, Any]) -> VerifiedEmail:
        """Convert DynamoDB item to VerifiedEmail model."""
        return VerifiedEmail(
            email=item.get("email", ""),
            email_hash=item.get("emailHash", ""),
            company_id=item.get("companyId", ""),
            verified_at=item.get("verifiedAt", ""),
            verified_by=item.get("verifiedBy", ""),
            verification_method=item.get("verificationMethod", VerificationMethod.LINK_CLICK.value),
            first_approver_id=item.get("firstApproverId"),
            usage_count=item.get("usageCount", 1),
            last_used_at=item.get("lastUsedAt"),
            created_at=item.get("createdAt", ""),
            updated_at=item.get("updatedAt"),
        )
