"""
Company Repository

DynamoDB operations for Company entity.

Schema:
- PK: COMPANY#{company_id}
- SK: METADATA
- Table: lassare-portal-{env}

Operations:
- Create company (auto-created during Cognito pre-signup)
- Get company by ID
- Update company settings
- Delete company (admin only)
"""

import logging
from datetime import UTC, datetime

import boto3
from portal.backend.src.config import get_portal_settings
from portal.backend.src.models.company import Company, CompanyStatus
from portal.backend.src.utils.exceptions import NotFoundError, RepositoryError

logger = logging.getLogger(__name__)
settings = get_portal_settings()


class CompanyRepository:
    """
    Repository for Company entities.

    Provides company-level operations including:
    - CRUD operations
    - Ownership and account closure
    """

    def __init__(self):
        """Initialize company repository."""
        dynamodb = boto3.resource("dynamodb", region_name=settings.aws_region)
        self.table = dynamodb.Table(settings.portal_table_name)
        self.dynamodb_client = boto3.client("dynamodb", region_name=settings.aws_region)

    def _parse_item(self, item: dict) -> Company:
        """Convert DynamoDB item to Company model."""
        # Remove DynamoDB-specific fields
        company_data = {k: v for k, v in item.items() if k not in ["PK", "SK", "GSI1PK", "GSI1SK", "entity_type"]}
        return Company(**company_data)

    def _get_pk(self, company_id: str) -> str:
        """Generate partition key for company."""
        return f"COMPANY#{company_id}"

    def _get_sk(self, company_id: str | None = None) -> str:
        """Generate sort key for company metadata."""
        return "METADATA"

    def create(self, company: Company) -> Company:
        """
        Create new company.

        Called during Cognito pre-signup trigger (auto company creation).

        Args:
            company: Company instance to create

        Returns:
            Created company

        Raises:
            RepositoryError: If company creation fails
        """
        pk = self._get_pk(company.company_id)
        sk = self._get_sk()

        # Add DynamoDB-specific fields
        item = company.model_dump(by_alias=True)
        item["PK"] = pk
        item["SK"] = sk

        # Add GSI keys for lookups (if needed in future)
        item["GSI1PK"] = pk
        item["GSI1SK"] = "METADATA"

        try:
            self.table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(PK)",  # Prevent duplicates
            )

            logger.info(
                f"Created company: {company.company_id}",
                extra={"company_id": company.company_id},
            )

            return company

        except self.dynamodb_client.exceptions.ConditionalCheckFailedException:
            raise RepositoryError(f"Company already exists: {company.company_id}")
        except Exception as e:
            logger.error(f"Failed to create company: {e}", exc_info=True)
            raise RepositoryError(f"Failed to create company: {e}") from e

    def get(self, company_id: str) -> Company | None:
        """
        Get company by ID (eventually consistent read).

        Args:
            company_id: Company ID

        Returns:
            Company instance or None if not found
        """
        pk = self._get_pk(company_id)
        sk = self._get_sk()

        try:
            response = self.table.get_item(Key={"PK": pk, "SK": sk})
            item = response.get("Item")
            if not item:
                return None
            return self._parse_item(item)
        except Exception as e:
            logger.error(f"Failed to get company {company_id}: {e}", exc_info=True)
            return None

    def get_by_id(self, company_id: str) -> Company | None:
        """
        Alias for get() - eventually consistent read for dashboard display.

        Args:
            company_id: Company ID

        Returns:
            Company instance or None if not found
        """
        return self.get(company_id)

    def delete(self, company_id: str) -> bool:
        """
        Delete company (admin operation only).

        Args:
            company_id: Company ID

        Returns:
            True if deleted, False if not found
        """
        pk = self._get_pk(company_id)
        sk = self._get_sk()

        return super().delete(pk, sk)

    def clear_owner(self, company_id: str) -> None:
        """
        Clear owner fields when owner user is deleted.

        Sets owner_user_id and owner_email to None, showing "No owner" in admin.

        Args:
            company_id: Company ID

        Raises:
            NotFoundError: If company not found
            RepositoryError: If update fails
        """
        pk = self._get_pk(company_id)
        sk = self._get_sk()

        try:
            self.table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression="REMOVE owner_user_id, owner_email SET updated_at = :now",
                ExpressionAttributeValues={
                    ":now": datetime.now(UTC).isoformat(),
                },
            )
            logger.info(f"Cleared owner fields for company {company_id}")

        except self.dynamodb_client.exceptions.ResourceNotFoundException:
            raise NotFoundError(f"Company not found: {company_id}")
        except Exception as e:
            logger.error(f"Failed to clear owner for {company_id}: {e}", exc_info=True)
            raise RepositoryError(f"Failed to clear owner: {e}") from e

    def initiate_closure(
        self,
        company_id: str,
        user_id: str,
        effective_at: str,
        reason: str | None = None,
    ) -> Company:
        """
        Initiate account closure.

        Sets company status to pending_closure and records closure metadata.

        Args:
            company_id: Company ID
            user_id: User ID who requested closure
            effective_at: ISO 8601 timestamp when deletion will occur
            reason: Optional reason for closure

        Returns:
            Updated company

        Raises:
            NotFoundError: If company not found
            RepositoryError: If update fails
        """
        pk = self._get_pk(company_id)
        sk = self._get_sk()
        now = datetime.now(UTC).isoformat()

        try:
            update_expr = (
                "SET #status = :status, "
                "#closureRequestedAt = :requestedAt, "
                "#closureRequestedBy = :requestedBy, "
                "#closureEffectiveAt = :effectiveAt, "
                "#updatedAt = :now"
            )
            expr_names = {
                "#status": "status",
                "#closureRequestedAt": "closureRequestedAt",
                "#closureRequestedBy": "closureRequestedBy",
                "#closureEffectiveAt": "closureEffectiveAt",
                "#updatedAt": "updatedAt",
            }
            expr_values = {
                ":status": CompanyStatus.PENDING_CLOSURE.value,
                ":requestedAt": now,
                ":requestedBy": user_id,
                ":effectiveAt": effective_at,
                ":now": now,
            }

            if reason:
                update_expr += ", #closureReason = :reason"
                expr_names["#closureReason"] = "closureReason"
                expr_values[":reason"] = reason

            response = self.table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression=update_expr,
                ExpressionAttributeNames=expr_names,
                ExpressionAttributeValues=expr_values,
                ConditionExpression="attribute_exists(PK)",
                ReturnValues="ALL_NEW",
            )

            updated_item = response.get("Attributes", {})
            logger.info(
                f"Initiated closure for company {company_id}",
                extra={
                    "company_id": company_id,
                    "user_id": user_id,
                    "effective_at": effective_at,
                },
            )
            return self._parse_item(updated_item)

        except self.dynamodb_client.exceptions.ConditionalCheckFailedException:
            raise NotFoundError(f"Company not found: {company_id}")
        except Exception as e:
            logger.error(f"Failed to initiate closure for {company_id}: {e}", exc_info=True)
            raise RepositoryError(f"Failed to initiate closure: {e}") from e

    def cancel_closure(self, company_id: str) -> Company:
        """
        Cancel pending account closure.

        Reverts company status to active and clears closure fields.

        Args:
            company_id: Company ID

        Returns:
            Updated company

        Raises:
            NotFoundError: If company not found
            RepositoryError: If update fails
        """
        pk = self._get_pk(company_id)
        sk = self._get_sk()
        now = datetime.now(UTC).isoformat()

        try:
            response = self.table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression=(
                    "SET #status = :status, #updatedAt = :now "
                    "REMOVE #closureRequestedAt, #closureRequestedBy, "
                    "#closureEffectiveAt, #closureReason"
                ),
                ExpressionAttributeNames={
                    "#status": "status",
                    "#closureRequestedAt": "closureRequestedAt",
                    "#closureRequestedBy": "closureRequestedBy",
                    "#closureEffectiveAt": "closureEffectiveAt",
                    "#closureReason": "closureReason",
                    "#updatedAt": "updatedAt",
                },
                ExpressionAttributeValues={
                    ":status": CompanyStatus.ACTIVE.value,
                    ":now": now,
                },
                ConditionExpression="attribute_exists(PK)",
                ReturnValues="ALL_NEW",
            )

            updated_item = response.get("Attributes", {})
            logger.info(f"Cancelled closure for company {company_id}")
            return self._parse_item(updated_item)

        except self.dynamodb_client.exceptions.ConditionalCheckFailedException:
            raise NotFoundError(f"Company not found: {company_id}")
        except Exception as e:
            logger.error(f"Failed to cancel closure for {company_id}: {e}", exc_info=True)
            raise RepositoryError(f"Failed to cancel closure: {e}") from e

    def list_pending_closures(self, effective_before: str | None = None) -> list[Company]:
        """
        List companies with pending closure.

        Used by the daily closure processing Lambda.

        Args:
            effective_before: If provided, only return companies whose
                closure_effective_at is before this timestamp

        Returns:
            List of companies pending closure
        """
        try:
            # Scan for companies with pending_closure status
            # In production, this would use a GSI for efficiency
            filter_expr = "#status = :status"
            expr_names = {"#status": "status"}
            expr_values = {":status": CompanyStatus.PENDING_CLOSURE.value}

            if effective_before:
                filter_expr += " AND #effectiveAt <= :before"
                expr_names["#effectiveAt"] = "closureEffectiveAt"
                expr_values[":before"] = effective_before

            response = self.table.scan(
                FilterExpression=filter_expr,
                ExpressionAttributeNames=expr_names,
                ExpressionAttributeValues=expr_values,
            )

            companies = []
            for item in response.get("Items", []):
                # Only process COMPANY# items
                if item.get("PK", "").startswith("COMPANY#") and item.get("SK") == "METADATA":
                    companies.append(self._parse_item(item))

            logger.info(
                f"Found {len(companies)} pending closures",
                extra={"count": len(companies), "effective_before": effective_before},
            )
            return companies

        except Exception as e:
            logger.error(f"Failed to list pending closures: {e}", exc_info=True)
            raise RepositoryError(f"Failed to list pending closures: {e}") from e

    def mark_deleted(self, company_id: str) -> Company:
        """
        Mark company as permanently deleted.

        Called after deletion cascade completes. Sets status to deleted
        but retains record for audit purposes.

        Args:
            company_id: Company ID

        Returns:
            Updated company

        Raises:
            NotFoundError: If company not found
        """
        pk = self._get_pk(company_id)
        sk = self._get_sk()
        now = datetime.now(UTC).isoformat()

        try:
            response = self.table.update_item(
                Key={"PK": pk, "SK": sk},
                UpdateExpression="SET #status = :status, #deletedAt = :now, #updatedAt = :now",
                ExpressionAttributeNames={
                    "#status": "status",
                    "#deletedAt": "deletedAt",
                    "#updatedAt": "updatedAt",
                },
                ExpressionAttributeValues={
                    ":status": CompanyStatus.DELETED.value,
                    ":now": now,
                },
                ConditionExpression="attribute_exists(PK)",
                ReturnValues="ALL_NEW",
            )

            updated_item = response.get("Attributes", {})
            logger.info(f"Marked company {company_id} as deleted")
            return self._parse_item(updated_item)

        except self.dynamodb_client.exceptions.ConditionalCheckFailedException:
            raise NotFoundError(f"Company not found: {company_id}")
        except Exception as e:
            logger.error(f"Failed to mark company {company_id} as deleted: {e}", exc_info=True)
            raise RepositoryError(f"Failed to mark company as deleted: {e}") from e

