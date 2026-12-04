"""
Email Suppression Repository

Repository for EmailSuppression model.

Provides:
- create: Add email to suppression list
- get: Retrieve suppression record
- is_suppressed: Check if email should be suppressed
- increment_bounce_count: Update bounce count for soft bounces
"""

import logging
from datetime import datetime

import boto3
from botocore.exceptions import ClientError

from src.models.email_suppression import EmailSuppression, SuppressionType
from src.utils.config import get_settings

logger = logging.getLogger(__name__)


class EmailSuppressionRepository:
    """Repository for managing email suppression list."""

    def __init__(self):
        """Initialize repository with DynamoDB table."""
        settings = get_settings()
        self.dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = self.dynamodb.Table(settings.dynamodb_table_name)

    def create(self, email_suppression: EmailSuppression) -> EmailSuppression:
        """
        Add email to suppression list.

        Args:
            email_suppression: EmailSuppression instance to create

        Returns:
            Created EmailSuppression

        Raises:
            ClientError: If DynamoDB operation fails
        """
        try:
            item = email_suppression.to_dynamodb_item()

            self.table.put_item(Item=item)

            logger.info(
                "Created email suppression",
                extra={
                    "email_address": email_suppression.email_address,
                    "suppression_type": email_suppression.suppression_type.value,
                    "company_id": email_suppression.company_id,
                },
            )

            return email_suppression

        except ClientError as e:
            logger.error(
                f"Failed to create email suppression: {e}",
                extra={"email_address": email_suppression.email_address, "error": str(e)},
            )
            raise

    def get(self, email_address: str) -> EmailSuppression | None:
        """
        Get suppression record for email address.

        Args:
            email_address: Email address to look up

        Returns:
            EmailSuppression if found, None otherwise
        """
        try:
            pk = f"EMAIL#{email_address}"
            sk = "SUPPRESSION"

            response = self.table.get_item(Key={"PK": pk, "SK": sk})

            if "Item" not in response:
                return None

            return EmailSuppression.from_dynamodb_item(response["Item"])

        except ClientError as e:
            logger.error(
                f"Failed to get email suppression: {e}", extra={"email_address": email_address, "error": str(e)}
            )
            return None

    def is_suppressed(self, email_address: str) -> bool:
        """
        Check if email address is suppressed.

        Args:
            email_address: Email address to check

        Returns:
            True if email should be suppressed, False otherwise
        """
        suppression = self.get(email_address)

        if suppression is None:
            return False

        return suppression.should_suppress()

    def increment_bounce_count(
        self, email_address: str, bounce_type: SuppressionType, reason: str, company_id: str
    ) -> EmailSuppression:
        """
        Increment bounce count for soft bounces, or create suppression record.

        Args:
            email_address: Email address that bounced
            bounce_type: Type of bounce (hard/soft/complaint)
            reason: Reason from SES notification
            company_id: Company ID for multi-tenancy

        Returns:
            Updated or created EmailSuppression
        """
        existing = self.get(email_address)

        if existing is None:
            # Create new suppression record
            suppression = EmailSuppression(
                email_address=email_address,
                suppression_type=bounce_type,
                bounce_count=1,
                first_bounce_time=datetime.utcnow(),
                last_bounce_time=datetime.utcnow(),
                reason=reason,
                created_at=datetime.utcnow(),
                company_id=company_id,
            )
            return self.create(suppression)

        # Update existing record
        try:
            pk = f"EMAIL#{email_address}"
            sk = "SUPPRESSION"

            response = self.table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression="SET bounce_count = bounce_count + :inc, "
                "last_bounce_time = :last_bounce, "
                "#r = :reason",
                ExpressionAttributeNames={
                    "#r": "reason"  # 'reason' is a reserved word in DynamoDB
                },
                ExpressionAttributeValues={
                    ":inc": 1,
                    ":last_bounce": datetime.utcnow().isoformat(),
                    ":reason": reason,
                },
                ReturnValues="ALL_NEW",
            )

            logger.info(
                "Incremented bounce count",
                extra={
                    "email_address": email_address,
                    "bounce_count": response["Attributes"]["bounce_count"],
                },
            )

            return EmailSuppression.from_dynamodb_item(response["Attributes"])

        except ClientError as e:
            logger.error(
                f"Failed to increment bounce count: {e}", extra={"email_address": email_address, "error": str(e)}
            )
            raise

    def list_by_company(
        self, company_id: str, suppression_type: SuppressionType | None = None, limit: int = 100
    ) -> list[EmailSuppression]:
        """
        List suppressed emails for a company.

        Args:
            company_id: Company ID
            suppression_type: Optional filter by suppression type
            limit: Maximum results to return

        Returns:
            List of EmailSuppression records
        """
        try:
            gsi1_pk = f"COMPANY#{company_id}"

            if suppression_type:
                # Query with specific suppression type
                gsi1_sk_prefix = f"EMAIL_SUPPRESSION#{suppression_type.value}#"
            else:
                # Query all suppressions for company
                gsi1_sk_prefix = "EMAIL_SUPPRESSION#"

            response = self.table.query(
                IndexName="GSI1",
                KeyConditionExpression="GSI1PK = :pk AND begins_with(GSI1SK, :sk_prefix)",
                ExpressionAttributeValues={
                    ":pk": gsi1_pk,
                    ":sk_prefix": gsi1_sk_prefix,
                },
                Limit=limit,
            )

            return [EmailSuppression.from_dynamodb_item(item) for item in response.get("Items", [])]

        except ClientError as e:
            logger.error(f"Failed to list email suppressions: {e}", extra={"company_id": company_id, "error": str(e)})
            return []

    def delete(self, email_address: str) -> bool:
        """
        Remove email from suppression list.

        Args:
            email_address: Email address to unsuppress

        Returns:
            True if deleted, False otherwise
        """
        try:
            pk = f"EMAIL#{email_address}"
            sk = "SUPPRESSION"

            self.table.delete_item(Key={"PK": pk, "SK": sk})

            logger.info("Deleted email suppression", extra={"email_address": email_address})

            return True

        except ClientError as e:
            logger.error(
                f"Failed to delete email suppression: {e}", extra={"email_address": email_address, "error": str(e)}
            )
            return False
