"""
Email Domain Repository

CRUD operations for EmailDomains in DynamoDB.

Table Design:
- PK: COMPANY#{company_id}
- SK: EMAIL_DOMAIN#{domain}

Feature 005, Phase 16: Email Connector
"""

import logging
from datetime import UTC, datetime
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.constants import (
    EMAIL_DOMAIN_SK_PREFIX,
    ENTITY_TYPE_EMAIL_DOMAIN,
    make_company_pk,
    make_email_domain_sk,
)
from portal.backend.src.models.email_domain import (
    DomainStatus,
    EmailDomain,
    create_email_domain,
)

logger = logging.getLogger(__name__)

settings = get_portal_settings()


class EmailDomainRepository:
    """Repository for EmailDomain CRUD operations in DynamoDB."""

    def __init__(self) -> None:
        """Initialize repository with DynamoDB table connection."""
        dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = dynamodb.Table(settings.dynamodb_table_name)
        self.table_name = settings.dynamodb_table_name

    def get(self, company_id: str, domain: str) -> EmailDomain | None:
        """
        Get email domain by company and domain name.

        Args:
            company_id: Company ID
            domain: Domain name (e.g., 'acme.com')

        Returns:
            EmailDomain if found, None otherwise
        """
        try:
            response = self.table.get_item(
                Key={
                    "PK": make_company_pk(company_id),
                    "SK": make_email_domain_sk(domain),
                }
            )

            item = response.get("Item")
            if not item:
                return None

            return self._item_to_model(item)

        except ClientError as e:
            logger.error(f"Failed to get email domain {domain}: {e}", exc_info=True)
            raise RuntimeError(f"Failed to get email domain: {e}") from e

    def list_by_company(self, company_id: str) -> list[EmailDomain]:
        """
        List all email domains for a company.

        Args:
            company_id: Company ID

        Returns:
            List of email domains, sorted by creation date
        """
        try:
            response = self.table.query(
                KeyConditionExpression=Key("PK").eq(make_company_pk(company_id))
                & Key("SK").begins_with(EMAIL_DOMAIN_SK_PREFIX)
            )

            items = response.get("Items", [])
            domains = [self._item_to_model(item) for item in items]

            # Sort by created_at descending (most recent first)
            domains.sort(key=lambda d: d.created_at or "", reverse=True)
            return domains

        except ClientError as e:
            logger.error(f"Failed to list email domains: {e}", exc_info=True)
            raise RuntimeError(f"Failed to list email domains: {e}") from e

    def get_verified_domains(self, company_id: str) -> list[EmailDomain]:
        """
        Get only verified email domains for a company.

        Args:
            company_id: Company ID

        Returns:
            List of verified email domains
        """
        all_domains = self.list_by_company(company_id)
        return [d for d in all_domains if d.status == DomainStatus.VERIFIED]

    def get_default_domain(self, company_id: str) -> EmailDomain | None:
        """
        Get the default email domain for a company.

        Args:
            company_id: Company ID

        Returns:
            Default EmailDomain if one exists, None otherwise
        """
        domains = self.list_by_company(company_id)
        for domain in domains:
            if domain.is_default and domain.status == DomainStatus.VERIFIED:
                return domain
        return None

    def create(
        self,
        company_id: str,
        domain: str,
        from_prefix: str = "notifications",
        created_by: str | None = None,
    ) -> EmailDomain:
        """
        Create a new email domain record.

        Args:
            company_id: Company ID
            domain: Domain name (e.g., 'acme.com')
            from_prefix: Email prefix (e.g., 'notifications')
            created_by: User ID who added the domain

        Returns:
            Created EmailDomain

        Raises:
            ValueError: If domain already exists for this company
            RuntimeError: If DynamoDB operation fails
        """
        try:
            email_domain = create_email_domain(
                domain=domain,
                company_id=company_id,
                from_prefix=from_prefix,
                created_by=created_by,
            )

            item = self._model_to_item(email_domain)

            # Prevent duplicates
            self.table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(PK) AND attribute_not_exists(SK)",
            )

            logger.info(
                "Created email domain record",
                extra={
                    "company_id": company_id,
                    "domain": domain,
                    "from_prefix": from_prefix,
                },
            )

            return email_domain

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                logger.info(f"Email domain {domain} already exists for company {company_id}")
                raise ValueError(f"Domain {domain} already exists for this company") from e
            logger.error(f"Failed to create email domain: {e}", exc_info=True)
            raise RuntimeError(f"Failed to create email domain: {e}") from e

    def update(self, email_domain: EmailDomain) -> EmailDomain:
        """
        Update an existing email domain record.

        Args:
            email_domain: EmailDomain with updated fields

        Returns:
            Updated EmailDomain

        Raises:
            ValueError: If domain doesn't exist
            RuntimeError: If DynamoDB operation fails
        """
        try:
            email_domain.updated_at = datetime.now(UTC).isoformat()
            item = self._model_to_item(email_domain)

            self.table.put_item(
                Item=item,
                ConditionExpression="attribute_exists(PK) AND attribute_exists(SK)",
            )

            logger.info(
                "Updated email domain record",
                extra={
                    "company_id": email_domain.company_id,
                    "domain": email_domain.domain,
                    "status": email_domain.status.value,
                },
            )

            return email_domain

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise ValueError(f"Domain {email_domain.domain} not found") from e
            logger.error(f"Failed to update email domain: {e}", exc_info=True)
            raise RuntimeError(f"Failed to update email domain: {e}") from e

    def set_default(self, company_id: str, domain: str) -> EmailDomain:
        """
        Set a domain as the default for a company.

        This will also unset any existing default.

        Args:
            company_id: Company ID
            domain: Domain name to set as default

        Returns:
            Updated EmailDomain

        Raises:
            ValueError: If domain doesn't exist or isn't verified
        """
        # Get the domain to set as default
        target_domain = self.get(company_id, domain)
        if not target_domain:
            raise ValueError(f"Domain {domain} not found")

        if target_domain.status != DomainStatus.VERIFIED:
            raise ValueError(f"Domain {domain} must be verified before setting as default")

        # Unset any existing default
        all_domains = self.list_by_company(company_id)
        for d in all_domains:
            if d.is_default and d.domain != domain:
                d.is_default = False
                self.update(d)

        # Set new default
        target_domain.is_default = True
        return self.update(target_domain)

    def delete(self, company_id: str, domain: str) -> bool:
        """
        Delete an email domain record.

        Args:
            company_id: Company ID
            domain: Domain name

        Returns:
            True if deleted, False if not found
        """
        try:
            self.table.delete_item(
                Key={
                    "PK": make_company_pk(company_id),
                    "SK": make_email_domain_sk(domain),
                },
                ConditionExpression="attribute_exists(PK)",
            )

            logger.info(
                "Deleted email domain record",
                extra={
                    "company_id": company_id,
                    "domain": domain,
                },
            )

            return True

        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            logger.error(f"Failed to delete email domain: {e}", exc_info=True)
            raise RuntimeError(f"Failed to delete email domain: {e}") from e

    def _model_to_item(self, model: EmailDomain) -> dict[str, Any]:
        """Convert EmailDomain model to DynamoDB item."""
        return {
            "PK": make_company_pk(model.company_id),
            "SK": make_email_domain_sk(model.domain),
            "entityType": ENTITY_TYPE_EMAIL_DOMAIN,
            "domain": model.domain,
            "companyId": model.company_id,
            "fromPrefix": model.from_prefix,
            "isDefault": model.is_default,
            "status": model.status.value,
            "verificationError": model.verification_error,
            "verifiedAt": model.verified_at,
            "spfRecord": model.spf_record,
            "dkimSelector": model.dkim_selector,
            "dkimRecord": model.dkim_record,
            "sesIdentityArn": model.ses_identity_arn,
            "createdAt": model.created_at,
            "createdBy": model.created_by,
            "updatedAt": model.updated_at,
            "lastVerificationAttempt": model.last_verification_attempt,
        }

    def _item_to_model(self, item: dict[str, Any]) -> EmailDomain:
        """Convert DynamoDB item to EmailDomain model."""
        return EmailDomain(
            domain=item.get("domain", ""),
            company_id=item.get("companyId", ""),
            from_prefix=item.get("fromPrefix", "notifications"),
            is_default=item.get("isDefault", False),
            status=item.get("status", DomainStatus.PENDING.value),
            verification_error=item.get("verificationError"),
            verified_at=item.get("verifiedAt"),
            spf_record=item.get("spfRecord"),
            dkim_selector=item.get("dkimSelector", "lassare"),
            dkim_record=item.get("dkimRecord"),
            ses_identity_arn=item.get("sesIdentityArn"),
            created_at=item.get("createdAt", ""),
            created_by=item.get("createdBy"),
            updated_at=item.get("updatedAt"),
            last_verification_attempt=item.get("lastVerificationAttempt"),
        )
